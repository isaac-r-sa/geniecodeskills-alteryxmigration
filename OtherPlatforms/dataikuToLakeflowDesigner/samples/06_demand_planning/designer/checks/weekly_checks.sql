-- Scenario step "Run checks" (metrics + checks): record count and column range on weekly_demand_features.
-- assert_true raises when the condition is false, which fails this task and gates publish.
SELECT assert_true(COUNT(*) >= 1000, 'recordCount below minValue 1000') AS record_count_ok FROM daphnedemos_catalog.mig_cx_dku_01.weekly_demand_features;
SELECT assert_true(MIN(net_amount_sum) >= 0 AND MAX(net_amount_sum) <= 5000, 'net_amount_sum outside [0, 5000]') AS range_ok FROM daphnedemos_catalog.mig_cx_dku_01.weekly_demand_features;
