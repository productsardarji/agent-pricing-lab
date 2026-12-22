# Success metrics

How we decide whether the Order Desk Agent is working, for the customer and for us. Every number on this page is computed by `pricing/workbench.sql` (statements `metrics`, `scorecard` and `decision`) from the run log, and the same numbers show on the demo page. Targets are in [data/targets.csv](data/targets.csv) so they can be argued with and changed in one place.

All targets are **(proposed)**. They come from the business case below, not from a real pilot.

## Who it's for

- **The customer's order desk** (Dana's team at a supplies distributor). The job: get orders into the order system right, without typing them. Today a person spends about 8 minutes per order email (assumption; measured in week 0 of a pilot, see below).
- **Us, the company selling the agent.** The job: make at least 70% gross margin in every customer tier, so the product is worth building.

If the customer's job isn't done, nobody renews. If ours isn't, nobody funds it. So there is one main metric for the customer, and the business sits in the guardrails.

## The main metric: order-desk minutes saved per order email (M1)

For each order email, the minutes a person would have spent typing it by hand, minus the minutes they still spend with the agent. Averaged over order emails, in the Growth customer's mix (60% neat emails, 40% plain language).

| What happened to the email | Minutes a person still spends | Saved |
|---|---|---|
| Entered right with no person | 0 | 8 |
| Held, with a pre-filled draft to check | 3 | 5 |
| Held, no draft (a person types it) | 8 | 0 |
| Entered wrong (found later, fixed, re-entered) | 20 | -12 |
| Not an order (cancel, question, quote) | read either way | 0, and left out of the average |

**Why this one.** It rises with every order that goes in right and falls hard when one goes in wrong, so it can't be gamed by entering more orders carelessly. It is also the number our price is anchored on: the customer's value per email is minutes saved times their hourly cost.

**Why not the obvious ones.** "Share of orders entered with no person" goes up if we enter wrong orders, and doesn't credit a good draft. "Gross margin" is our result, not the customer's. Both are on the scorecard, as a driver and a guardrail.

**How it's measured here.** `run_costs.minutes_saved`, from `runs.review_kind` and the minute settings in `data/pricing_defaults.csv`. Rolled up with the customer's mix in `per_email.minutes_saved_per_order`.

**How it would be measured in a pilot.** Week 0: time 50 orders typed by hand to set the real baseline (the 8 minutes is a guess). After that: time on the review screen per held email, and orders changed, returned or credited within 7 days of entry, traced back to the run, for wrong orders.

**Target: 6.0 minutes by day 60.** Below about 3.5 minutes a Growth customer saves less than three times what the Solution plan costs ($1,750 a month), and the price gets hard to defend. The sample shows 7.6, but a real inbox has attachments, forwarded threads and typos that the sample doesn't, so the target leaves room.

## Drivers, guardrails and the counter-metric

| ID | Metric | Kind | Signal | Target | Why it's here | Measured from |
|---|---|---|---|---|---|---|
| D1 | Clean neat emails entered right with no person | driver | leading | 95%+ by day 30 | Tables, lists and item codes are read by rules. Below 95% means the rules or the onboarding data are broken. | `class_avgs.clean_touchless_rate`, structured |
| D2 | Clean plain-language emails entered right with no person | driver | leading | 80%+ by day 90 | Where the model does the work and where most of the remaining minutes are. | same, unstructured |
| D3 | Emails sent to a person that arrive with a draft | driver | leading | 80%+ by day 30 | A held email with a draft takes 3 minutes; without one, 8. | `review_kind` check_draft vs type_from_scratch |
| G1 | Wrong orders per order entered, 95% upper bound | guardrail | lagging | 1% or less before plain-language orders go in on their own | A wrong order costs a $25 credit and the customer's trust. | `runs.outcome`, Wilson interval in `metrics` |
| G2 | Lowest gross margin on the Solution plan across tiers | guardrail | lagging | 70%+ every month | The business has to work in every tier, not on average. | `monthly`, min over tiers |
| G3 | Model and compute cost per email (Growth mix) | guardrail | leading | $0.02 or less | Catches a prompt or retry change that quietly doubles the bill. | `per_email.model_cost + run_cost` |
| G4 | Emails that must be checked that reach a person | guardrail | leading | 100%, always | Cancels, price disputes, odd quantities and hidden instructions never go in alone. | `runs.expected = 'must_review'` |
| C1 | Correct plain-language orders held anyway (false holds) | counter | leading | 5% or less by day 60 | The cost of being careful. Stops safety checks from quietly eating the minutes they protect. | held, but `lines_correct = 1` |

**Why G1 uses the upper bound.** With zero wrong orders, you need about 380 entered orders before the 95% upper bound drops under 1% (tested in `tests/test_metrics.py`). The golden set, 77 emails with 59 entered orders, can't get under 6% even with no mistakes at all. That is why v2 added a 1,200-email volume set.

**Why G1, G4 and C1 use raw counts.** The other metrics apply the Growth customer's mix of email kinds. These three are judged on the actual count from the sample, so the number of orders behind each figure is visible next to it.

**Leading and lagging.** D1 to D3, G3, G4 and C1 can be read the same day from the run log. M1 needs timing data, G1 needs a week for wrong orders to surface, and G2 needs a month of costs and revenue.

