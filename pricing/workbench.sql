-- Agent Pricing Lab: the pricing workbench, as plain SQL.
--
-- The demo page (index.html, DuckDB in the browser) and pricing/make_margin_case.py
-- (DuckDB in Python) run this same file, statement by statement, so the page,
-- the margin case and the evals can't drift apart.
--
-- Input tables (loaded before this file runs):
--   runs            data/runs.csv            one row per agent run (email x model tier x mode)
--   model_prices    data/model_prices.csv    example price per million tokens, per model tier
--   customer_tiers  data/customer_tiers.csv  Starter / Growth / Enterprise: volume, mix, fees
--   p               data/pricing_defaults.csv (one row; the demo's controls overwrite it)
--
-- Plain words used below
--   cost to serve   what one email costs us to process, all in
--   touchless       an order entered with no person touching it
--   price floor     the lowest price that still hits the gross margin target
--   pass-through    model costs above a cap, billed to the customer at cost

-- name: run_costs
-- What each run cost us, as a sum of its parts. A run is not one model call:
-- it is model calls (retries included) + tool lookups + compute + the credit we
-- owe when an order goes in wrong.
CREATE OR REPLACE TABLE run_costs AS
SELECT
  r.*,
  r.model_calls * p.context_tokens_per_call                                   AS context_tokens,
  ( (r.input_tokens - r.cached_input_tokens * p.use_cache + r.model_calls * p.context_tokens_per_call)
      * mp.usd_per_m_input
    + r.cached_input_tokens * p.use_cache * mp.usd_per_m_input * (1 - mp.cached_input_discount)
    + r.output_tokens * mp.usd_per_m_output
  ) / 1e6 * p.model_price_mult                                                 AS model_cost,
  r.tool_calls * p.tool_cost_per_call                                          AS tool_cost,
  p.infra_per_run                                                              AS infra_cost,
  CASE WHEN r.outcome = 'touchless_wrong' THEN p.error_credit ELSE 0 END       AS error_cost
FROM runs r
JOIN model_prices mp ON mp.tier = r.tier
CROSS JOIN p;

-- name: class_avgs
-- Averages per kind of email, so a customer's own mix can be applied later.
CREATE OR REPLACE TABLE class_avgs AS
SELECT tier, mode, email_class,
  count(*)                                              AS n,
  avg(model_cost)                                       AS model_cost,
  avg(tool_cost + infra_cost)                           AS run_cost,
  avg(error_cost)                                       AS error_cost,
  avg((outcome = 'touchless_correct')::INT)             AS touchless_rate,
  avg((outcome = 'touchless_wrong')::INT)               AS wrong_rate,
  avg((outcome = 'review')::INT)                        AS review_rate,
  avg(review_minutes)                                   AS review_minutes,
  avg(model_calls)                                      AS model_calls,
  avg(input_tokens + context_tokens + output_tokens)    AS tokens
FROM run_costs
GROUP BY ALL;

-- name: per_email
-- Expected numbers for one email from each customer tier, for every model tier
-- and mode: the customer's mix of email kinds applied to the class averages.
CREATE OR REPLACE TABLE per_email AS
WITH w AS (
  SELECT ct.customer_tier, ct.emails_per_month,
         p.not_order_share                                                       AS w_not_order,
         (1 - p.not_order_share) * least(greatest(ct.plain_language_share + p.plain_shift, 0), 1) AS w_unstructured,
         (1 - p.not_order_share) * (1 - least(greatest(ct.plain_language_share + p.plain_shift, 0), 1)) AS w_structured
  FROM customer_tiers ct CROSS JOIN p
)
SELECT w.customer_tier, w.emails_per_month, a.tier, a.mode,
  sum(a.model_cost * CASE a.email_class WHEN 'structured' THEN w_structured WHEN 'unstructured' THEN w_unstructured ELSE w_not_order END) AS model_cost,
  sum(a.run_cost   * CASE a.email_class WHEN 'structured' THEN w_structured WHEN 'unstructured' THEN w_unstructured ELSE w_not_order END) AS run_cost,
  sum(a.error_cost * CASE a.email_class WHEN 'structured' THEN w_structured WHEN 'unstructured' THEN w_unstructured ELSE w_not_order END) AS error_cost,
  sum(a.touchless_rate * CASE a.email_class WHEN 'structured' THEN w_structured WHEN 'unstructured' THEN w_unstructured ELSE w_not_order END) AS touchless_rate,
  sum(a.wrong_rate * CASE a.email_class WHEN 'structured' THEN w_structured WHEN 'unstructured' THEN w_unstructured ELSE w_not_order END) AS wrong_rate,
  sum(a.review_minutes * CASE a.email_class WHEN 'structured' THEN w_structured WHEN 'unstructured' THEN w_unstructured ELSE w_not_order END) AS review_minutes
FROM class_avgs a CROSS JOIN w
GROUP BY ALL;

-- name: monthly
-- One customer's month, per plan. Fixed costs (support, plus onboarding hours
-- spread over onboarding_months) sit on top of the per-email costs.
CREATE OR REPLACE TABLE monthly AS
WITH base AS (
  SELECT pe.*, ct.support_cost_month, ct.onboarding_hours, ct.solution_fee_month,
    pe.emails_per_month * (pe.model_cost + pe.run_cost + pe.error_cost)          AS variable_cost,
    ct.support_cost_month + ct.onboarding_hours * p.onboarding_rate / p.onboarding_months AS fixed_cost,
    pe.emails_per_month * pe.model_cost                                           AS model_bill,
    pe.emails_per_month * (p.manual_minutes - pe.review_minutes) / 60 * p.customer_hourly AS customer_value
  FROM per_email pe
  JOIN customer_tiers ct USING (customer_tier)
  CROSS JOIN p
)
SELECT b.*, plan.plan,
  CASE plan.plan
    WHEN 'Usage'    THEN b.emails_per_month * p.price_per_email
    WHEN 'Outcome'  THEN b.emails_per_month * b.touchless_rate * p.price_per_touchless
    WHEN 'Solution' THEN b.solution_fee_month
                         + greatest(b.model_bill - b.emails_per_month * p.pass_cap_per_email, 0)
  END                                                                            AS revenue,
  b.variable_cost + b.fixed_cost                                                 AS cost
