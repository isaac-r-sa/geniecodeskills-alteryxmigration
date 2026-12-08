-- CAMPAIGN gate (DSS checks: recordCount min, metric drift vs previous run)
USE CATALOG daphnedemos_catalog;
USE SCHEMA mig_cx_dku_03;
CREATE TABLE IF NOT EXISTS dq_metric_history (metric STRING, run_ts TIMESTAMP, value DOUBLE);
SELECT assert_true(cnt >= 500) AS rowcount_gate FROM (SELECT COUNT(*) AS cnt FROM crm_rfm);
SELECT assert_true(ABS(cur - COALESCE(prev, cur)) / cur <= 0.2) AS drift_gate
FROM (SELECT AVG(amount_sum) AS cur FROM crm_rfm) c
LEFT JOIN (SELECT value AS prev FROM dq_metric_history WHERE metric = 'crm_rfm.mean_amount_sum' ORDER BY run_ts DESC LIMIT 1) h ON 1 = 1;
INSERT INTO dq_metric_history SELECT 'crm_rfm.mean_amount_sum', current_timestamp(), AVG(amount_sum) FROM crm_rfm;