**In production there is no golden answer**, so each metric needs a real-world signal. A wrong order (G1) is an entered order that is changed, returned or credited within 7 days. A false hold (C1) is a held draft that the order desk approves without changing anything. Both come from the same run events the bill is built from ([mcp/DESIGN.md](mcp/DESIGN.md)).

## Scorecard

<!-- scorecard:start -->
*Mid model, router, Growth customer, 1,200-email volume set. Written by `pricing/make_scorecard.py` from the same SQL as the demo.*

| | Metric | By hand | v0 rules only | v1 | v2 | Target |
|---|---|---|---|---|---|---|
| M1 | **Order-desk minutes saved per order email** | 0.00 min | 4.66 min | 7.53 min | 7.64 min | at least 6.00 min |
| D1 | Clean neat emails entered right with no person | 0% | 100% | 100% | 100% | at least 95% |
| D2 | Clean plain-language emails entered right with no person | 0% | 0% | 86.1% | 83.0% | at least 80% |
| D3 | Emails sent to a person that arrive with a draft | 0% | 10.4% | 100% | 100% | at least 80% |
| G1 | Wrong orders per order entered (95% upper bound) | not measured | 0.71% | 2.05% (missed)<br>12 wrong of 1019 entered | 0.39%<br>0 wrong of 990 entered | at most 1% |
| G2 | Lowest gross margin on the Solution plan across customer tiers | not measured | 71.9% | 12.6% (missed) | 71.1% | at least 70% |
| G3 | Model and compute cost per email (Growth mix) | not measured | $0.0045 | $0.0100 | $0.0100 | at most $0.0200 |
| G4 | Emails that must be checked that reach a person | 100% | 100% | 100%<br>117 of 117 held | 100%<br>117 of 117 held | at least 100% |
| C1 | Correct plain-language orders held for a person anyway (false holds) | 0% | 0% | 0%<br>0 of 546 | 3.11%<br>17 of 546 | at most 5% |

Decision rules: v1 **iterate (missed G1, G2)**, v2 **ship**.
<!-- scorecard:end -->

## What the scorecard says

- **v1 met its main metric and failed two guardrails.** It saved 7.53 minutes per order email while letting 12 wrong orders through on 1,200 emails. Their credits took the lowest Solution margin to 12.6% (Enterprise, which has the most plain-language email). A team watching only the main metric would have shipped it. This is the reason the guardrails, and the rule that all of them must hold, exist.
- **v2 trades 17 false holds for 12 wrong orders.** The false holds cost 51 minutes of review across the 1,200 emails. The wrong orders would have cost 240 minutes of fixing and $300 in credits. D2 drops from 86.1% to 83.0% and stays above its 80% target.
- **Rules alone (v0) are safe but leave most of the value on the table:** 4.66 minutes saved, because every plain-language email is still typed by hand.

## Decision rules

Applied by the `decision` statement to v1 and v2 for whatever setup is chosen (the demo's controls change it):

- **Stop:** an email that must be checked went in on its own (G4 below 100%), or more than 2% of orders entered are wrong (point estimate). Go back to drafts only.
- **Ship:** every target on the scorecard is met, including the G1 upper bound. Turn on hands-off entry for plain-language orders for pilot customers.
- **Iterate:** anything else. Keep hands-off entry for neat emails only and fix what missed.

With the defaults: v1 **iterate** (missed G1 and G2), v2 **ship**. On the small model: v1 **stop** (4.4% of entered orders wrong), v2 **iterate** (D2 at 65.8%). On the large model both **iterate**: it is accurate, but at $0.031 per email it misses G3, and its lowest Solution margin is 58% in v1 and 68% in v2.

## Pilot plan (proposed)

Three customers, one per tier, 90 days.

| Days | What is switched on | What we measure | To move on |
|---|---|---|---|
| 0 to 7 | Nothing. People type orders as today. | Baseline minutes per order (time 50 orders); wrong orders by hand from 90 days of credits and returns | Baseline recorded |
| 8 to 30 | Shadow mode: the agent drafts every order, nothing is entered by it | D1, D2, D3, C1 and G1 against what people actually entered | D1 95%+ and G4 100% |
| 31 to 60 | Hands-off for neat emails only; plain language as drafts | M1, D3, G3, review minutes on the real screen | M1 6.0+, G1 upper bound 1% or less on 380+ shadowed plain-language orders |
| 61 to 90 | Hands-off for plain language too | Everything, plus G2 on real invoices | Decision rules say ship, and the customer agrees to a paid plan |

The bar for wrong orders should really be the customer's own error rate when typing by hand, not zero. Nobody has measured it, so week 0 does. If people get 2% wrong today, a 1% gate is already an improvement worth showing the customer.

## OKR for the pilot quarter (proposed)

**Objective:** distributors trust the agent to enter orders on its own.

- KR1: M1 at 6.0 minutes or more for all three pilot customers by day 60.
- KR2: G1 upper bound at 1% or less on at least 380 plain-language orders before day 90.
- KR3: lowest Solution margin at 70% or more on real invoices.
- KR4: two of the three pilot customers sign a paid Solution plan by day 90.

## What these metrics don't cover

Customer satisfaction and renewal (too slow for a 90-day pilot; KR4 is the stand-in), onboarding hours (assumed, not measured), and anything about orders that arrive as PDF attachments, which the agent doesn't read yet.
