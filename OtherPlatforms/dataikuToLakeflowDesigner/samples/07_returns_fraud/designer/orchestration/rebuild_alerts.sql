-- DSS step "rebuild_alerts_after_warning" (runs only after WARNING) + audit of the scenario variable
CREATE OR REPLACE TABLE daphnedemos_catalog.mig_cx_dku_02.fraud_alerts AS
SELECT return_id, reason_item, purchase_id, customer_id, refund_amount, watch_id, store_distance_km, within_5km, fuzzy_hit
FROM daphnedemos_catalog.mig_cx_dku_02.returns_scored
WHERE refund_amount >= 300 AND (fuzzy_hit = 'Y' OR within_5km = 'N');

CREATE TABLE IF NOT EXISTS daphnedemos_catalog.mig_cx_dku_02.fraud_scenario_audit (run_ts TIMESTAMP, alert_threshold STRING, alerts_rows BIGINT);

INSERT INTO daphnedemos_catalog.mig_cx_dku_02.fraud_scenario_audit
SELECT current_timestamp(), :alert_threshold, (SELECT COUNT(*) FROM daphnedemos_catalog.mig_cx_dku_02.fraud_alerts);