FROM base b
CROSS JOIN (VALUES ('Usage'), ('Outcome'), ('Solution')) plan(plan)
CROSS JOIN p;

-- name: margin_by_tier
-- The table a CFO reads: for the chosen model tier and mode, every customer tier x plan.
SELECT customer_tier, plan,
  round(revenue, 2)                                         AS revenue,
  round(cost, 2)                                            AS cost,
  round(revenue - cost, 2)                                  AS gross_profit,
  round(CASE WHEN revenue > 0 THEN (revenue - cost) / revenue END, 4) AS gross_margin,
  round(customer_value - revenue, 2)                        AS customer_net_saving,
  round(touchless_rate, 4)                                  AS touchless_rate
FROM monthly, p
WHERE monthly.tier = p.model_tier AND monthly.mode = p.mode
ORDER BY CASE customer_tier WHEN 'Starter' THEN 1 WHEN 'Growth' THEN 2 ELSE 3 END,
         CASE plan WHEN 'Usage' THEN 1 WHEN 'Outcome' THEN 2 ELSE 3 END;

-- name: cost_per_email
-- Cost to serve one email, part by part, for every model tier and mode
-- (Growth customer mix). Shows where the money goes.
SELECT tier, mode,
  round(model_cost, 5) AS model_cost,
  round(run_cost, 5)   AS run_cost,
  round(error_cost, 5) AS error_cost,
  round(model_cost + run_cost + error_cost, 5) AS cost_per_email,
  round(touchless_rate, 4) AS touchless_rate,
  round(wrong_rate, 4) AS wrong_rate
FROM per_email
WHERE customer_tier = 'Growth'
ORDER BY CASE tier WHEN 'rules_only' THEN 0 WHEN 'small' THEN 1 WHEN 'mid' THEN 2 ELSE 3 END, mode DESC;

-- name: price_window
-- The price floor (cost plus margin target) and the value ceiling (what the
-- customer saves), for each customer tier, chosen model tier and mode.
SELECT m.customer_tier,
  round(m.cost / m.emails_per_month, 4)                                         AS all_in_cost_per_email,
  round(m.cost / m.emails_per_month / (1 - p.gm_target), 4)                      AS usage_floor,
  round(m.cost / (m.emails_per_month * m.touchless_rate) / (1 - p.gm_target), 4) AS outcome_floor,
  round(m.customer_value / m.emails_per_month, 4)                               AS value_per_email,
  round(m.customer_value / (m.emails_per_month * m.touchless_rate), 4)          AS value_per_touchless,
  p.price_per_email, p.price_per_touchless
FROM monthly m, p
WHERE m.tier = p.model_tier AND m.mode = p.mode AND m.plan = 'Usage'
ORDER BY m.emails_per_month;

-- name: tier_compare
-- Same customer (Growth), same Solution plan: what each model tier does to our
-- margin and to what the customer keeps. Rules only has the best margin for us,
-- but leaves the customer typing most plain-language orders.
SELECT tier, mode,
  round(cost, 2) AS cost,
  round(revenue, 2) AS revenue,
  round((revenue - cost) / revenue, 4) AS gross_margin,
  round(touchless_rate, 4) AS touchless_rate,
  round(wrong_rate * emails_per_month, 1) AS wrong_orders_per_month,
  round(customer_value - revenue, 2) AS customer_net_saving
FROM monthly
WHERE customer_tier = 'Growth' AND plan = 'Solution'
ORDER BY CASE tier WHEN 'rules_only' THEN 0 WHEN 'small' THEN 1 WHEN 'mid' THEN 2 ELSE 3 END, mode DESC;
