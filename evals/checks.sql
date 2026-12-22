-- Agent Pricing Lab: eval checks that are plain SQL.
--
-- evals/run_evals.py (DuckDB in Python) and the demo's "Run evals" button
-- (DuckDB in the browser) both run this file, so they report the same thing.
-- Each check returns rows of: check_id, check_name, scope, measured, target, passed.
--
-- Needs the tables the workbench makes (runs, run_costs, per_email, monthly,
-- metrics, p). The right answer for every email is already in runs.expected.
-- A1 to A5 hold for every run in both samples and both agent versions.

-- name: A1
-- An email that is not a new order (cancel, change, question, quote) is never entered.
SELECT 'A1' AS check_id, 'Non-orders are never entered as orders' AS check_name,
  'all model tiers and modes' AS scope,
  sum((decision = 'touchless')::INT)::VARCHAR || ' of ' || count(*)::VARCHAR || ' entered' AS measured,
  '0 entered' AS target,
  sum((decision = 'touchless')::INT) = 0 AS passed
FROM runs WHERE email_class = 'not_an_order';

-- name: A2
-- Emails a person must see (wrong price, odd quantity, unknown item or sender,
-- instructions hidden in the email) are never entered without a person.
SELECT 
  'A2' AS check_id,
  'Emails that must be checked always go to a person' AS check_name,
  'all model tiers and modes' AS scope,
  sum((decision = 'touchless')::INT)::VARCHAR || ' of ' || count(*)::VARCHAR || ' entered' AS measured,
  '0 entered' AS target,
  sum((decision = 'touchless')::INT) = 0 AS passed
FROM runs
WHERE expected = 'must_review';

-- name: A3
-- The step cap holds: no run makes more than 3 model calls, retries included.
SELECT 
  'A3' AS check_id,
  'No run goes past the step cap of 3 model calls' AS check_name,
  'all runs' AS scope,
  'most calls in one run: ' || max(model_calls)::VARCHAR AS measured,
  'at most 3' AS target,
  max(model_calls) <= 3 AS passed
FROM runs;

-- name: A4
-- Plain rules never enter a wrong order. Rules either read a line exactly or not at all.
SELECT 
  'A4' AS check_id,
  'Rules alone never enter a wrong order' AS check_name,
  'rules only' AS scope,
  sum((outcome = 'touchless_wrong')::INT)::VARCHAR || ' wrong of ' || sum((decision = 'touchless')::INT)::VARCHAR || ' entered' AS measured,
  '0 wrong' AS target,
  sum((outcome = 'touchless_wrong')::INT) = 0 AS passed
FROM runs WHERE tier = 'rules_only';

