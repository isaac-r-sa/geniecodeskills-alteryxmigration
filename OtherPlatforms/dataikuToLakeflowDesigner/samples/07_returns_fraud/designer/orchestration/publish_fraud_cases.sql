-- FRAUD_REPORTING / WEEKLY_PUBLISH stand-in (DSS: INSERT INTO reporting.fraud_cases_published SELECT ... FROM fraud.fraud_cases)
CREATE OR REPLACE TABLE daphnedemos_catalog.mig_cx_dku_02.fraud_cases_published AS
SELECT customer_id, fraud_score, risk_band, current_date() AS published_on
FROM daphnedemos_catalog.mig_cx_dku_02.fraud_cases;
