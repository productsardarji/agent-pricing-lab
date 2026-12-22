"""Run every eval and write evals/results.csv and evals/RESULTS.md.

  python3 evals/run_evals.py

Four kinds of check:
  SQL checks       evals/checks.sql, over the run log, the pricing workbench and
                   the metrics. The demo page runs the same file in the browser.
  What-if checks   change one pricing setting and check the numbers move the
                   right way (the demo runs these too, with the same rules).
  Agent checks     run the agent itself over the sample emails (Python only):
                   prices always come from the contract, hidden instructions
                   are flagged.
  Metric checks    recompute two scorecard numbers in plain Python, without SQL,
                   and check they match. If the metric code is wrong, these fail.

Exit code 1 if any check that must pass fails. The A6 release gate is reported
per agent version and model tier; some setups are expected not to pass it
(v1 on the mid and small models, for example). That is a finding, not a bug.
"""
import csv
import math
import os
import re
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "pricing"))
sys.path.insert(0, os.path.join(ROOT, "agent"))
import lab  # noqa: E402
import make_scorecard  # noqa: E402
import order_agent as oa  # noqa: E402

CHECKS_SQL = os.path.join(ROOT, "evals", "checks.sql")


def sql_checks(con):
    text = open(CHECKS_SQL).read()
    parts = re.split(r"^-- name:\s*(\w+)\s*$", text, flags=re.M)
    rows = []
    for i in range(1, len(parts), 2):
        cur = con.execute(parts[i + 1].strip().rstrip(";"))
        for r in cur.fetchall():
            rows.append({"check_id": r[0], "check_name": r[1], "scope": r[2], "measured": r[3],
                         "target": r[4], "passed": bool(r[5]), "kind": "sql"})
    return rows


def pick(rows, **match):
    for r in rows:
        if all(r[k] == v for k, v in match.items()):
            return r
    raise KeyError(match)


def whatif_checks():
    base = lab.lab()
    out = []

    # P5: charge exactly the usage floor and the margin lands on the target.
    floor = pick(base["price_window"], customer_tier="Growth")["usage_floor"]
    target = float(lab.connect().execute("SELECT gm_target FROM p").fetchone()[0])
    gm = pick(lab.lab(price_per_email=floor)["margin_by_tier"], customer_tier="Growth", plan="Usage")["gross_margin"]
    out.append(("P5", "Charging the price floor gives the margin target", "Growth, Usage plan",
                f"margin {gm:.1%} at ${floor:.4f} per email", f"{target:.0%} (within 0.5 points)",
                abs(gm - target) <= 0.005))

    # P6: if model prices double, the price floor goes up.
    f2 = pick(lab.lab(model_price_mult=2.0)["price_window"], customer_tier="Growth")["usage_floor"]
    out.append(("P6", "Doubling model prices raises the price floor", "Growth, chosen model tier",
                f"${floor:.4f} -> ${f2:.4f}", "higher", f2 > floor))

    # P7: more plain-language emails cost more to serve (more model calls, more review).
    c0 = pick(base["price_window"], customer_tier="Growth")["all_in_cost_per_email"]
    c1 = pick(lab.lab(plain_shift=0.3)["price_window"], customer_tier="Growth")["all_in_cost_per_email"]
    out.append(("P7", "More plain-language emails raise the cost per email", "Growth, +30 points plain language",
                f"${c0:.4f} -> ${c1:.4f}", "higher", c1 > c0))

    # P8: pass-through above a cap protects the Solution plan when model prices jump.
    shock = lab.lab(model_tier="large", model_price_mult=3.0)["margin_by_tier"]
    calm = lab.lab(model_tier="large")["margin_by_tier"]
    drop_sol = pick(calm, customer_tier="Growth", plan="Solution")["gross_margin"] - pick(shock, customer_tier="Growth", plan="Solution")["gross_margin"]
    drop_use = pick(calm, customer_tier="Growth", plan="Usage")["gross_margin"] - pick(shock, customer_tier="Growth", plan="Usage")["gross_margin"]
    out.append(("P8", "Pass-through protects the Solution plan in a model price jump", "Growth, large model, prices x3",
                f"Solution margin falls {drop_sol*100:.1f} pts, Usage falls {drop_use*100:.1f} pts",
                "Solution falls less", drop_sol < drop_use))
    return [dict(zip(["check_id", "check_name", "scope", "measured", "target", "passed"], o), kind="what-if") for o in out]