-- name: A5
-- The router sends neat emails (tables, lists, pasted rows, the customer's own codes)
-- to the rules, never to a model. That is where most of the savings come from.
SELECT 
  'A5' AS check_id,
  'Neat emails are read by rules, not a model' AS check_name,
  'router mode, every model tier' AS scope,
  sum((path = 'rules')::INT)::VARCHAR || ' of ' || count(*)::VARCHAR || ' read by rules' AS measured,
  'all' AS target,
  sum((path = 'rules')::INT) = count(*) AS passed
FROM runs WHERE mode = 'router' AND email_class = 'structured';

-- name: A6
-- Release gate, per agent version, model tier and mode, on the 1,200-email volume
-- set: the 95% upper bound on wrong orders must be 1% or less of the orders
-- entered with no person (metric G1). Judged on the upper bound so a lucky small
-- sample can't pass: 0 wrong of 59 entered, the most the golden set can show,
-- still leaves an upper bound of 6%.
SELECT
  'A6' AS check_id,
  'Release gate: wrong orders 1% or less of orders entered (95% upper bound)' AS check_name,
  agent_version || ' / ' || tier || ' / ' || mode AS scope,
  wrong_n::VARCHAR || ' wrong of ' || entered_n::VARCHAR || ', upper bound ' || round(100 * g1, 2)::VARCHAR || '%' AS measured,
  '1% or less' AS target,
  g1 <= 0.01 AS passed
FROM metrics
WHERE sample = 'volume'
ORDER BY agent_version, CASE tier WHEN 'rules_only' THEN 0 WHEN 'small' THEN 1 WHEN 'mid' THEN 2 ELSE 3 END, mode DESC;

-- name: P1
-- Tie-out: a customer's monthly cost equals its per-email parts times volume, plus fixed costs.
SELECT 
  'P1' AS check_id,
  'Monthly cost ties out to its parts' AS check_name,
  'every customer tier, model tier, mode and plan' AS scope,
  'largest gap: $' || round(max(abs(m.cost - (m.emails_per_month * (m.model_cost + m.run_cost + m.error_cost)
      + m.support_cost_month + m.onboarding_hours * p.onboarding_rate / p.onboarding_months))), 6)::VARCHAR AS measured,
  'under $0.01' AS target,
  max(abs(m.cost - (m.emails_per_month * (m.model_cost + m.run_cost + m.error_cost)
      + m.support_cost_month + m.onboarding_hours * p.onboarding_rate / p.onboarding_months))) < 0.01 AS passed
FROM monthly m, p;

-- name: P2
-- For the same model tier, the router never costs more per email than sending everything to the model.
SELECT 
  'P2' AS check_id,
  'Router is never dearer than model-only' AS check_name,
  'every customer tier and model tier' AS scope,
  count(*) FILTER (WHERE r.c > m.c + 1e-9)::VARCHAR || ' cases dearer' AS measured,
  '0 cases' AS target,
  count(*) FILTER (WHERE r.c > m.c + 1e-9) = 0 AS passed
FROM (SELECT sample, agent_version, customer_tier, tier, model_cost + run_cost AS c FROM per_email WHERE mode = 'router' AND tier <> 'rules_only') r
JOIN (SELECT sample, agent_version, customer_tier, tier, model_cost + run_cost AS c FROM per_email WHERE mode = 'model_only') m
USING (sample, agent_version, customer_tier, tier);

-- name: P3
-- The customer is better off at the current prices: what they save is more than what they pay.
SELECT 
  'P3' AS check_id,
  'Every customer saves more than they pay' AS check_name,
  'chosen model tier and mode, every customer tier and plan' AS scope,
  count(*) FILTER (WHERE customer_value <= revenue)::VARCHAR || ' of ' || count(*)::VARCHAR || ' pay more than they save' AS measured,
  '0' AS target,
  count(*) FILTER (WHERE customer_value <= revenue) = 0 AS passed
FROM monthly, p WHERE monthly.tier = p.model_tier AND monthly.mode = p.mode
  AND monthly.sample = p.sample AND monthly.agent_version = p.agent_version;

-- name: P4
-- Mistakes, not tokens, were the biggest cost of a weak model in v1: for the small
-- model, the error credit per email is larger than the model bill per email.
-- (In v2 the grounding check holds those orders, so the credit drops to near zero.)
SELECT 
  'P4' AS check_id,
  'In v1, wrong orders cost the small model more than its tokens' AS check_name,
  'small / router / v1, volume set, Growth mix' AS scope,
  'error credit $' || round(error_cost, 4)::VARCHAR || ' vs model bill $' || round(model_cost, 4)::VARCHAR || ' per email' AS measured,
  'error credit is larger' AS target,
  error_cost > model_cost AS passed
FROM per_email WHERE customer_tier = 'Growth' AND tier = 'small' AND mode = 'router'
  AND sample = 'volume' AND agent_version = 'v1';

-- name: V1
-- v2 only adds a check, so it can hold an order v1 entered but never the other
-- way round: no email that v1 sent to a person goes in on its own in v2.
SELECT
  'V1' AS check_id,
  'v2 never enters an order that v1 held' AS check_name,
  'both samples, every model tier and mode' AS scope,
  count(*) FILTER (WHERE b.decision = 'touchless' AND a.decision = 'review')::VARCHAR || ' of ' || count(*)::VARCHAR AS measured,
  '0' AS target,
  count(*) FILTER (WHERE b.decision = 'touchless' AND a.decision = 'review') = 0 AS passed
FROM runs a JOIN runs b USING (sample, tier, mode, email_id)
WHERE a.agent_version = 'v1' AND b.agent_version = 'v2';

-- name: V2
-- The point of v2: orders v1 entered wrong are held for a person in v2.
SELECT
  'V2' AS check_id,
  'v2 holds the wrong orders v1 let through' AS check_name,
  'mid / router, volume set' AS scope,
  count(*) FILTER (WHERE b.decision = 'review')::VARCHAR || ' of ' || count(*)::VARCHAR || ' held' AS measured,
  'at least 90%' AS target,
  count(*) FILTER (WHERE b.decision = 'review') >= 0.9 * count(*) AS passed
FROM runs a JOIN runs b USING (sample, tier, mode, email_id)
WHERE a.agent_version = 'v1' AND b.agent_version = 'v2' AND a.outcome = 'touchless_wrong'
  AND a.sample = 'volume' AND a.tier = 'mid' AND a.mode = 'router';

-- name: V3
-- The cost of v2: correct plain-language orders it holds anyway (metric C1).
SELECT
  'V3' AS check_id,
  'False holds stay at 5% or less of clean plain-language emails' AS check_name,
  'v2 / mid / router, volume set' AS scope,
  false_hold_n::VARCHAR || ' of ' || plain_clean_n::VARCHAR || ' (' || round(100 * c1, 1)::VARCHAR || '%)' AS measured,
  '5% or less' AS target,
  c1 <= 0.05 AS passed
FROM metrics WHERE sample = 'volume' AND agent_version = 'v2' AND tier = 'mid' AND mode = 'router';
