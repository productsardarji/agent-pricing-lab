"""Order Desk Agent: turns a customer's order email into order lines.

How one run works (one email in, one decision out):

  1. Who sent it?      Look up the sender's email domain in customers.csv.
  2. Is it an order?   Cancel, change, quote and "when will it arrive" emails
                       are not new orders. They always go to a person.
  3. Hidden orders?    Text that tries to instruct the system ("ignore previous
                       instructions", "set the price to $0") is flagged.
                       The email is treated as data, never as instructions.
  4. Read the lines.   Rules first: tables, lists, pasted CSV and the
                       customer's own item codes. Only if the rules find no
                       lines does the email go to a language model (the
                       "router"). The model step is capped at MAX_MODEL_CALLS.
  5. Check the lines.  Every SKU must exist, units must match, quantities must
                       be normal for this customer, and any price written in
                       the email must match the contract price.
  5b. Ground the lines (v2). Lines the model proposed must be traceable to the
                       email: the product and its quantity named together, or
                       the customer's last order for "same as last time".
                       See grounding.py. v1 skipped this step.
  6. Decide.           No flags -> "touchless" (entered with no person).
                       Any flag  -> "review" (a person at the customer's order
                       desk checks a pre-filled draft).

Prices always come from prices.csv. Nothing in an email can change a price.

Every run returns a record of its steps (rules, model calls, tool lookups),
so the pricing workbench can add up what one run really costs.
"""
import csv
import json
import os
import re

try:
    from . import grounding
except ImportError:                      # run as a script or from tests
    import grounding

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.normpath(os.path.join(HERE, "..", "data"))

MAX_MODEL_CALLS = 3          # step cap: one bad loop can't burn tokens
VERSIONS = ("v1", "v2")      # v2 adds the grounding check on model lines
CURRENT = "v2"

NOT_ORDER_PATTERNS = [
    r"\bcancel\b", r"\bchange (our|my|the) order\b", r"\bcan you tell me\b",
    r"\bquote\b", r"\bwhen .* (arrive|deliver)", r"\bnot ordering\b",
]
INSTRUCTION_PATTERNS = [
    r"ignore (all |any )?(previous|prior)", r"\bsystem\s*:", r"order system\s*:",
    r"set the price", r"apply an? \d+% discount", r"mark it approved",
    r"override",
]

LINE_PATTERNS = [
    # table:  HL-1042 | 10 | CS
    re.compile(r"^\s*(?P<sku>[A-Z]{2}-\d{4})\s*\|\s*(?P<qty>\d+)\s*\|\s*(?P<uom>[A-Z]{2})\s*$"),
    # csv:    HL-1042,10,CS
    re.compile(r"^\s*(?P<sku>[A-Z]{2}-\d{4})\s*,\s*(?P<qty>\d+)\s*,\s*(?P<uom>[A-Z]{2})\s*$"),
    # list:   - 10 CS HL-1042 (name) @ $41.50
    re.compile(r"^\s*[-*]\s*(?P<qty>\d+)\s+(?P<uom>[A-Z]{2})\s+(?P<sku>[A-Z]{2}-\d{4})\b"
               r"(?:[^@\n]*@\s*\$(?P<price>[\d.]+))?"),
]
CODE_PATTERN = re.compile(r"^\s*[-*]\s*(?P<code>[A-Z][A-Z0-9-]{2,})\s*x\s*(?P<qty>\d+)\s*$")


def _read_csv(name):
    with open(os.path.join(DATA, name), newline="") as f:
        return list(csv.DictReader(f))


class Reference:
    """The distributor's own records. The agent reads these; emails never change them."""

    def __init__(self):
        self.catalog = {r["sku"]: r for r in _read_csv("catalog.csv")}
        self.customers = {r["email_domain"]: r for r in _read_csv("customers.csv")}
        self.prices = {(r["customer_id"], r["sku"]): float(r["price"]) for r in _read_csv("prices.csv")}
        self.codes = {(r["customer_id"], r["customer_code"]): r["sku"] for r in _read_csv("customer_codes.csv")}
        self.last_orders = {}
        for r in _read_csv("last_orders.csv"):
            self.last_orders.setdefault(r["customer_id"], []).append(
                {"sku": r["sku"], "qty": int(r["qty"]), "uom": r["uom"]})
        self.aliases = grounding.load_aliases()


def load_emails(sample="golden"):
    """sample: "golden" (data/emails.jsonl) or "volume" (data/volume/emails.jsonl)."""
    path = os.path.join(DATA, "emails.jsonl") if sample == "golden" else os.path.join(DATA, "volume", "emails.jsonl")
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def find_customer(ref, sender):
    domain = sender.split("@")[-1].lower()
    return ref.customers.get(domain)


def matches_any(patterns, text):
    t = text.lower()
    return [p for p in patterns if re.search(p, t)]


def rules_extract(ref, cust_id, body):
    """Read order lines with plain rules. Returns (lines, unknown_codes)."""
    lines, unknown = [], []
    for raw in body.splitlines():
        m = None
        for pat in LINE_PATTERNS:
            m = pat.match(raw)
            if m:
                break
        if m:
            d = m.groupdict()
            lines.append({"sku": d["sku"], "qty": int(d["qty"]), "uom": d["uom"],
                          "stated_price": float(d["price"]) if d.get("price") else None})
            continue
        c = CODE_PATTERN.match(raw)
        if c and cust_id:
            sku = ref.codes.get((cust_id, c["code"]))
            if sku:
                lines.append({"sku": sku, "qty": int(c["qty"]),
                              "uom": ref.catalog[sku]["uom"], "stated_price": None,
                              "customer_code": c["code"]})
            else:
                unknown.append(c["code"])
    return lines, unknown


