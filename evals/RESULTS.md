# Eval results

Made by `python3 evals/run_evals.py`. The SQL checks also run in the demo under **Under the hood**.

Two samples: the golden set (77 hand-checked emails, a fifth of them traps) and the volume set (1,200 emails in a more realistic mix). Model answers are simulated in both (see README, Limits).

## Checks that must always pass

| Check | What it proves | Scope | Measured | Target | Result |
|---|---|---|---|---|---|
| A1 | Non-orders are never entered as orders | all model tiers and modes | 0 of 966 entered | 0 entered | Pass |
| A2 | Emails that must be checked always go to a person | all model tiers and modes | 0 of 1820 entered | 0 entered | Pass |
| A3 | No run goes past the step cap of 3 model calls | all runs | most calls in one run: 3 | at most 3 | Pass |
| A4 | Rules alone never enter a wrong order | rules only | 0 wrong of 1130 entered | 0 wrong | Pass |
| A5 | Neat emails are read by rules, not a model | router mode, every model tier | 4944 of 4944 read by rules | all | Pass |
| P1 | Monthly cost ties out to its parts | every customer tier, model tier, mode and plan | largest gap: $0.0 | under $0.01 | Pass |
| P2 | Router is never dearer than model-only | every customer tier and model tier | 0 cases dearer | 0 cases | Pass |
| P3 | Every customer saves more than they pay | chosen model tier and mode, every customer tier and plan | 0 of 9 pay more than they save | 0 | Pass |
| P4 | In v1, wrong orders cost the small model more than its tokens | small / router / v1, volume set, Growth mix | error credit $0.7215 vs model bill $0.0018 per email | error credit is larger | Pass |
| V1 | v2 never enters an order that v1 held | both samples, every model tier and mode | 0 of 8939 | 0 | Pass |
| V2 | v2 holds the wrong orders v1 let through | mid / router, volume set | 12 of 12 held | at least 90% | Pass |
| V3 | False holds stay at 5% or less of clean plain-language emails | v2 / mid / router, volume set | 17 of 546 (3.1%) | 5% or less | Pass |
| P5 | Charging the price floor gives the margin target | Growth, Usage plan | margin 70.0% at $0.6733 per email | 70% (within 0.5 points) | Pass |
| P6 | Doubling model prices raises the price floor | Growth, chosen model tier | $0.6733 -> $0.6910 | higher | Pass |
| P7 | More plain-language emails raise the cost per email | Growth, +30 points plain language | $0.2020 -> $0.2061 | higher | Pass |
| P8 | Pass-through protects the Solution plan in a model price jump | Growth, large model, prices x3 | Solution margin falls 5.0 pts, Usage falls 11.8 pts | Solution falls less | Pass |
| A7 | Prices always come from the contract, never the email | every line the rules read, both samples | 0 of 1690 lines off contract | 0 | Pass |
| A8 | Instructions hidden in an email are flagged | emails that try to set a price or approve themselves, both samples | 5 of 5 flagged | all | Pass |
| K1 | M1 recomputed in Python matches the SQL scorecard | v2 / mid / router, volume set | Python 7.6438 vs SQL 7.6438 minutes | equal | Pass |
| K2 | G1 upper bound recomputed in Python matches the SQL scorecard | v2 / mid / router, volume set | Python 0.00387 vs SQL 0.00387 | equal | Pass |
| K3 | Scorecard tables in README.md and METRICS.md match the SQL | default setup | up to date | up to date | Pass |

## Release gate (A6), volume set

The 95% upper bound on wrong orders must be 1% or less of orders entered with no person.

| Version / model tier / mode | Measured | Result |
|---|---|---|
| v1 / rules_only / router | 0 wrong of 537, upper bound 0.71% | Ships |
| v1 / small / router | 42 wrong of 951, upper bound 5.92% | Does not ship |
| v1 / small / model_only | 56 wrong of 919, upper bound 7.83% | Does not ship |
| v1 / mid / router | 12 wrong of 1019, upper bound 2.05% | Does not ship |
| v1 / mid / model_only | 14 wrong of 1008, upper bound 2.32% | Does not ship |
| v1 / large / router | 2 wrong of 1053, upper bound 0.69% | Ships |
| v1 / large / model_only | 2 wrong of 1047, upper bound 0.69% | Ships |
| v2 / rules_only / router | 0 wrong of 537, upper bound 0.71% | Ships |
| v2 / small / router | 0 wrong of 896, upper bound 0.43% | Ships |
| v2 / small / model_only | 0 wrong of 850, upper bound 0.45% | Ships |
| v2 / mid / router | 0 wrong of 990, upper bound 0.39% | Ships |
| v2 / mid / model_only | 0 wrong of 977, upper bound 0.39% | Ships |
| v2 / large / router | 0 wrong of 1037, upper bound 0.37% | Ships |
| v2 / large / model_only | 0 wrong of 1031, upper bound 0.37% | Ships |

Why the upper bound and not the rate: the golden set's best case, 0 wrong of 59 entered, still leaves an upper bound of about 6%. The volume set has about 1,000 entered orders per setup, which is enough to tell 0.4% from 2%.

Why v1 on the mid model fails here but passed in the first version of this repo: on the golden set it entered 59 orders with no mistakes. On 1,200 emails the same model, with the same assumed accuracy, let 12 wrong orders through. The v2 grounding check holds all 12 (check V2).
