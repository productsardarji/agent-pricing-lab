# Roadmap

What v1 taught us, the one change built for v2, and what comes next. Each item is written as a bet: what we believe, the metric it should move, how we'll know, and what would make us drop it. Metric IDs (M1, D2, G1...) are defined in [METRICS.md](METRICS.md).

## What v1 taught us

v1 (Dec 14) was checked against the 77-email golden set. On it, the mid model entered 59 orders with no mistakes, and the margin case said 71% gross margin on the Solution plan for a Growth customer. Running the same agent, with the same assumed accuracy, over 1,200 emails changed the picture:

1. **77 emails can't support a release gate.** Zero wrong in 59 entered orders still leaves a 95% upper bound of 6%. The gate in v1 passed because the sample was too small to fail it.
2. **The mid model let 12 wrong orders through** (12 of 1,019 entered; upper bound 2.05%). Every one passed every record check: the product exists, the unit matches, the quantity is normal, no price in the email. They were believable mistakes, a neighbouring glove size or a wrong count. Eight were in plain-language emails and four in "same as last time" emails.
3. **Credits, not tokens, moved the margin.** About 21 wrong orders a month for a Growth customer at $25 each took Growth on Solution from 71% to 42%, and Enterprise to 13%, because Enterprise has the most plain-language email. The model bill was $0.005 per email throughout.
4. **The main metric didn't notice.** v1 still saved 7.53 minutes per order email. Guardrails G1 and G2 caught it; M1 alone would have shipped it.
5. **A bigger model isn't the fix.** The large model made 2 mistakes in 1,053 orders but costs three times as much per email, which breaks G3 and keeps the lowest Solution margin under 70%.

There was also a mistake in how v1 counted value: it gave the customer 6.5 saved minutes for every cancel or question email, as if a person would have typed an order. v2 counts those as 0. Value per email fell about 4% and every customer still saves far more than they pay.

## The v2 change: ground every model line in the email (built)

**Bet.** Most wrong orders that pass the record checks are lines the email doesn't support: the email says "medium gloves" and the line says large, or "two cases" and the line says 12. If every line the model proposes has to be found in the email, product and quantity in the same clause, those orders get held for a person instead of entered.

- **Should move:** G1 (wrong orders) down to the 1% bound, G2 (margin) back above 70%.
- **Will cost:** some correct orders held when a customer writes something the agent can't match. Measured as C1 (false holds).
- **How we'll know:** rerun the 1,200-email volume set with v1 and v2 on identical model answers (the simulator is seeded per email), so any difference comes from the check alone.
- **Drop it if:** C1 goes above 5%, or D2 falls below 80%. Then the check would be costing more minutes than it saves, and a different fix is needed.

**What was built.** `agent/grounding.py` and `data/product_aliases.csv`, the words customers use for each product, kept per distributor during onboarding. Longest name wins, so "lids for the 12 oz cups" names the lids, and numbers that describe a product ("12 oz", "5 litre") aren't read as quantities. "Same as last time" emails are checked against the customer's last order. Tests: `tests/test_grounding.py`.

**Result** (mid model, router, Growth customer, volume set):

| | v1 | v2 | Target |
|---|---|---|---|
| Wrong orders entered | 12 of 1,019 | 0 of 990 | |
| G1 wrong orders, 95% upper bound | 2.05% | 0.39% | 1% or less |
| G2 lowest Solution margin | 12.6% | 71.1% | 70%+ |
| M1 minutes saved per order email | 7.53 | 7.64 | 6.0+ |
| D2 clean plain-language entered right | 86.1% | 83.0% | 80%+ |
| C1 false holds | 0 of 546 | 17 of 546 (3.1%) | 5% or less |

The main metric moved only a little, because each wrong order is a small share of 1,200 emails. The guardrails moved a lot. That's the expected shape for a safety change.

**Where the 17 false holds came from**, read from the runs: 8 product names the alias list doesn't have ("S nitrile gloves", "eye protection", "coffee machine filters"), 5 uses of "a couple of", which can mean 2 or 3 and should be held, and 4 emails that give one quantity for two products ("3 cases each of small and medium gloves").

**Be honest about this result.** The check was written knowing which mistakes the simulator makes (sizes and counts). Catching 12 of 12 says the check does what it was built to do, not that it would catch 12 of 12 real mistakes. A real model will make other kinds of mistakes, like inventing a product the customer never mentioned or splitting one line into two. The first item below is how we'd find out.

**Considered and not chosen:**
- *Use the large model for plain-language emails.* Fewer mistakes, but cost per email triples and the lowest margin stays under 70%.
- *Drafts only for every plain-language email.* Zero wrong orders, but D2 goes to 0% and M1 drops to about 6.7 minutes, close to the 6.0 target with little room for a messier real inbox.
- *Lower the credit per wrong order.* Fixes the margin on paper and does nothing for the customer.

## Next, in order

| # | Bet | Moves | Expected impact | Effort |
|---|---|---|---|---|
| 1 | Shadow run with a live model on real emails | confidence in every number | High: everything above rests on simulated answers | Medium |
| 2 | Repeat orders read by rules | D2, G3, G1 | About +2 points on D2; removes the source of 4 of v1's 12 wrong orders | Low |
| 3 | Learn product names from approved drafts | C1, D2 | C1 from 3.1% to about 1.6% (8 of 17 holds) | Medium |

### 1. Shadow run with a live model

- **We believe** the live mid model's accuracy on real plain-language emails is close to what the simulator assumes (88%), and the grounding check holds its believable mistakes.
- **Moves:** nothing directly. It tells us whether D2, G1 and C1 are real.
- **How we'll know:** four weeks in shadow mode at one pilot customer (`agent/run_batch.py --live` writes the same run log), at least 380 plain-language orders, each compared with what the order desk actually entered.
- **Drop or rethink if:** real D2 is under 70% or the G1 upper bound is over 2%. Then the model step needs work before any pricing decision means anything.

### 2. Repeat orders read by rules

- **We believe** "repeat our last order" emails don't need a model at all: copying the customer's last order is exact.
- **Moves:** D2 by about 2 points (repeat orders are 12% of plain-language emails, and the model gets 79% of them right), G3 slightly down, and four of v1's twelve wrong orders could no longer happen.
- **How we'll know:** add a repeat rule to `rules_extract`, rerun both samples, compare v2 and v3 on the scorecard.
- **Drop if:** "last order" turns out to be ambiguous for real customers, for example a customer with several delivery sites that each order differently.

### 3. Learn product names from approved drafts

- **We believe** most false holds are names a customer uses over and over. When the order desk approves a held draft whose only flag is `not_grounded`, the phrase and the product it meant can be offered to the onboarding engineer as a new alias.
- **Moves:** C1 down by about half on the sample (the 8 holds from unknown names), D2 up by the same emails.
- **How we'll know:** track C1 per customer per week after go-live; it should fall week on week.
- **Drop if:** more than 5% of proposed aliases are wrong when reviewed. A bad alias is a new path for wrong orders, which is the thing v2 exists to stop.

### Parked

- *Parse "N each of A and B".* 4 of 17 false holds, low effort. Small enough to fold into item 3.
- *Ask the model again when a line fails grounding.* Might rescue some held orders, but a model checking its own answer tends to agree with itself. Revisit after the live run shows what real mistakes look like.
- *An onboarding fee for Starter customers.* Starter on the Usage plan makes 23% because support and onboarding are fixed costs. The Solution plan already covers this at 72%, so a fee only matters if Starter customers refuse Solution.
