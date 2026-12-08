-- Converted from DSS SQL script recipe uplift_script (Redshift dialect -> Databricks SQL).
-- Rounding: Redshift ROUND is half away from zero on exact NUMERIC; DECIMAL is used for exactness.
USE CATALOG daphnedemos_catalog;
USE SCHEMA mig_cx_dku_03;

CREATE OR REPLACE TABLE campaign_uplift AS
WITH window_conv AS (
  SELECT c.campaign_id, o.customer_id, CAST(o.order_amount AS DECIMAL(18,2)) AS order_amount
  FROM campaign_calendar c
  JOIN conversions_clean o
    ON CAST(o.order_ts AS DATE) BETWEEN c.campaign_start AND date_add(c.campaign_end, 14)
), conv_by_cust AS (
  SELECT campaign_id, customer_id, SUM(order_amount) AS rev, 1 AS converted FROM window_conv GROUP BY campaign_id, customer_id
), treated AS (
  SELECT t.campaign_id, t.customer_id, r.m_score, COALESCE(cv.converted, 0) AS converted, COALESCE(cv.rev, 0) AS rev
  FROM campaign_treated t
  JOIN crm_rfm r ON r.customer_id = t.customer_id AND r.country_iso IS NOT NULL
  LEFT JOIN conv_by_cust cv ON cv.campaign_id = t.campaign_id AND cv.customer_id = t.customer_id
), ctl AS (
  SELECT k.campaign_id, k.m_score, k.customer_id, COALESCE(cv.converted, 0) AS converted
  FROM campaign_control k
  LEFT JOIN conv_by_cust cv ON cv.campaign_id = k.campaign_id AND cv.customer_id = k.customer_id
), seg AS (
  SELECT campaign_id, m_score, COUNT(*) AS treated_n, SUM(converted) AS treated_conv, SUM(rev) AS treated_rev
  FROM treated GROUP BY campaign_id, m_score
), cseg AS (
  SELECT campaign_id, m_score, COUNT(*) AS control_n, SUM(converted) AS control_conv FROM ctl GROUP BY campaign_id, m_score
), joined AS (
  SELECT COALESCE(s.campaign_id, c.campaign_id) AS campaign_id, COALESCE(s.m_score, c.m_score) AS segment,
         COALESCE(s.treated_n, 0) AS treated_n, COALESCE(s.treated_conv, 0) AS treated_conv,
         COALESCE(s.treated_rev, 0) AS treated_rev, COALESCE(c.control_n, 0) AS control_n,
         COALESCE(c.control_conv, 0) AS control_conv
  FROM seg s FULL OUTER JOIN cseg c ON s.campaign_id = c.campaign_id AND s.m_score = c.m_score
)
SELECT campaign_id, CAST(segment AS INT) AS segment, treated_n, treated_conv,
       ROUND(100.0 * treated_conv / treated_n, 2) AS treated_rate_pct,
       control_n, control_conv, ROUND(100.0 * control_conv / control_n, 2) AS control_rate_pct,
       ROUND(100.0 * treated_conv / treated_n - 100.0 * control_conv / control_n, 2) AS uplift_pp,
       ROUND(treated_rev / treated_n, 2) AS treated_rev_per_cust
FROM joined
UNION ALL
SELECT campaign_id, 0, SUM(treated_n), SUM(treated_conv), ROUND(100.0 * SUM(treated_conv) / SUM(treated_n), 2),
       SUM(control_n), SUM(control_conv), ROUND(100.0 * SUM(control_conv) / SUM(control_n), 2),
       ROUND(100.0 * SUM(treated_conv) / SUM(treated_n) - 100.0 * SUM(control_conv) / SUM(control_n), 2),
       ROUND(SUM(treated_rev) / SUM(treated_n), 2)
FROM joined GROUP BY campaign_id;
