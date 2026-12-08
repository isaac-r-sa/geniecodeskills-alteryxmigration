# Scenario step "Set project variables" from a SQL query: last built week becomes a task value.
last_week = spark.sql("SELECT MAX(week) AS last_built_week FROM daphnedemos_catalog.mig_cx_dku_01.weekly_demand_features").first()[0]
dbutils.jobs.taskValues.set(key="last_built_week", value=last_week)
print("last_built_week =", last_week)
