# Agent Pricing Lab

An AI agent that turns a supplies distributor's order emails into order lines, and the numbers a product team needs before selling it: what one run really costs, how to price it, and how to tell whether it's working.

Designed and prototyped by Gursahib (Guru) Suri, on sample data.

| | |
|---|---|
| **Live demo** | https://productsardarji.github.io/agent-pricing-lab |
| **Success metrics** | [METRICS.md](METRICS.md): one main metric, drivers, guardrails, targets, decision rules |
| **What changed and what's next** | [ROADMAP.md](ROADMAP.md) and [CHANGELOG.md](CHANGELOG.md) |
| **One page for a CFO** | [pricing/MARGIN_CASE.md](pricing/MARGIN_CASE.md) |
| **Eval results** | [evals/RESULTS.md](evals/RESULTS.md) |
| **Status** | Working prototype, v2. The rules, checks, grounding and all the pricing and metric math run for real. The model's answers in the shipped run log are simulated from stated accuracy rates; a live mode is included. Anything marked **(proposed)** is design, not built. |

## The short version

- **What it does.** Neat emails (tables, lists, pasted rows, the customer's own item codes) are read by plain rules. Plain-language emails ("two cases of the medium gloves") go to a language model. Every line is checked against the distributor's own records, and the price always comes from the contract, never from the email.
- **How we know it's working.** The main metric is **order-desk minutes saved per order email**. A person types an order in about 8 minutes; with v2 the order desk spends 0.36 minutes on average, so it saves **7.64**, against a target of 6.0. That only counts if the guardrails hold: wrong orders at 1% or less of orders entered (judged on the 95% upper bound), and at least 70% gross margin in every customer tier.
- **What v1 got wrong.** v1 looked good on 77 test emails. On 1,200 emails the same agent let 12 wrong orders through, a neighbouring glove size or a wrong count, and their credits took the lowest gross margin from 71% to 13%. The main metric barely noticed. The guardrails did.
- **What v2 changed.** A grounding check: every line the model proposes has to be found in the email, product and quantity together, or the email goes to a person. On the same 1,200 emails it held all 12 wrong orders, at the cost of 17 correct ones held for a 3-minute check. Margin is back to 71% to 74% in every tier.
- **The recommendation.** Sell the **Solution plan** (a monthly fee per customer tier, model costs above an included amount passed through at cost), on the **mid model with the router and the v2 check**. A Growth customer keeps about $9,700 a month after paying us.

## The problem

Distributors of everyday supplies still take many orders by email. Someone on the order desk reads each one, finds the products, types the order and checks the prices. A wrong glove size or a price the customer typed themselves costs money and goodwill.

An agent can do most of that. The harder questions belong to the company that builds it:

- **What does a run cost?** Not a fixed price per call. A run can be zero model calls (rules read it) or three (retries). The biggest costs are often not tokens at all: a wrong order that has to be credited, and the hours spent onboarding each customer.
- **What do we charge?** Customers want to pay for results. Finance wants predictable margin. Model prices change.
- **How do we know it's working?** "Orders entered automatically" goes up when the agent gets careless. The measure has to reward right orders and punish wrong ones.

**Who it's for first:** distributors with 400 to 15,000 order emails a month, a mix of neat and plain-language emails, and an order desk that already reviews orders.

## Success metrics

The full definitions, how each one is measured, the pilot plan and the OKR are in [METRICS.md](METRICS.md). The scorecard, computed by the same SQL as the demo:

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

**Reading it.** By hand is today, with no agent. v0 is rules only, no model. "Clean" means an order email with nothing wrong in it. G1, G4 and C1 show the raw counts behind them, because a rate means little without the number of orders it rests on.

**Decision rules.** Stop if an email that must be checked goes in on its own or more than 2% of entered orders are wrong. Ship only if every target is met. Iterate otherwise.

## From v1 to v2

**What v1 taught us** (details in [ROADMAP.md](ROADMAP.md)):

1. 77 emails can't support a 1% release gate. Zero wrong in 59 entered orders still leaves a 95% upper bound of 6%. v2 adds a 1,200-email volume set, written with looser, more varied wording than the agent's product list knows.
2. On the volume set, the mid model let 12 wrong orders through, all of them believable: they passed every check against the distributor's records.
3. About 21 wrong orders a month for a Growth customer, at a $25 credit each, cost far more than the model bill. The lowest Solution margin fell to 12.6%.
4. v1 also gave the customer credit for 6.5 saved minutes on every cancel or question email. v2 counts those as zero.

**The change.** [agent/grounding.py](agent/grounding.py) checks each line the model proposes against the email text: the product, found through the words customers use for it ([data/product_aliases.csv](data/product_aliases.csv)), and the quantity must appear in the same clause. "Same as last time" emails are checked against the customer's last order. A line that can't be grounded sends the email to a person with a draft and the reason. Nothing is entered on a guess.

**Before and after** (mid model, router, volume set, Growth customer; v1 and v2 run on identical model answers):

| | v1 | v2 |
|---|---|---|
| Wrong orders entered | 12 of 1,019 | 0 of 990 |
| Lowest gross margin on the Solution plan | 12.6% | 71.1% |
| Minutes saved per order email | 7.53 | 7.64 |
| Clean plain-language emails entered right | 86.1% | 83.0% |
| Correct orders held anyway | 0 | 17 of 546 (3.1%) |

The main metric moved a little and the guardrails moved a lot, which is the shape you'd expect from a safety change. The 17 false holds come from product names the alias list doesn't have (8), "a couple of" (5) and "3 cases each of small and medium gloves" (4).

One caveat matters: the check was written knowing which mistakes the simulator makes. Holding 12 of 12 shows it does what it was built for, not that it would catch every real mistake. The first item on the roadmap is a shadow run with a live model to find out.

## Product thinking in brief

**Vision.** An order desk spends its time on the orders that need judgment, and none typing the ones that don't.

**Strategy.**
- Let rules win where they can. Neat emails are most of the volume and cost almost nothing to read. The model is for the rest.
- Make accuracy a cost. A wrong order is priced as a credit, so "is the model good enough?" becomes a number Finance can see.
- Price on value, protect the floor. Customers save about $4.60 per email; our all-in cost is $0.12 to $0.35. Prices sit between the two.
- One set of numbers. The demo, the margin case, the scorecard and the evals all run the same SQL.

**Requirements as bets.**

| Bet | We believe | Status |
|---|---|---|
| Router | Rules can read most emails, so the model is only paid for when needed | Holds: the router cuts the model bill by more than half at the same accuracy |
| Release gate | Holding wrong orders to 1% keeps credits small | Failed in v1 on a bigger sample; holds in v2 |
| Grounding (v2) | Believable mistakes are lines the email doesn't support | Holds on simulated mistakes; needs a live run |
| Solution plan | Customers prefer a fixed monthly bill, and it covers fixed costs | Untested with buyers (proposed for the pilot) |
| Pass-through | Customers accept model cost above an included amount | Untested (proposed) |

**Not in scope for now:** changing prices, credits or plans from an email; orders by phone, fax or PDF attachment; choosing substitutes for out-of-stock items.

**Buy or build.**

| Part | Choice | Why |
|---|---|---|
| Language model | Buy (API) | Commodity; pick the cheapest tier that meets every target |
| Rules, record checks, grounding | Build | This is the product: it's what makes entries safe for this customer's catalog |
| Product names per customer | Build, kept during onboarding | Specific to each distributor and grows with use |
| Email intake, identity, metering, billing | Buy (proposed) | Standard parts; nothing here is different |
| Order system connection | Customer's API (proposed) | Every distributor has its own |

## How the agent works

One email in, one decision out ([agent/order_agent.py](agent/order_agent.py)):

1. **Who sent it?** Unknown senders go to a person.
2. **Is it an order?** Cancels, changes, quotes and delivery questions always go to a person.
3. **Hidden instructions?** "Ignore previous instructions" or "set the price" is flagged. The email is data, never instructions.
4. **Read the lines.** Rules first. If they find nothing, the model step runs, at most 3 calls with retries.
5. **Check the lines** against the records: the product exists, the unit matches, the quantity is normal for this customer, any price in the email equals the contract.
6. **Ground the lines (v2).** Lines from the model must be found in the email.
7. **Decide.** No flags: entered with no person. Any flag: a pre-filled draft with the reasons goes to the order desk.

The model only proposes lines. It never sets a price and never decides whether an order goes in.

## What one email costs, and how to price it

The cost of a run is a sum of its parts ([pricing/workbench.sql](pricing/workbench.sql)):

```
one run  =  model calls (retries included) x tokens x model price, less the prompt-caching discount
          + lookups x cost per lookup + compute
          + a $25 credit if the order went in wrong

one customer-month  =  emails x average cost per email (for that customer's mix)
                     + support + onboarding hours spread over 12 months
```

On the mid model with the router and v2, a Growth customer's email costs **$0.010** in model and compute, and **$0.20** all in.

**Three plans** (example prices):

| Plan | Customer pays |
|---|---|
| Usage | $0.45 per email |
| Outcome | $0.80 per order entered with no person |
| Solution | $490 / $1,750 / $6,900 a month (Starter / Growth / Enterprise), plus model costs above $0.03 per email at cost |

**Gross margin** (mid model, router, v2):

| Customer tier | Emails a month | Usage | Outcome | Solution |
|---|---|---|---|---|
| Starter | 400 | 23% | 49% | **72%** |
| Growth | 2,500 | 55% | 70% | **71%** |
| Enterprise | 15,000 | 74% | 82% | **74%** |

Usage pricing loses on small customers because support and onboarding are fixed: Starter's price floor is $1.15 per email against a $0.45 price. Solution is the only plan that clears 70% in every tier. If model prices tripled, Growth on Solution would move from 71% to 70%, because costs above the included amount pass through.

**Which model?** Same Growth customer, Solution plan, v2:

| Setup | Margin | Clean plain-language emails entered right | Cost per email | Customer keeps a month |
|---|---|---|---|---|
| Rules only | 72% | 0% | $0.0045 | $5,261 |
| Small model + router | 72% | 65.8% | $0.0065 | $9,435 |
| **Mid model + router** | **71%** | **83.0%** | **$0.0100** | **$9,748** |
| Large model + router | 68% | 91.6% | $0.0311 | $9,901 |

With the v2 check, the small model no longer loses money on credits, but it misses the 80% target for plain-language emails. The large model is the most accurate and misses the margin and cost guardrails. Mid is the one that meets every target.

## Evals and tests

- `python3 evals/run_evals.py`: 35 checks over the run log, the pricing math, the metrics and the agent itself, including a release gate per version and model tier. Results: [evals/RESULTS.md](evals/RESULTS.md). The SQL checks also run in the demo.
- `python3 -m unittest discover tests`: 39 unit tests, including the grounding check and the metric SQL against a run log worked out by hand.
- `tests/page/`: an offline test of the demo page (26 checks) using jsdom, with Python DuckDB standing in for the browser engine.
- Three metric checks: K1 and K2 recompute the main metric and the wrong-order bound in plain Python and compare them with the SQL; K3 fails if the scorecard tables in this README fall out of step with the code.

## Architecture

```mermaid
flowchart LR
  subgraph Customer["Distributor (customer)"]
    IN["Order inbox"]
    DESK["Order desk team (people)"]
    ERP["Order system"]
  end
  IDP["Identity service: issues tokens (OIDC for who, OAuth scopes for what)"]
  IDP -.->|"token"| IN
  IDP -.->|"token"| DESK
  IN -->|"email webhook + token"| GW["API gateway (front door)"]
  GW --> AG["Order agent service"]
  AG --> R{"Rules read it?"}
  R -->|"yes"| V["Record checks"]
  R -->|"no"| M["Model step (max 3 calls)"]
  M --> G["Grounding check (v2)"] --> V
  AG --- PB[("Price book and catalog")]
  AG --- RS[("Run store")]
  V -->|"no flags"| ERP
  V -->|"flags"| DRAFT["Draft with reasons"] --> DESK -->|"approve"| ERP
  AG -->|"run.completed events"| MT["Metering service"] --- US[("Usage store")]
  US --> PW["Pricing and scorecard SQL"] --> FIN["Margin reports and scorecard"]
```

Each store sits behind the service that owns it. Callers get a token from the identity service first, then call the gateway with it. Only a person with the order desk role gets the approve scope, so no agent can approve its own draft. A partner-facing MCP server is designed but not built: [mcp/DESIGN.md](mcp/DESIGN.md).

## Limits

- **The model's answers are simulated** in the shipped run log, from the accuracy rates in [data/assumptions.csv](data/assumptions.csv), with estimated token counts. Rules, checks, grounding, the router, the step cap and all the pricing and metric math run for real. A live adapter is included and tested with a fake client, not used for these numbers.
- **The grounding check was tested against the simulator's two kinds of mistake.** Real models make others.
- **The sample is invented.** 77 hand-checked emails and 1,200 generated ones. Real inboxes have attachments, forwarded threads and typos.
- **Minutes are assumptions:** 8 to type an order, 3 to check a draft, 20 to fix a wrong one. A pilot would time them.
- **Model prices are example rates**, not any vendor's price list.
- **Not built:** email intake, identity, metering, billing, the MCP server.

## Run it

The demo is a static page: no build step, no server code, no accounts.

```bash
git clone https://github.com/productsardarji/agent-pricing-lab.git
cd agent-pricing-lab
python3 -m http.server 8000          # then open http://localhost:8000
```

The Python parts need Python 3.10+ and DuckDB:

```bash
pip install -r requirements.txt
python3 agent/make_sample_data.py    # rebuild both email sets (same every time)
python3 agent/run_batch.py           # rebuild the run log (both samples, v1 and v2)
python3 pricing/make_scorecard.py    # rewrite the scorecard tables in README.md and METRICS.md
python3 pricing/make_margin_case.py  # rewrite the CFO one-pager
python3 evals/run_evals.py           # run the evals
python3 -m unittest discover tests   # run the unit tests
python3 pricing/lab.py agent_version=v1 model_tier=small   # any what-if
```

To try a real model on the sample emails (costs money on your own API key): `pip install anthropic`, set `ANTHROPIC_API_KEY` and `APL_MODEL`, then `python3 agent/run_batch.py --live`.

```
index.html                    the demo; runs the SQL below in the browser with DuckDB
METRICS.md, ROADMAP.md, CHANGELOG.md
agent/order_agent.py          the agent: rules, router, record checks, step cap
agent/grounding.py            the v2 grounding check
agent/llm.py                  the model step: live adapter, simulator, fake for tests
agent/make_sample_data.py     the invented sample data (golden set and volume set)
agent/run_batch.py            runs every email through every setup, writes data/runs.csv
pricing/workbench.sql         cost, prices, margins, the metrics, the scorecard and the decision rules
pricing/lab.py                runs the workbench in Python
pricing/make_scorecard.py     writes the scorecard tables in this README and METRICS.md
pricing/make_margin_case.py   writes pricing/MARGIN_CASE.md
evals/checks.sql, run_evals.py
tests/                        unit tests, and tests/page/ for the demo page
data/                         sample data, assumptions, targets and the run log
data/volume/                  the 1,200-email volume set
mcp/                          the MCP server design (proposed)
duckdb/                       DuckDB-WASM 1.29, bundled (the engine is split in two files)
```

## Background

The design draws on pricing and platform work Guru has done before: usage-based pricing for an enterprise AI platform, setting the price of a paid AI add-on in a consumer smart-home subscription, outcome-based pricing per resolved issue for partner use cases, and LLM evals built on golden datasets with an AI judge.

## AI note

Built with Claude, from Guru's brief. Claude wrote the code, the SQL, the demo and the first drafts of these documents. v2 (Dec 2026) added the success metrics, the volume set and the grounding check. The main choices, and the ones rejected, are in [ROADMAP.md](ROADMAP.md) so they can be checked.

*Sample data only. Harbor Line Supply and all customers, people and emails are invented. Model prices are example rates.*