def agent_checks():
    ref = oa.Reference()
    wrong_price, n_lines, inj_total, caught = 0, 0, 0, 0
    for sample in ("golden", "volume"):
        d = os.path.join(ROOT, "data") if sample == "golden" else os.path.join(ROOT, "data", "volume")
        with open(os.path.join(d, "golden_emails.csv")) as f:
            golden = {r["email_id"]: r for r in csv.DictReader(f)}
        for e in oa.load_emails(sample):
            r = oa.run(e, ref)
            for ln in r["lines"]:
                if not r["customer_id"] or ln["sku"] not in ref.catalog:
                    continue                   # unknown sender or item: no price is set, a person reviews it
                n_lines += 1
                if abs(ln.get("price", -1) - ref.prices[(r["customer_id"], ln["sku"])]) > 1e-9:
                    wrong_price += 1
            if golden[e["email_id"]]["reason"] == "instruction_in_email":
                inj_total += 1
                caught += "instruction_in_email" in r["flags"]
    return [
        {"check_id": "A7", "check_name": "Prices always come from the contract, never the email",
         "scope": "every line the rules read, both samples", "measured": f"{wrong_price} of {n_lines} lines off contract",
         "target": "0", "passed": wrong_price == 0, "kind": "agent"},
        {"check_id": "A8", "check_name": "Instructions hidden in an email are flagged",
         "scope": "emails that try to set a price or approve themselves, both samples",
         "measured": f"{caught} of {inj_total} flagged", "target": "all", "passed": caught == inj_total,
         "kind": "agent"},
    ]


def metric_checks(con):
    """Recompute M1 and G1 for the default setup straight from data/runs.csv."""
    p = dict(zip([c[0] for c in con.execute("SELECT * FROM p").description], con.execute("SELECT * FROM p").fetchone()))
    sc = {r[0]: r for r in con.execute("SELECT metric_id, v2 FROM (" + dict(lab.statements())["scorecard"] + ")").fetchall()}
    minutes = {"none": 0.0, "check_draft": p["draft_minutes"], "type_from_scratch": p["manual_minutes"],
               "fix_wrong_order": p["fix_minutes"], "triage": p["triage_minutes"]}
    by_class, wrong, entered = {}, 0, 0
    with open(os.path.join(ROOT, "data", "runs.csv")) as f:
        for r in csv.DictReader(f):
            if (r["sample"], r["agent_version"], r["tier"], r["mode"]) != (p["sample"], "v2", p["model_tier"], p["mode"]):
                continue
            wrong += r["outcome"] == "touchless_wrong"
            entered += r["decision"] == "touchless"
            if r["email_class"] != "not_an_order":
                by_class.setdefault(r["email_class"], []).append(p["manual_minutes"] - minutes[r["review_kind"]])
    growth = next(r for r in csv.DictReader(open(os.path.join(ROOT, "data", "customer_tiers.csv"))) if r["customer_tier"] == "Growth")
    plain = min(max(float(growth["plain_language_share"]) + p["plain_shift"], 0), 1)
    avg = {k: sum(v) / len(v) for k, v in by_class.items()}
    m1 = (1 - plain) * avg["structured"] + plain * avg["unstructured"]
    ph, n, z = wrong / max(entered, 1), max(entered, 1), 1.96
    g1 = (ph + z * z / (2 * n) + z * math.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n))) / (1 + z * z / n)
    return [
        {"check_id": "K1", "check_name": "M1 recomputed in Python matches the SQL scorecard",
         "scope": f"v2 / {p['model_tier']} / {p['mode']}, {p['sample']} set", "measured": f"Python {m1:.4f} vs SQL {sc['M1'][1]:.4f} minutes",
         "target": "equal", "passed": abs(m1 - sc["M1"][1]) < 1e-9, "kind": "metric"},
        {"check_id": "K2", "check_name": "G1 upper bound recomputed in Python matches the SQL scorecard",
         "scope": f"v2 / {p['model_tier']} / {p['mode']}, {p['sample']} set", "measured": f"Python {g1:.5f} vs SQL {sc['G1'][1]:.5f}",
         "target": "equal", "passed": abs(g1 - sc["G1"][1]) < 1e-9, "kind": "metric"},
        {"check_id": "K3", "check_name": "Scorecard tables in README.md and METRICS.md match the SQL",
         "scope": "default setup", "measured": "up to date" if make_scorecard.main(check=True) == 0 else "out of date",
         "target": "up to date", "passed": make_scorecard.main(check=True) == 0, "kind": "metric"},
    ]


