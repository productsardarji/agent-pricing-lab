"""Run the Order Desk Agent over every sample email and write the run log.

  python3 agent/run_batch.py              # shipped run log: rules for real, model step simulated
  python3 agent/run_batch.py --live       # model step through the Anthropic API (needs
                                          # ANTHROPIC_API_KEY and APL_MODEL); writes data/runs_live.csv

Output: data/runs.csv, one row per (email, model tier, mode). The pricing
workbench reads this file and nothing else about the agent.

Columns
  tier          rules_only, small, mid, large
  mode          router (rules first, model only when needed) or model_only
  path          rules or model (what actually read the lines)
  model_calls   model calls in this run (retries included, capped at 3)
  tool_calls    lookups the agent made (customer, catalog, last order)
  input_tokens, cached_input_tokens, output_tokens
  decision      touchless or review
  outcome       touchless_correct, touchless_wrong or review
  review_minutes  minutes a person at the customer spends on this email
  source        measured (no model involved) or simulated (model step simulated)
"""
import csv
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import order_agent as oa  # noqa: E402
from llm import SimulatedModel, AnthropicModel  # noqa: E402

DATA = oa.DATA
REVIEW_MINUTES = {"draft": 3.0, "not_an_order": 1.5, "no_draft": 8.0, "fix_wrong_order": 20.0}
STRUCTURED = {"table", "list", "csv", "customer_codes"}


def load_golden():
    lines, emails = {}, {}
    with open(os.path.join(DATA, "golden_lines.csv")) as f:
        for r in csv.DictReader(f):
            lines.setdefault(r["email_id"], []).append({"sku": r["sku"], "qty": int(r["qty"]), "uom": r["uom"]})
    with open(os.path.join(DATA, "golden_emails.csv")) as f:
        for r in csv.DictReader(f):
            emails[r["email_id"]] = r
    return lines, emails


def same_lines(a, b):
    key = lambda l: (l["sku"], int(l["qty"]), l["uom"])
    return sorted(map(key, a)) == sorted(map(key, b))


def outcome_of(result, gl, ge):
    if result["decision"] == "review":
        return "review"
    ok = ge["expected_decision"] == "touchless_ok" and same_lines(result["lines"], gl)
    return "touchless_correct" if ok else "touchless_wrong"


def review_minutes(result, outcome):
    if outcome == "touchless_correct":
        return 0.0
    if outcome == "touchless_wrong":
        return REVIEW_MINUTES["fix_wrong_order"]
    if "not_an_order" in result["flags"]:
        return REVIEW_MINUTES["not_an_order"]
    return REVIEW_MINUTES["draft"] if result["lines"] else REVIEW_MINUTES["no_draft"]


def email_class(fmt):
    if fmt in STRUCTURED:
        return "structured"
    if fmt == "not_an_order":
        return "not_an_order"
    return "unstructured"


def main(live=False):
    ref = oa.Reference()
    emails = oa.load_emails()
    gl, ge = load_golden()
    with open(os.path.join(DATA, "assumptions.csv")) as f:
        assumptions = {r["tier"]: r for r in csv.DictReader(f)}

    combos = [("rules_only", "router")]
    for tier in ("small", "mid", "large"):
        combos += [(tier, "router"), (tier, "model_only")]
    if live:
        combos = [("live", "router"), ("live", "model_only")]

    rows = []
    for tier, mode in combos:
        for e in emails:
            if tier == "rules_only":
                model = None
            elif tier == "live":
                model = AnthropicModel()
            else:
                model = SimulatedModel(tier, assumptions[tier], gl)
            r = oa.run(e, ref, model=model, mode=mode)
            out = outcome_of(r, gl.get(e["email_id"], []), ge[e["email_id"]])
            rows.append({
                "run_id": f"{tier}-{mode}-{e['email_id']}",
                "email_id": e["email_id"],
                "format": e["format"],
                "email_class": email_class(e["format"]),
                "tier": tier,
                "mode": mode,
                "path": r["path"],
                "model_calls": r["model_calls"],
                "tool_calls": r["tool_calls"],
                "input_tokens": r["input_tokens"],
                "cached_input_tokens": r["cached_input_tokens"],
                "output_tokens": r["output_tokens"],
                "lines": len(r["lines"]),
                "decision": r["decision"],
                "outcome": out,
                "flags": ";".join(r["flags"]),
                "review_minutes": review_minutes(r, out),
                "source": ("measured" if r["model_calls"] == 0 or tier == "live" else "simulated"),
            })

    name = "runs_live.csv" if live else "runs.csv"
    with open(os.path.join(DATA, name), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {len(rows)} runs to data/{name}")


if __name__ == "__main__":
    main(live="--live" in sys.argv)
