# Margin case: Order Desk Agent

*One page for the CFO. Sample data, example model prices. Made by `pricing/make_margin_case.py` from the same SQL as the demo.*

## The ask

Sell the agent on the **Solution plan**, run on the **mid model with the router (rules first, model only when needed)**, agent **v2** (with the grounding check). At these prices the Solution plan clears our 70% gross margin target in 3 of 3 customer tiers, and every customer still saves more than they pay.

## What one email costs us (Growth customer)

| Part | Per email |
|---|---|
| Model tokens | $0.0053 |
| Lookups and compute | $0.0047 |
| Credits for wrong orders | $0.0000 |
| **Variable cost** | **$0.0100** |

Then fixed costs per customer: support plus onboarding hours spread over 12 months. All in, a Growth email costs $0.202.

## Gross margin by customer tier and plan

| Customer tier | Usage | Outcome | Solution |
|---|---|---|---|
| Starter | 23% ($180/mo) | 49% ($271/mo) | 72% ($490/mo) |
| Growth | 55% ($1,125/mo) | 70% ($1,674/mo) | 71% ($1,750/mo) |
| Enterprise | 74% ($6,750/mo) | 82% ($9,870/mo) | 74% ($6,900/mo) |

Prices: Usage $0.45 per email, Outcome $0.80 per order entered with no person, Solution a monthly fee per tier plus model costs above $0.03 per email.

## What drives the margin

- **Small customers on usage pricing:** Starter on Usage makes 23%. Support and onboarding are fixed, so its price floor is $1.15 per email against a price of $0.45.
- **Wrong orders, not tokens:** without the v2 grounding check, the mid model let 12 wrong orders through on 1,200 emails and credits took Growth on Solution down to 42%. With it, none got through on the same emails.
- **A bigger model:** large costs $0.0311 per email against $0.0100 on mid, for 3 points more orders entered with no person.
- **A model price jump (x3):** Growth on Solution goes from 71% to 70%, because costs above the cap pass through. Usage goes from 55% to 53%.
- **Outcome pricing:** customers pay only when an order goes in with no person. It earns 82% at Enterprise, but a month with more review costs us, not them.

## Customer value

A person spends about 8 minutes typing an order. At $38 an hour, a Growth customer saves $9,748 a month after paying us on the Solution plan. Value per email is about $4.60, so there is room above our floors.

## How we'll know it's working

- **Main metric:** order-desk minutes saved per order email: 7.64 on the sample, target 6.0 by day 60 of the pilot.
- **Guardrails:** wrong orders at most 1% of orders entered (95% upper bound, now 0.39%), and at least 70% gross margin on Solution in every tier (lowest now 71%).
- All nine metrics, targets and the decision rules: [METRICS.md](../METRICS.md).

## What would change this

- Customers whose emails are mostly free text: more model calls and more review, so higher floors. The demo's plain-language slider shows how much.
- A real model trial: these runs use simulated model answers and estimated tokens. The next step is the live run (`--live`) on real emails.
- Onboarding hours: the Enterprise figure (80 hours) is a guess until three pilots are done.
