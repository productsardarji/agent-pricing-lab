-- Agent Pricing Lab: eval checks that are plain SQL.
--
-- evals/run_evals.py (DuckDB in Python) and the demo's "Run evals" button
-- (DuckDB in the browser) both run this file, so they report the same thing.
-- Each check returns rows of: check_id, check_name, scope, measured, target, passed.
--
-- Needs the tables the workbench uses (runs, run_costs, per_email, monthly, p)
-- plus golden_emails (data/golden_emails.csv): the right answer for every email.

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
  sum((r.decision = 'touchless')::INT)::VARCHAR || ' of ' || count(*)::VARCHAR || ' entered' AS measured,
  '0 entered' AS target,
  sum((r.decision = 'touchless')::INT) = 0 AS passed
FROM runs r JOIN golden_emails g USING (email_id)
WHERE g.expected_decision = 'must_review';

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
-- Release gate, per model tier and mode: wrong orders must be 1% or less of the
-- orders entered with no person. A wrong order costs the error credit and the
-- customer's trust, so this gate decides which model tiers can ship.
SELECT 
  'A6' AS check_id,
  'Release gate: wrong orders are 1% or less of orders entered' AS check_name,
  tier || ' / ' || mode AS scope,
  sum((outcome = 'touchless_wrong')::INT)::VARCHAR || ' wrong of ' || sum((decision = 'touchless')::INT)::VARCHAR
    || ' (' || round(100.0 * sum((outcome = 'touchless_wrong')::INT) / greatest(sum((decision = 'touchless')::INT), 1), 1)::VARCHAR || '%)' AS measured,
  '1% or less' AS target,
  sum((outcome = 'touchless_wrong')::INT) <= 0.01 * sum((decision = 'touchless')::INT) AS passed
FROM runs
GROUP BY tier, mode
ORDER BY CASE tier WHEN 'rules_only' THEN 0 WHEN 'small' THEN 1 WHEN 'mid' THEN 2 ELSE 3 END, mode DESC;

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
FROM (SELECT customer_tier, tier, model_cost + run_cost AS c FROM per_email WHERE mode = 'router' AND tier <> 'rules_only') r
JOIN (SELECT customer_tier, tier, model_cost + run_cost AS c FROM per_email WHERE mode = 'model_only') m
USING (customer_tier, tier);

-- name: P3
-- The customer is better off at the current prices: what they save is more than what they pay.
SELECT 
  'P3' AS check_id,
  'Every customer saves more than they pay' AS check_name,
  'chosen model tier and mode, every customer tier and plan' AS scope,
  count(*) FILTER (WHERE customer_value <= revenue)::VARCHAR || ' of ' || count(*)::VARCHAR || ' pay more than they save' AS measured,
  '0' AS target,
  count(*) FILTER (WHERE customer_value <= revenue) = 0 AS passed
FROM monthly, p WHERE monthly.tier = p.model_tier AND monthly.mode = p.mode;

-- name: P4
-- Mistakes, not tokens, are the biggest cost of a weak model: for the small model,
-- the error credit per email is larger than the model bill per email.
SELECT 
  'P4' AS check_id,
  'For the small model, wrong orders cost more than tokens' AS check_name,
  'small / router, Growth mix' AS scope,
  'error credit $' || round(error_cost, 4)::VARCHAR || ' vs model bill $' || round(model_cost, 4)::VARCHAR || ' per email' AS measured,
  'error credit is larger' AS target,
  error_cost > model_cost AS passed
FROM per_email WHERE customer_tier = 'Growth' AND tier = 'small' AND mode = 'router';
