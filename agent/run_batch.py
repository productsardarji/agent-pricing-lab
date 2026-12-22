"""Run the Order Desk Agent over every sample email and write the run log.

  python3 agent/run_batch.py              # shipped run log: rules for real, model step simulated
  python3 agent/run_batch.py --live       # model step through the Anthropic API (needs
                                          # ANTHROPIC_API_KEY and APL_MODEL); writes data/runs_live.csv

Output: data/runs.csv, one row per (sample, agent version, email, model tier, mode).
The pricing workbench and the scorecard read this file and nothing else about the agent.

v1 and v2 runs use the same simulated model answers for the same email (the
simulator is seeded by tier and email), so any difference between them comes
from the v2 grounding check alone.

Columns
  sample        golden (77 hand-checked emails) or volume (1,200 emails)
  agent_version v1 (record checks) or v2 (record checks plus grounding)
  tier          rules_only, small, mid, large
  mode          router (rules first, model only when needed) or model_only
  path          rules or model (what actually read the lines)
  model_calls   model calls in this run (retries included, capped at 3)
  tool_calls    lookups the agent made (customer, catalog, last order)
  input_tokens, cached_input_tokens, output_tokens
  decision      touchless or review
  outcome       touchless_correct, touchless_wrong or review
  expected      what should have happened: touchless_ok or must_review (from the golden answers)
  lines_correct 1 if the lines the agent read equal the right lines, whatever it decided
  review_kind   what a person at the customer has to do: none, fix_wrong_order,
                check_draft, type_from_scratch or triage (not an order). The
                workbench turns these into minutes with the settings in
                data/pricing_defaults.csv, so the minutes can be changed.
  source        measured (no model involved) or simulated (model step simulated)
"""
import csv
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import order_agent as oa  # noqa: E402
from llm import SimulatedModel, AnthropicModel  # noqa: E402

DATA = oa.DATA
STRUCTURED = {"table", "list", "csv", "customer_codes"}


def load_golden(sample="golden"):
    d = DATA if sample == "golden" else os.path.join(DATA, "volume")
    lines, emails = {}, {}
    with open(os.path.join(d, "golden_lines.csv")) as f:
        for r in csv.DictReader(f):
            lines.setdefault(r["email_id"], []).append({"sku": r["sku"], "qty": int(r["qty"]), "uom": r["uom"]})
    with open(os.path.join(d, "golden_emails.csv")) as f:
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


def review_kind(result, outcome):
    if outcome == "touchless_correct":
        return "none"
    if outcome == "touchless_wrong":
        return "fix_wrong_order"
    if "not_an_order" in result["flags"]:
        return "triage"
    return "check_draft" if result["lines"] else "type_from_scratch"


def email_class(fmt):
    if fmt in STRUCTURED:
        return "structured"
    if fmt == "not_an_order":
        return "not_an_order"
    return "unstructured"


def main(live=False):
    ref = oa.Reference()
    with open(os.path.join(DATA, "assumptions.csv")) as f:
        assumptions = {r["tier"]: r for r in csv.DictReader(f)}

    combos = [("rules_only", "router")]
    for tier in ("small", "mid", "large"):
        combos += [(tier, "router"), (tier, "model_only")]
    if live:
        combos = [("live", "router"), ("live", "model_only")]

    rows = []
    for sample in ("golden", "volume"):
        emails = oa.load_emails(sample)
        gl, ge = load_golden(sample)
        for version in oa.VERSIONS:
            for tier, mode in combos:
                for e in emails:
                    if tier == "rules_only":
                        model = None
                    elif tier == "live":
                        model = AnthropicModel()
                    else:
                        model = SimulatedModel(tier, assumptions[tier], gl)
                    r = oa.run(e, ref, model=model, mode=mode, version=version)
                    out = outcome_of(r, gl.get(e["email_id"], []), ge[e["email_id"]])
                    rows.append({
                        "run_id": f"{sample}-{version}-{tier}-{mode}-{e['email_id']}",
                        "sample": sample,
                        "agent_version": version,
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
                        "expected": ge[e["email_id"]]["expected_decision"],
                        "lines_correct": int(same_lines(r["lines"], gl.get(e["email_id"], []))),
                        "flags": ";".join(r["flags"]),
                        "review_kind": review_kind(r, out),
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
