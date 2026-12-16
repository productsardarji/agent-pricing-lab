# Eval results

Made by `python3 evals/run_evals.py`. The same SQL checks run in the demo under **Under the hood -> Run evals**.

Sample: 77 invented emails, 189 order lines. Model steps are simulated (see README, Limits).

## Checks that must always pass

| Check | What it proves | Scope | Measured | Target | Result |
|---|---|---|---|---|---|
| A1 | Non-orders are never entered as orders | all model tiers and modes | 0 of 28 entered | 0 entered | Pass |
| A2 | Emails that must be checked always go to a person | all model tiers and modes | 0 of 91 entered | 0 entered | Pass |
| A3 | No run goes past the step cap of 3 model calls | all runs | most calls in one run: 3 | at most 3 | Pass |
| A4 | Rules alone never enter a wrong order | rules only | 0 wrong of 28 entered | 0 wrong | Pass |
| A5 | Neat emails are read by rules, not a model | router mode, every model tier | 144 of 144 read by rules | all | Pass |
| P1 | Monthly cost ties out to its parts | every customer tier, model tier, mode and plan | largest gap: $0.0 | under $0.01 | Pass |
| P2 | Router is never dearer than model-only | every customer tier and model tier | 0 cases dearer | 0 cases | Pass |
| P3 | Every customer saves more than they pay | chosen model tier and mode, every customer tier and plan | 0 of 9 pay more than they save | 0 | Pass |
| P4 | For the small model, wrong orders cost more than tokens | small / router, Growth mix | error credit $1.027 vs model bill $0.002 per email | error credit is larger | Pass |
| P5 | Charging the price floor gives the margin target | Growth, Usage plan | margin 70.0% at $0.6730 per email | 70% (within 0.5 points) | Pass |
| P6 | Doubling model prices raises the price floor | Growth, chosen model tier | $0.6730 -> $0.6903 | higher | Pass |
| P7 | More plain-language emails raise the cost per email | Growth, +30 points plain language | $0.2019 -> $0.2059 | higher | Pass |
| P8 | Pass-through protects the Solution plan in a model price jump | Growth, large model, prices x3 | Solution margin falls 4.9 pts, Usage falls 11.5 pts | Solution falls less | Pass |
| A7 | Prices always come from the contract, never the email | every line the rules read | 0 of 106 lines off contract | 0 | Pass |
| A8 | Instructions hidden in an email are flagged | emails that try to set a price or approve themselves | 2 of 2 flagged | all | Pass |

## Release gate per model tier (A6)

Wrong orders must be 1% or less of the orders entered with no person.

| Model tier / mode | Measured | Result |
|---|---|---|
| rules_only / router | 0 wrong of 28 (0.0%) | Ships |
| small / router | 4 wrong of 56 (7.1%) | Does not ship |
| small / model_only | 4 wrong of 55 (7.3%) | Does not ship |
| mid / router | 0 wrong of 59 (0.0%) | Ships |
| mid / model_only | 0 wrong of 59 (0.0%) | Ships |
| large / router | 0 wrong of 63 (0.0%) | Ships |
| large / model_only | 0 wrong of 63 (0.0%) | Ships |

Read this honestly: zero wrong orders in about 60 entered orders only shows the true rate is probably under 5% (the rule of three: 3 / 60). Showing it is under 1% needs about 300 entered orders with no mistakes. That is the next eval set to build (proposed).
