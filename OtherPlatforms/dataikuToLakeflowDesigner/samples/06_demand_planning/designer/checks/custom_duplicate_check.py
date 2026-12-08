# Scenario step "Run checks": custom Python check (no_duplicate_sku_store_week). Raises on failure.
df = spark.table("daphnedemos_catalog.mig_cx_dku_01.weekly_demand_features")
dups = df.groupBy("sku_num", "store_code", "week_start").count().filter("count > 1").count()
assert dups == 0, f"{dups} duplicate sku/store/week keys"
print("no_duplicate_sku_store_week: OK")