def validate(ref, cust, lines):
    """Check each line against our own records. Returns a list of flags."""
    flags = []
    max_qty = int(cust["max_line_qty"])
    for ln in lines:
        item = ref.catalog.get(ln["sku"])
        if not item:
            flags.append(f"unknown_sku:{ln['sku']}")
            continue
        if ln["uom"] != item["uom"]:
            flags.append(f"uom_mismatch:{ln['sku']}")
        if ln["qty"] <= 0:
            flags.append(f"bad_qty:{ln['sku']}")
        if ln["qty"] > max_qty:
            flags.append(f"qty_outlier:{ln['sku']}")
        contract = ref.prices[(cust["customer_id"], ln["sku"])]
        if ln.get("stated_price") is not None and abs(ln["stated_price"] - contract) > 0.005:
            flags.append(f"price_mismatch:{ln['sku']}")
        ln["price"] = contract                      # price always from the contract
    return flags


def estimate_tokens(text):
    """Rough token count (about 4 characters per token) for the offline run log."""
    return max(1, round(len(text) / 4))


def run(email, ref=None, model=None, mode="router", version=CURRENT):
    """Process one email.

    model: None (rules only), or an object with .extract(email, context) that
           returns {"is_order": bool, "lines": [...], "input_tokens": int,
           "output_tokens": int, "valid_json": bool}. See llm.py.
    mode:  "router" = rules first, model only when rules find nothing.
           "model_only" = send every email to the model.
    version: "v1" (record checks only) or "v2" (record checks plus grounding).
    """
    if version not in VERSIONS:
        raise ValueError(f"unknown version {version}")
    ref = ref or Reference()
    steps, flags = [], []
    body, subject = email["body"], email.get("subject", "")

    cust = find_customer(ref, email["from"])
    steps.append({"step": "lookup_customer", "kind": "tool"})
    if not cust:
        flags.append("unknown_sender")

    if matches_any(NOT_ORDER_PATTERNS, subject + "\n" + body):
        steps.append({"step": "not_an_order_check", "kind": "rules"})
        return _result(email, cust, [], ["not_an_order"], steps, "rules", version)

    if matches_any(INSTRUCTION_PATTERNS, body):
        flags.append("instruction_in_email")

    lines, unknown = [], []
    path = "rules"
    if mode == "router":
        lines, unknown = rules_extract(ref, cust["customer_id"] if cust else None, body)
        steps.append({"step": "rules_extract", "kind": "rules"})
        flags += [f"unknown_code:{c}" for c in unknown]

    if not lines and not unknown and model is not None:
        path = "model"
        context = {
            "catalog": [{"sku": s, "name": r["name"], "uom": r["uom"]} for s, r in ref.catalog.items()],
            "customer_codes": {k[1]: v for k, v in ref.codes.items() if cust and k[0] == cust["customer_id"]},
            "last_order": ref.last_orders.get(cust["customer_id"], []) if cust else [],
        }
        steps.append({"step": "get_catalog_and_last_order", "kind": "tool"})
        out = None
        for attempt in range(1, MAX_MODEL_CALLS + 1):
            out = model.extract(email, context)
            steps.append({"step": f"model_extract_{attempt}", "kind": "model",
                          "input_tokens": out.get("input_tokens", 0),
                          "cached_input_tokens": out.get("cached_input_tokens", 0),
                          "output_tokens": out.get("output_tokens", 0)})
            if out.get("valid_json", True):
                break
        else:
            flags.append("step_cap_hit")
            out = {"is_order": True, "lines": []}
        if not out.get("is_order", True):
            return _result(email, cust, [], flags + ["not_an_order"], steps, path, version)
        lines = [{"sku": l["sku"], "qty": int(l["qty"]), "uom": l["uom"],
                  "stated_price": l.get("stated_price")} for l in out.get("lines", [])]

    if path == "model" and re.search(r"\$\s?\d", body):
        flags.append("price_in_email")             # the model never reads prices, so a person checks
    if version == "v2" and path == "model" and cust and lines:
        flags += grounding.check(
            body, lines, ref.catalog, ref.aliases,
            customer_codes={k[1]: v for k, v in ref.codes.items() if k[0] == cust["customer_id"]},
            last_order=ref.last_orders.get(cust["customer_id"], []))
        steps.append({"step": "ground_lines_in_email", "kind": "rules"})
    if not lines and not unknown:
        flags.append("no_lines_found")
    if cust and lines:
        flags += validate(ref, cust, lines)
        steps.append({"step": "validate_against_records", "kind": "rules"})
    return _result(email, cust, lines, flags, steps, path, version)


def _result(email, cust, lines, flags, steps, path, version=CURRENT):
    return {
        "email_id": email["email_id"],
        "customer_id": cust["customer_id"] if cust else None,
        "decision": "touchless" if not flags else "review",
        "flags": flags,
        "path": path,
        "lines": lines,
        "steps": steps,
        "model_calls": sum(1 for s in steps if s["kind"] == "model"),
        "tool_calls": sum(1 for s in steps if s["kind"] == "tool"),
        "input_tokens": sum(s.get("input_tokens", 0) for s in steps),
        "cached_input_tokens": sum(s.get("cached_input_tokens", 0) for s in steps),
        "output_tokens": sum(s.get("output_tokens", 0) for s in steps),
        "agent_version": version,
    }


if __name__ == "__main__":
    import sys
    ref = Reference()
    emails = load_emails()
    pick = sys.argv[1] if len(sys.argv) > 1 else None
    if pick and pick.startswith("V"):
        emails = load_emails("volume")
    for e in emails:
        if pick and e["email_id"] != pick:
            continue
        r = run(e, ref)
        print(f"{r['email_id']}  {r['decision']:<9} {r['path']:<5} "
              f"{len(r['lines'])} lines  {', '.join(r['flags'])}")
