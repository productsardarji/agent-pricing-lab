# Changelog

## v2 (2026-12-22)

Added measurable success metrics and one built iteration, after v1's results were checked on a larger sample.

**Added**
- Success metrics computed by the code: one main metric (order-desk minutes saved per order email), three drivers, four guardrails and one counter-metric, with targets in `data/targets.csv` and definitions in `METRICS.md`.
- `metrics`, `scorecard` and `decision` statements in `pricing/workbench.sql`. The demo, the README and `METRICS.md` show the same computed numbers; `pricing/make_scorecard.py` writes the tables in the two documents.
- Decision rules (ship, iterate, stop) applied to v1 and v2.
- A 1,200-email volume set (`data/volume/`), because 77 emails can't support a 1% wrong-order gate.
- The grounding check (`agent/grounding.py`, `data/product_aliases.csv`): lines the model proposes must be found in the email. On the volume set it holds all 12 wrong orders v1 let through, with 17 false holds.
- A version switch and a scorecard panel on the demo page, and a filter for emails v1 and v2 decide differently.
- Evals V1 to V3 (v2 only adds caution; it holds v1's wrong orders; false holds stay under 5%), K1 and K2 (the main metric and the wrong-order bound recomputed in plain Python), unit tests for grounding and the metric SQL, and an offline test of the demo page.
- `ROADMAP.md`: what v1 taught, the v2 bet and its result, and the next three bets in order.

**Changed**
- The release gate (eval A6) is judged on the 95% upper bound, on the volume set, per version.
- Customer value no longer counts minutes "saved" on emails that aren't orders. Value per email fell about 4%.
- Review minutes are now settings (`draft_minutes`, `fix_minutes`, `triage_minutes`) instead of numbers fixed in the run log.
- Golden-set emails now use varied wording. Their order lines, and every v1 result on them, are unchanged.
- README cut from 30 sections to 12.

## v1 (2026-12-14)

First version: the Order Desk Agent (rules, router, record checks, step cap), the pricing workbench (cost per run, three plans, price floors, margin by tier), the CFO one-pager, 22 evals, 15 unit tests and the demo page.
