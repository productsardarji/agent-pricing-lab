-- Agent Pricing Lab: the pricing workbench and the scorecard, as plain SQL.
--
-- The demo page (index.html, DuckDB in the browser), the scripts in pricing/
-- and the evals (DuckDB in Python) all run this same file, statement by
-- statement, so none of them can drift apart.
--
-- Input tables (loaded before this file runs):
--   runs            data/runs.csv            one row per agent run (sample x version x email x model tier x mode)
--   model_prices    data/model_prices.csv    example price per million tokens, per model tier
--   customer_tiers  data/customer_tiers.csv  Starter / Growth / Enterprise: volume, mix, fees
--   targets         data/targets.csv         the success metrics, their targets and why
--   p               data/pricing_defaults.csv (one row; the demo's controls overwrite it)
--
-- Plain words used below
--   cost to serve   what one email costs us to process, all in
--   touchless       an order entered with no person touching it
--   clean email     an order email with nothing wrong in it (golden answer: touchless_ok)
--   price floor     the lowest price that still hits the gross margin target
--   pass-through    model costs above a cap, billed to the customer at cost
--
-- Every table keeps sample (golden / volume) and agent_version (v1 / v2), so the
-- scorecard can put v1 and v2 side by side. The views a person reads filter on
-- the sample and version chosen in p.

-- name: run_costs
-- What each run cost us, as a sum of its parts, and what it saved the customer.
-- A run is not one model call: it is model calls (retries included) + tool lookups
-- + compute + the credit we owe when an order goes in wrong.
-- Minutes: a person types an order by hand in manual_minutes. With the agent they
-- spend 0 (entered right), draft_minutes (checking a draft), manual_minutes (no
-- draft), or fix_minutes (an order that went in wrong). An email that isn't an
-- order gets read by a person either way, so it saves nothing.
CREATE OR REPLACE TABLE run_costs AS
WITH r AS (
  SELECT runs.*,
    CASE runs.review_kind WHEN 'none' THEN 0 WHEN 'check_draft' THEN p.draft_minutes
         WHEN 'type_from_scratch' THEN p.manual_minutes WHEN 'fix_wrong_order' THEN p.fix_minutes
         ELSE p.triage_minutes END AS review_minutes
  FROM runs CROSS JOIN p
)
SELECT
  r.*,
  CASE WHEN r.email_class = 'not_an_order' THEN 0 ELSE p.manual_minutes - r.review_minutes END AS minutes_saved,
  r.model_calls * p.context_tokens_per_call                                   AS context_tokens,
  ( (r.input_tokens - r.cached_input_tokens * p.use_cache + r.model_calls * p.context_tokens_per_call)
      * mp.usd_per_m_input
    + r.cached_input_tokens * p.use_cache * mp.usd_per_m_input * (1 - mp.cached_input_discount)
    + r.output_tokens * mp.usd_per_m_output
  ) / 1e6 * p.model_price_mult                                                 AS model_cost,
  r.tool_calls * p.tool_cost_per_call                                          AS tool_cost,
  p.infra_per_run                                                              AS infra_cost,
  CASE WHEN r.outcome = 'touchless_wrong' THEN p.error_credit ELSE 0 END       AS error_cost
FROM r
JOIN model_prices mp ON mp.tier = r.tier
CROSS JOIN p;

-- name: class_avgs
-- Averages per kind of email, so a customer's own mix can be applied later.
CREATE OR REPLACE TABLE class_avgs AS
SELECT sample, agent_version, tier, mode, email_class,
  count(*)                                              AS n,
  avg(model_cost)                                       AS model_cost,
  avg(tool_cost + infra_cost)                           AS run_cost,
  avg(error_cost)                                       AS error_cost,
  avg((outcome = 'touchless_correct')::INT)             AS touchless_rate,
  avg((outcome = 'touchless_wrong')::INT)               AS wrong_rate,
  avg((outcome = 'review')::INT)                        AS review_rate,
  avg(review_minutes)                                   AS review_minutes,
  avg(minutes_saved)                                    AS minutes_saved,
  avg(model_calls)                                      AS model_calls,
  avg(input_tokens + context_tokens + output_tokens)    AS tokens,
  avg((path = 'rules')::INT)                            AS rules_rate,
  avg((review_kind = 'check_draft')::INT)               AS draft_rate,
  avg((review_kind IN ('check_draft', 'type_from_scratch'))::INT) AS held_rate,
  count(*) FILTER (WHERE expected = 'touchless_ok')     AS n_clean,
  avg((outcome = 'touchless_correct')::INT) FILTER (WHERE expected = 'touchless_ok') AS clean_touchless_rate
FROM run_costs
GROUP BY ALL;

-- name: per_email
-- Expected numbers for one email from each customer tier, for every sample,
-- version, model tier and mode: the customer's mix of email kinds applied to the
-- class averages.
CREATE OR REPLACE TABLE per_email AS
WITH w AS (
  SELECT ct.customer_tier, ct.emails_per_month,
         p.not_order_share                                                       AS w_not_order,
         (1 - p.not_order_share) * least(greatest(ct.plain_language_share + p.plain_shift, 0), 1) AS w_unstructured,
         (1 - p.not_order_share) * (1 - least(greatest(ct.plain_language_share + p.plain_shift, 0), 1)) AS w_structured
  FROM customer_tiers ct CROSS JOIN p
), x AS (
  SELECT w.customer_tier, w.emails_per_month, a.*,
    CASE a.email_class WHEN 'structured' THEN w_structured WHEN 'unstructured' THEN w_unstructured ELSE w_not_order END AS wt
  FROM class_avgs a CROSS JOIN w
)
SELECT customer_tier, emails_per_month, sample, agent_version, tier, mode,
  sum(model_cost * wt)       AS model_cost,
  sum(run_cost * wt)         AS run_cost,
  sum(error_cost * wt)       AS error_cost,
  sum(touchless_rate * wt)   AS touchless_rate,
  sum(wrong_rate * wt)       AS wrong_rate,
  sum(review_minutes * wt)   AS review_minutes,
  sum(minutes_saved * wt)    AS minutes_saved,
  sum(minutes_saved * wt) / sum(wt) FILTER (WHERE email_class <> 'not_an_order')     AS minutes_saved_per_order,
  sum(rules_rate * wt) FILTER (WHERE email_class <> 'not_an_order')
    / sum(wt) FILTER (WHERE email_class <> 'not_an_order')                         AS rules_share,
  sum(draft_rate * wt) FILTER (WHERE email_class <> 'not_an_order')
    / nullif(sum(held_rate * wt) FILTER (WHERE email_class <> 'not_an_order'), 0)  AS draft_ready_rate
FROM x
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
    pe.emails_per_month * pe.minutes_saved / 60 * p.customer_hourly              AS customer_value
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

-- name: metrics
-- The success metrics for every sample, version, model tier and mode, for a
-- Growth customer. Definitions and targets: METRICS.md and data/targets.csv.
--   M1  order-desk minutes saved per order email (Growth mix)
--   D1  clean neat emails entered right with no person
--   D2  clean plain-language emails entered right with no person
--   D3  emails sent to a person that arrive with a draft (Growth mix)
--   G1  wrong orders per order entered, 95% upper bound (raw count from the sample)
--   G2  lowest gross margin on the Solution plan across customer tiers
--   G3  model and compute cost per email (Growth mix)
--   G4  emails that must be checked that reach a person (raw count)
--   C1  correct plain-language orders held anyway (raw count)
-- G1, G4 and C1 use raw counts rather than the Growth mix, so the number of
-- orders behind each one is visible and the confidence bound is honest.
CREATE OR REPLACE TABLE metrics AS
WITH counts AS (
  SELECT sample, agent_version, tier, mode,
    count(*) FILTER (WHERE outcome = 'touchless_wrong')                       AS wrong_n,
    count(*) FILTER (WHERE decision = 'touchless')                            AS entered_n,
    count(*) FILTER (WHERE expected = 'must_review')                          AS must_n,
    count(*) FILTER (WHERE expected = 'must_review' AND decision = 'review')  AS must_held_n,
    count(*) FILTER (WHERE expected = 'touchless_ok' AND email_class = 'unstructured') AS plain_clean_n,
    count(*) FILTER (WHERE expected = 'touchless_ok' AND email_class = 'unstructured'
                       AND decision = 'review' AND lines_correct = 1)          AS false_hold_n
  FROM runs GROUP BY ALL
), cls AS (
  SELECT sample, agent_version, tier, mode,
    max(clean_touchless_rate) FILTER (WHERE email_class = 'structured')   AS d1,
    max(clean_touchless_rate) FILTER (WHERE email_class = 'unstructured') AS d2
  FROM class_avgs GROUP BY ALL
), gm AS (
  SELECT sample, agent_version, tier, mode,
    min((revenue - cost) / revenue) FILTER (WHERE plan = 'Solution')      AS g2
  FROM monthly GROUP BY ALL
), wilson AS (
  -- 95% Wilson score interval, upper end: the highest the true rate is likely to be
  SELECT *, wrong_n::DOUBLE / greatest(entered_n, 1) AS ph, greatest(entered_n, 1)::DOUBLE AS nn, 1.96 AS z
  FROM counts
)
SELECT pe.sample, pe.agent_version, pe.tier, pe.mode,
  pe.minutes_saved_per_order                                               AS m1,
  cls.d1, cls.d2,
  pe.draft_ready_rate                                                      AS d3,
  (ph + z*z/(2*nn) + z*sqrt(ph*(1-ph)/nn + z*z/(4*nn*nn))) / (1 + z*z/nn)  AS g1,
  ph                                                                       AS g1_point,
  wrong_n, entered_n,
  gm.g2,
  pe.model_cost + pe.run_cost                                              AS g3,
  must_held_n::DOUBLE / greatest(must_n, 1)                                AS g4,
  must_held_n, must_n,
  false_hold_n::DOUBLE / greatest(plain_clean_n, 1)                        AS c1,
  false_hold_n, plain_clean_n,
  pe.rules_share,
  pe.emails_per_month * (1 - p.not_order_share) * pe.minutes_saved_per_order / 60 AS hours_saved_month
FROM per_email pe
JOIN cls USING (sample, agent_version, tier, mode)
JOIN gm USING (sample, agent_version, tier, mode)
JOIN wilson USING (sample, agent_version, tier, mode)
CROSS JOIN p
WHERE pe.customer_tier = 'Growth';

-- name: scorecard
-- The scorecard a person reads: every metric for the chosen sample, model tier
-- and mode, for v0 (rules only, no model), v1 and v2, against its target.
-- "By hand" is the starting point with no agent at all.
WITH m AS (
  SELECT metrics.*, p.model_tier AS pick_tier, p.mode AS pick_mode
  FROM metrics, p WHERE metrics.sample = p.sample
), v AS (
  SELECT 'v0' AS ver, * FROM m WHERE tier = 'rules_only' AND agent_version = 'v1'
  UNION ALL SELECT 'v1', * FROM m WHERE tier = pick_tier AND mode = pick_mode AND agent_version = 'v1'
  UNION ALL SELECT 'v2', * FROM m WHERE tier = pick_tier AND mode = pick_mode AND agent_version = 'v2'
), long AS (
  SELECT ver, 'M1' AS metric_id, m1 AS value, NULL AS detail FROM v UNION ALL
  SELECT ver, 'D1', d1, NULL FROM v UNION ALL
  SELECT ver, 'D2', d2, NULL FROM v UNION ALL
  SELECT ver, 'D3', d3, NULL FROM v UNION ALL
  SELECT ver, 'G1', g1, wrong_n::VARCHAR || ' wrong of ' || entered_n::VARCHAR || ' entered' FROM v UNION ALL
  SELECT ver, 'G2', g2, NULL FROM v UNION ALL
  SELECT ver, 'G3', g3, NULL FROM v UNION ALL
  SELECT ver, 'G4', g4, must_held_n::VARCHAR || ' of ' || must_n::VARCHAR || ' held' FROM v UNION ALL
  SELECT ver, 'C1', c1, false_hold_n::VARCHAR || ' of ' || plain_clean_n::VARCHAR FROM v
), wide AS (
  SELECT metric_id,
    max(value) FILTER (WHERE ver = 'v0') AS v0,
    max(value) FILTER (WHERE ver = 'v1') AS v1,
    max(value) FILTER (WHERE ver = 'v2') AS v2,
    max(detail) FILTER (WHERE ver = 'v1') AS v1_detail,
    max(detail) FILTER (WHERE ver = 'v2') AS v2_detail
  FROM long GROUP BY metric_id
)
SELECT t.metric_id, t.metric, t.role, t.signal, t.direction, t.target, t.unit, t.timeframe,
  CASE WHEN t.metric_id IN ('M1', 'D1', 'D2', 'D3', 'C1') THEN 0::DOUBLE
       WHEN t.metric_id = 'G4' THEN 1::DOUBLE END                         AS by_hand,
  w.v0, w.v1, w.v2, w.v1_detail, w.v2_detail,
  CASE WHEN t.direction = '>=' THEN w.v1 >= t.target - 1e-9 ELSE w.v1 <= t.target + 1e-9 END AS v1_met,
  CASE WHEN t.direction = '>=' THEN w.v2 >= t.target - 1e-9 ELSE w.v2 <= t.target + 1e-9 END AS v2_met
FROM targets t JOIN wide w USING (metric_id)
ORDER BY CASE t.role WHEN 'main' THEN 0 WHEN 'driver' THEN 1 WHEN 'guardrail' THEN 2 ELSE 3 END, t.metric_id;

-- name: decision
-- The decision rules, applied to v1 and v2 for the chosen setup:
--   stop     an email that must be checked went in on its own, or more than 2%
--            of the orders entered are wrong (point estimate). Back to drafts only.
--   ship     every target met, the wrong-order upper bound included. Turn on
--            hands-off for plain-language orders for pilot customers.
--   iterate  anything else: keep hands-off for neat emails only, fix what missed.
WITH m AS (
  SELECT metrics.* FROM metrics, p
  WHERE metrics.sample = p.sample AND metrics.tier = p.model_tier AND metrics.mode = p.mode
), t AS (
  SELECT metric_id, direction, target FROM targets
), chk AS (
  SELECT m.agent_version, m.g1_point, m.g4, t.metric_id,
    CASE t.metric_id WHEN 'M1' THEN m1 WHEN 'D1' THEN d1 WHEN 'D2' THEN d2 WHEN 'D3' THEN d3 WHEN 'G1' THEN g1
                     WHEN 'G2' THEN g2 WHEN 'G3' THEN g3 WHEN 'G4' THEN g4 WHEN 'C1' THEN c1 END AS value,
    t.direction, t.target
  FROM m CROSS JOIN t
), judged AS (
  SELECT *, CASE WHEN direction = '>=' THEN value >= target - 1e-9 ELSE value <= target + 1e-9 END AS met FROM chk
)
SELECT agent_version,
  CASE WHEN max(g4) < 1 OR max(g1_point) > 0.02 THEN 'stop'
       WHEN bool_and(met) THEN 'ship'
       ELSE 'iterate' END                                                   AS decision,
  coalesce(string_agg(metric_id, ', ' ORDER BY metric_id) FILTER (WHERE NOT met), '') AS missed
FROM judged
GROUP BY agent_version
ORDER BY agent_version;

-- name: margin_by_tier
-- The table a CFO reads: for the chosen sample, version, model tier and mode,
-- every customer tier x plan.
SELECT customer_tier, plan,
  round(revenue, 2)                                         AS revenue,
  round(cost, 2)                                            AS cost,
  round(revenue - cost, 2)                                  AS gross_profit,
  round(CASE WHEN revenue > 0 THEN (revenue - cost) / revenue END, 4) AS gross_margin,
  round(customer_value - revenue, 2)                        AS customer_net_saving,
  round(touchless_rate, 4)                                  AS touchless_rate
FROM monthly, p
WHERE monthly.tier = p.model_tier AND monthly.mode = p.mode
  AND monthly.sample = p.sample AND monthly.agent_version = p.agent_version
ORDER BY CASE customer_tier WHEN 'Starter' THEN 1 WHEN 'Growth' THEN 2 ELSE 3 END,
         CASE plan WHEN 'Usage' THEN 1 WHEN 'Outcome' THEN 2 ELSE 3 END;

-- name: cost_per_email
-- Cost to serve one email, part by part, for every model tier and mode
-- (Growth customer mix). Shows where the money goes.
SELECT tier, per_email.mode,
  round(model_cost, 5) AS model_cost,
  round(run_cost, 5)   AS run_cost,
  round(error_cost, 5) AS error_cost,
  round(model_cost + run_cost + error_cost, 5) AS cost_per_email,
  round(touchless_rate, 4) AS touchless_rate,
  round(wrong_rate, 4) AS wrong_rate
FROM per_email, p
WHERE customer_tier = 'Growth' AND per_email.sample = p.sample AND per_email.agent_version = p.agent_version
ORDER BY CASE tier WHEN 'rules_only' THEN 0 WHEN 'small' THEN 1 WHEN 'mid' THEN 2 ELSE 3 END, per_email.mode DESC;

-- name: price_window
-- The price floor (cost plus margin target) and the value ceiling (what the
-- customer saves), for each customer tier, for the chosen setup.
SELECT m.customer_tier,
  round(m.cost / m.emails_per_month, 4)                                         AS all_in_cost_per_email,
  round(m.cost / m.emails_per_month / (1 - p.gm_target), 4)                      AS usage_floor,
  round(m.cost / (m.emails_per_month * m.touchless_rate) / (1 - p.gm_target), 4) AS outcome_floor,
  round(m.customer_value / m.emails_per_month, 4)                               AS value_per_email,
  round(m.customer_value / (m.emails_per_month * m.touchless_rate), 4)          AS value_per_touchless,
  p.price_per_email, p.price_per_touchless
FROM monthly m, p
WHERE m.tier = p.model_tier AND m.mode = p.mode AND m.plan = 'Usage'
  AND m.sample = p.sample AND m.agent_version = p.agent_version
ORDER BY m.emails_per_month;

-- name: tier_compare
-- Same customer (Growth), same Solution plan: what each model tier does to our
-- margin and to what the customer keeps.
SELECT tier, monthly.mode,
  round(cost, 2) AS cost,
  round(revenue, 2) AS revenue,
  round((revenue - cost) / revenue, 4) AS gross_margin,
  round(touchless_rate, 4) AS touchless_rate,
  round(wrong_rate * emails_per_month, 1) AS wrong_orders_per_month,
  round(customer_value - revenue, 2) AS customer_net_saving
FROM monthly, p
WHERE customer_tier = 'Growth' AND plan = 'Solution'
  AND monthly.sample = p.sample AND monthly.agent_version = p.agent_version
ORDER BY CASE tier WHEN 'rules_only' THEN 0 WHEN 'small' THEN 1 WHEN 'mid' THEN 2 ELSE 3 END, monthly.mode DESC;
