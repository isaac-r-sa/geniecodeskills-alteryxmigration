-- SQL script (Redshift), one CTE chain + window
WITH window_conv AS (
  SELECT c.campaign_id, o.customer_id, o.order_amount, DATE(o.order_ts) AS order_date
  FROM campaign_calendar c JOIN conversions_clean o
    ON DATE(o.order_ts) BETWEEN c.campaign_start AND DATEADD(day, ${attribution_window_days}, c.campaign_end)
), conv_by_cust AS (
  SELECT campaign_id, customer_id, SUM(order_amount) AS rev, 1 AS converted FROM window_conv GROUP BY 1, 2
), treated AS (
  SELECT t.campaign_id, t.customer_id, r.m_score, COALESCE(cv.converted, 0) AS converted, COALESCE(cv.rev, 0) AS rev
  FROM campaign_treated t JOIN crm_rfm r ON r.customer_id = t.customer_id AND r.country_iso IS NOT NULL
  LEFT JOIN conv_by_cust cv ON cv.campaign_id = t.campaign_id AND cv.customer_id = t.customer_id
), ctl AS (
  SELECT k.campaign_id, k.m_score, k.customer_id, COALESCE(cv.converted, 0) AS converted
  FROM campaign_control k LEFT JOIN conv_by_cust cv ON cv.campaign_id = k.campaign_id AND cv.customer_id = k.customer_id
), seg AS (
  SELECT t.campaign_id, t.m_score, COUNT(*) AS treated_n, SUM(t.converted) AS treated_conv, SUM(t.rev) AS treated_rev
  FROM treated t GROUP BY 1, 2
), cseg AS (
  SELECT campaign_id, m_score, COUNT(*) AS control_n, SUM(converted) AS control_conv FROM ctl GROUP BY 1, 2
), joined AS (
  SELECT COALESCE(s.campaign_id, c.campaign_id) AS campaign_id, COALESCE(s.m_score, c.m_score) AS segment,
         COALESCE(s.treated_n, 0) AS treated_n, COALESCE(s.treated_conv, 0) AS treated_conv,
         COALESCE(s.treated_rev, 0) AS treated_rev, COALESCE(c.control_n, 0) AS control_n,
         COALESCE(c.control_conv, 0) AS control_conv
  FROM seg s FULL OUTER JOIN cseg c ON s.campaign_id = c.campaign_id AND s.m_score = c.m_score
)
SELECT campaign_id, segment, treated_n, treated_conv,
       ROUND(100.0 * treated_conv / treated_n, 2) AS treated_rate_pct,
       control_n, control_conv, ROUND(100.0 * control_conv / control_n, 2) AS control_rate_pct,
       ROUND(100.0 * treated_conv / treated_n - 100.0 * control_conv / control_n, 2) AS uplift_pp,
       ROUND(treated_rev / treated_n, 2) AS treated_rev_per_cust
FROM joined
UNION ALL
-- ratio of sums across segments (pooled rates, NOT an average of segment rates)
SELECT campaign_id, 0, SUM(treated_n), SUM(treated_conv), ROUND(100.0 * SUM(treated_conv) / SUM(treated_n), 2),
       SUM(control_n), SUM(control_conv), ROUND(100.0 * SUM(control_conv) / SUM(control_n), 2),
       ROUND(100.0 * SUM(treated_conv) / SUM(treated_n) - 100.0 * SUM(control_conv) / SUM(control_n), 2),
       ROUND(SUM(treated_rev) / SUM(treated_n), 2)
FROM joined GROUP BY campaign_id;
