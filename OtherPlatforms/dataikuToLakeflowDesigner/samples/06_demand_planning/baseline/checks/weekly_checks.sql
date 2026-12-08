-- Baseline: scenario "Run checks" (recordCount, columnRange, duplicate keys) as validation SQL. assert_true raises and fails the task.
SELECT assert_true(COUNT(*) >= 1000, 'recordCount below 1000') AS record_count_ok FROM daphnedemos_catalog.mig_cx_dku_01.weekly_demand_features;
SELECT assert_true(MIN(net_amount_sum) >= 0 AND MAX(net_amount_sum) <= 5000, 'net_amount_sum outside [0, 5000]') AS range_ok FROM daphnedemos_catalog.mig_cx_dku_01.weekly_demand_features;
SELECT assert_true(COUNT(*) = COUNT(DISTINCT sku_num, store_code, week_start), 'duplicate sku/store/week keys') AS key_ok FROM daphnedemos_catalog.mig_cx_dku_01.weekly_demand_features;
