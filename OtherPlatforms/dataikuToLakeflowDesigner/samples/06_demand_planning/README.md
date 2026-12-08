# dku_01_demand: DSS DEMAND_PLANNING → Lakeflow Designer

Synthetic grocery demand-forecast flow (Dataiku DSS export) converted with the Dataiku→Lakeflow Designer skill, in two passes:
`baseline/` = skill as it is today (v1 generator), `designer/` = fixed pass (Informatica v2 generator for visual operators).
Results and learnings: `LEARNINGS.md`. Schema `daphnedemos_catalog.mig_cx_dku_01`.

## Re-run
```bash
cd tools
python3 gen_data.py ../data                 # seeded CSVs (optional, already present)
python3 gen_source.py ../source             # DSS export  -> source/DEMAND_PLANNING/
python3 expected.py ../data ../expected     # independent reference -> expected/*.csv
# upload data/*.csv -> /Volumes/daphnedemos_catalog/mig_cx_dku_01/raw/src/, expected -> raw/expected/
# stage products_curated, promo_calendar, closed_store_days, channel_map as UC tables (see LEARNINGS §4)
cd ../baseline && python3 build_baseline.py  # specs + baseline/*.designer.ipynb
cd ../designer && python3 build_fixed.py     # specs + designer/*.designer.ipynb
# import both folders to /Users/daphne.koch@databricks.com/migration_skill_tests/complex_2026_12/dku_01_demand/{baseline,designer}
cd ../tools && python3 run_job.py ../designer/job.json          # fixed Lakeflow Job (checks gate publish)
MIG_SCHEMA=daphnedemos_catalog.mig_cx_dku_01 python3 validate.py sales_clean tender_pivot ...   # strict
python3 diag.py <table> <keys>               # keyed tolerant diff (0.01)
```
Drop the output tables in the schema before switching a pass that changes a column type (see LEARNINGS L13).
