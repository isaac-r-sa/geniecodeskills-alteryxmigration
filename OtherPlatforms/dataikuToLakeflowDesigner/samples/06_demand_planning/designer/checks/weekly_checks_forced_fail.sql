-- NEGATIVE TEST: forced failure to prove the check gates publish.
SELECT assert_true(COUNT(*) >= 100000000, 'forced: recordCount below 100000000') AS forced FROM daphnedemos_catalog.mig_cx_dku_01.weekly_demand_features;
