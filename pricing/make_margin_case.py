"""Write pricing/MARGIN_CASE.md: the one-page margin case for a CFO.

  python3 pricing/make_margin_case.py

Every number comes from pricing/workbench.sql run with data/pricing_defaults.csv,
the same SQL the demo page runs. Change a default, run this again, and the page
updates. The demo's "CFO one-pager" tab builds the same page live from its controls.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lab  # noqa: E402

ROOT = lab.ROOT


def pct(x):
    return f"{x * 100:.0f}%"


def money(x, d=0):
    return f"${x:,.{d}f}"


def main():
    con = lab.connect()
    p = dict(zip([c[0] for c in con.execute("SELECT * FROM p").description], con.execute("SELECT * FROM p").fetchone()))
    out = lab.run_all(con)
    m = {(r["customer_tier"], r["plan"]): r for r in out["margin_by_tier"]}
    cpe = {(r["tier"], r["mode"]): r for r in out["cost_per_email"]}
    win = {r["customer_tier"]: r for r in out["price_window"]}
    shock = {(r["customer_tier"], r["plan"]): r for r in lab.lab(model_price_mult=3.0 * p["model_price_mult"])["margin_by_tier"]}
    v1 = lab.lab(agent_version="v1")
    v1m = {(r["customer_tier"], r["plan"]): r for r in v1["margin_by_tier"]}
    v1_mid_wrong = next(r for r in v1["scorecard"] if r["metric_id"] == "G1")["v1_detail"].split(" wrong")[0]
    score = {r["metric_id"]: r for r in out["scorecard"]}
    tiers = ["Starter", "Growth", "Enterprise"]
    plans = ["Usage", "Outcome", "Solution"]
    chosen = cpe[(p["model_tier"], p["mode"])]
    small = cpe[("small", "router")]
    large = cpe[("large", "router")]
    target = p["gm_target"]

    L = []
    L += ["# Margin case: Order Desk Agent", "",
          f"*One page for the CFO. Sample data, example model prices. Made by `pricing/make_margin_case.py` from the same SQL as the demo.*", ""]
    meets = {pl: sum(1 for t in tiers if m[(t, pl)]["gross_margin"] >= target) for pl in plans}
    best = max(plans, key=lambda pl: (meets[pl], pl == "Solution", m[("Growth", pl)]["gross_margin"]))
    saves = all(r["customer_net_saving"] > 0 for r in out["margin_by_tier"])
    route = "with the router (rules first, model only when needed)" if p["mode"] == "router" else "with every email sent to the model"
    mid, small_gate = cpe[("mid", "router")], small["wrong_rate"] / max(small["touchless_rate"] + small["wrong_rate"], 1e-9)
    L += ["## The ask", "",
          f"Sell the agent on the **{best} plan**, run on the **{p['model_tier'].replace('_', ' ')} model {route}**, "
          f"agent **{p['agent_version']}** (with the grounding check). "
          f"At these prices the {best} plan clears our {pct(target)} gross margin target in {meets[best]} of 3 customer tiers, and "
          + ("every customer still saves more than they pay." if saves else "**not every customer saves more than they pay**, so the prices need another look."), ""]
    L += ["## What one email costs us (Growth customer)", "",
          "| Part | Per email |", "|---|---|",
          f"| Model tokens | {money(chosen['model_cost'], 4)} |",
          f"| Lookups and compute | {money(chosen['run_cost'], 4)} |",
          f"| Credits for wrong orders | {money(chosen['error_cost'], 4)} |",
          f"| **Variable cost** | **{money(chosen['cost_per_email'], 4)}** |", "",
          f"Then fixed costs per customer: support plus onboarding hours spread over {p['onboarding_months']:.0f} months. "
          f"All in, a Growth email costs {money(win['Growth']['all_in_cost_per_email'], 3)}.", ""]
    L += ["## Gross margin by customer tier and plan", "",
          "| Customer tier | " + " | ".join(plans) + " |", "|---|---|---|---|"]
    for t in tiers:
        L.append(f"| {t} | " + " | ".join(f"{pct(m[(t, pl)]['gross_margin'])} ({money(m[(t, pl)]['revenue'])}/mo)" for pl in plans) + " |")
    L += ["", f"Prices: Usage {money(p['price_per_email'], 2)} per email, Outcome {money(p['price_per_touchless'], 2)} per order "
          f"entered with no person, Solution a monthly fee per tier plus model costs above {money(p['pass_cap_per_email'], 2)} per email.", ""]
    L += ["## What drives the margin", "",
          f"- **Small customers on usage pricing:** Starter on Usage makes {pct(m[('Starter','Usage')]['gross_margin'])}. Support and onboarding are "
          f"fixed, so its price floor is {money(win['Starter']['usage_floor'], 2)} per email against a price of {money(p['price_per_email'], 2)}.",
          (f"- **Wrong orders, not tokens:** the small model costs {money(small['model_cost'], 4)} in tokens per email but "
           f"{money(small['error_cost'], 2)} in credits, because {small_gate * 100:.1f}% of the orders it enters are wrong "
           f"(release gate: 1%)." if small["error_cost"] > small["model_cost"] else
           f"- **Wrong orders, not tokens:** without the v2 grounding check, the mid model let {v1_mid_wrong} wrong orders through on "
           f"1,200 emails and credits took Growth on Solution down to {pct(v1m[('Growth', 'Solution')]['gross_margin'])}. With it, "
           + ("none got through on the same emails." if mid["error_cost"] < 1e-4 else f"credits are {money(mid['error_cost'], 4)} per email.")),
          f"- **A bigger model:** large costs {money(large['cost_per_email'], 4)} per email against {money(mid['cost_per_email'], 4)} on mid, "
          f"for {(large['touchless_rate'] - mid['touchless_rate']) * 100:.0f} points more orders entered with no person.",
          f"- **A model price jump (x3):** Growth on Solution goes from {pct(m[('Growth','Solution')]['gross_margin'])} to "
          f"{pct(shock[('Growth','Solution')]['gross_margin'])}, because costs above the cap pass through. Usage goes from "
          f"{pct(m[('Growth','Usage')]['gross_margin'])} to {pct(shock[('Growth','Usage')]['gross_margin'])}.",
          f"- **Outcome pricing:** customers pay only when an order goes in with no person. It earns "
          f"{pct(m[('Enterprise','Outcome')]['gross_margin'])} at Enterprise, but a month with more review costs us, not them.", ""]
    L += ["## Customer value", "",
          f"A person spends about {p['manual_minutes']:.0f} minutes typing an order. At {money(p['customer_hourly'])} an hour, a Growth customer saves "
          f"{money(m[('Growth', best)]['customer_net_saving'])} a month after paying us on the {best} plan. Value per email is about "
          f"{money(win['Growth']['value_per_email'], 2)}, so there is room above our floors.", ""]
    L += ["## How we'll know it's working", "",
          f"- **Main metric:** order-desk minutes saved per order email: {score['M1']['v2']:.2f} on the sample, target {score['M1']['target']:.1f} by day 60 of the pilot.",
          f"- **Guardrails:** wrong orders at most 1% of orders entered (95% upper bound, now {score['G1']['v2'] * 100:.2f}%), and at least "
          f"{pct(target)} gross margin on Solution in every tier (lowest now {pct(score['G2']['v2'])}).",
          "- All nine metrics, targets and the decision rules: [METRICS.md](../METRICS.md).", ""]
    L += ["## What would change this", "",
          "- Customers whose emails are mostly free text: more model calls and more review, so higher floors. The demo's plain-language slider shows how much.",
          "- A real model trial: these runs use simulated model answers and estimated tokens. The next step is the live run (`--live`) on real emails.",
          "- Onboarding hours: the Enterprise figure (80 hours) is a guess until three pilots are done.", ""]
    open(os.path.join(ROOT, "pricing", "MARGIN_CASE.md"), "w").write("\n".join(L))
    print("\n".join(L))


if __name__ == "__main__":
    main()
