"""Write the scorecard table into README.md and METRICS.md.

  python3 pricing/make_scorecard.py           # rewrite the tables
  python3 pricing/make_scorecard.py --check   # exit 1 if a table is out of date

The numbers come from the 'scorecard' and 'decision' statements in
pricing/workbench.sql with the default settings, the same SQL the demo page
runs. Each document has a block between <!-- scorecard:start --> and
<!-- scorecard:end -->; only that block is rewritten, the words around it are
written by hand.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lab  # noqa: E402

ROOT = lab.ROOT
DOCS = ["README.md", "METRICS.md"]
BLOCK = re.compile(r"(<!-- scorecard:start -->\n).*?(<!-- scorecard:end -->)", re.S)


def fmt(v, unit):
    if v is None:
        return "not measured"
    v = float(v)
    if unit == "minutes":
        return f"{v:.2f} min"
    if unit == "usd":
        return f"${v:.4f}"
    x = v * 100
    if abs(x - round(x)) < 1e-9:
        return f"{round(x):.0f}%"
    return f"{x:.2f}%" if x < 10 else f"{x:.1f}%"


def table():
    con = lab.connect()
    out = lab.run_all(con)
    p = dict(zip([c[0] for c in con.execute("SELECT * FROM p").description], con.execute("SELECT * FROM p").fetchone()))
    dec = {d["agent_version"]: d for d in out["decision"]}
    L = [f"*{p['model_tier'].replace('_', ' ').capitalize()} model, {p['mode'].replace('_', ' ')}, Growth customer, "
         f"{'1,200-email volume set' if p['sample'] == 'volume' else '77-email golden set'}. "
         f"Written by `pricing/make_scorecard.py` from the same SQL as the demo.*", "",
         "| | Metric | By hand | v0 rules only | v1 | v2 | Target |", "|---|---|---|---|---|---|---|"]
    for r in out["scorecard"]:
        mark = lambda met: "" if met else " (missed)"
        v1 = fmt(r["v1"], r["unit"]) + mark(r["v1_met"]) + (f"<br>{r['v1_detail']}" if r["v1_detail"] else "")
        v2 = fmt(r["v2"], r["unit"]) + mark(r["v2_met"]) + (f"<br>{r['v2_detail']}" if r["v2_detail"] else "")
        name = f"**{r['metric']}**" if r["role"] == "main" else r["metric"]
        tgt = ("at least " if r["direction"] == ">=" else "at most ") + fmt(r["target"], r["unit"])
        L.append(f"| {r['metric_id']} | {name} | {fmt(r['by_hand'], r['unit'])} | {fmt(r['v0'], r['unit'])} | {v1} | {v2} | {tgt} |")
    say = lambda d: d["decision"] + (f" (missed {d['missed']})" if d["missed"] else "")
    L += ["", f"Decision rules: v1 **{say(dec['v1'])}**, v2 **{say(dec['v2'])}**.", ""]
    return "\n".join(L)


def main(check=False):
    block = table()
    stale = []
    for name in DOCS:
        path = os.path.join(ROOT, name)
        text = open(path).read()
        new = BLOCK.sub(lambda m: m.group(1) + block + m.group(2), text)
        if new != text:
            stale.append(name)
            if not check:
                open(path, "w").write(new)
    if check:
        print("scorecard tables up to date" if not stale else f"out of date: {', '.join(stale)}")
        return 1 if stale else 0
    print(block)
    return 0


if __name__ == "__main__":
    sys.exit(main(check="--check" in sys.argv))