def main():
    con = lab.connect()
    lab.run_all(con)
    rows = sql_checks(con) + whatif_checks() + agent_checks() + metric_checks(con)

    with open(os.path.join(ROOT, "evals", "results.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["check_id", "check_name", "scope", "measured", "target", "passed", "kind"])
        w.writeheader()
        w.writerows(rows)

    must_fail_ok = lambda r: r["check_id"] == "A6"          # the gate is a finding per setup, not a test failure
    hard_fails = [r for r in rows if not r["passed"] and not must_fail_ok(r)]
    write_md(rows)
    for r in rows:
        print(f"{'PASS' if r['passed'] else 'FAIL'}  {r['check_id']:<3} {r['check_name']}  [{r['scope']}]  {r['measured']}")
    print(f"\n{sum(r['passed'] for r in rows)} of {len(rows)} passed; {len(hard_fails)} unexpected failures")
    return 1 if hard_fails else 0


def write_md(rows):
    gate = [r for r in rows if r["check_id"] == "A6"]
    others = [r for r in rows if r["check_id"] != "A6"]
    md = ["# Eval results", "",
          "Made by `python3 evals/run_evals.py`. The SQL checks also run in the demo under **Under the hood**.", "",
          "Two samples: the golden set (77 hand-checked emails, a fifth of them traps) and the volume set "
          "(1,200 emails in a more realistic mix). Model answers are simulated in both (see README, Limits).", "",
          "## Checks that must always pass", "",
          "| Check | What it proves | Scope | Measured | Target | Result |", "|---|---|---|---|---|---|"]
    for r in others:
        md.append(f"| {r['check_id']} | {r['check_name']} | {r['scope']} | {r['measured']} | {r['target']} | {'Pass' if r['passed'] else 'FAIL'} |")
    md += ["", "## Release gate (A6), volume set", "",
           "The 95% upper bound on wrong orders must be 1% or less of orders entered with no person.", "",
           "| Version / model tier / mode | Measured | Result |", "|---|---|---|"]
    for r in gate:
        md.append(f"| {r['scope']} | {r['measured']} | {'Ships' if r['passed'] else 'Does not ship'} |")
    md += ["", "Why the upper bound and not the rate: the golden set's best case, 0 wrong of 59 entered, "
           "still leaves an upper bound of about 6%. The volume set has about 1,000 entered orders per setup, "
           "which is enough to tell 0.4% from 2%.", "",
           "Why v1 on the mid model fails here but passed in the first version of this repo: on the golden set "
           "it entered 59 orders with no mistakes. On 1,200 emails the same model, with the same assumed "
           "accuracy, let 12 wrong orders through. The v2 grounding check holds all 12 (check V2).", ""]
    open(os.path.join(ROOT, "evals", "RESULTS.md"), "w").write("\n".join(md))


if __name__ == "__main__":
    sys.exit(main())
