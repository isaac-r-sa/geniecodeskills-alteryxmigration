# dku_02_returns_fraud: Dataiku RETURNS_FRAUD -> Lakeflow Designer test

Synthetic retailer returns / refund-fraud DSS project (35 recipes, 50 datasets, 2 scenarios, FRAUD_REPORTING stub,
fraud-score plugin source). Converted twice: baseline (skill as-is, v1 generator) and fixed (v2 generator + fixes).
Schema `daphnedemos_catalog.mig_cx_dku_02`, workspace folder `migration_skill_tests/complex_2026_12/dku_02_returns_fraud/`.

## Layout
- `source/` DSS export (RETURNS_FRAUD, FRAUD_REPORTING, _plugins/fraud-score)
- `data/` seeded synthetic CSVs (`tools/gen_data.py`); `expected/` reference outputs (`tools/expected.py`)
- `tools/` generators: `gen_source.py`, `build_fixed.py`, `v2/` (Informatica v2 generator, unmodified), `designer_gen_v1.py` (+templates)
- `baseline/` baseline spec, Designer file, `validation_baseline.txt` (run 634041395987991)
- `designer/` fixed spec + Designer file, `job.json` (orchestration), `orchestration/` (check, threshold, rebuild, publish), `validation_final.txt`

## Re-run
```bash
cd dku_02_returns_fraud
python3 tools/gen_data.py && python3 tools/expected.py && python3 tools/gen_source.py
# upload data/*.csv to /Volumes/daphnedemos_catalog/mig_cx_dku_02/raw/src/ and expected/*.csv to raw/expected/
# (use explicit file destinations, not a trailing slash) then create src_<name> tables with
#   read_files(..., header => true, inferSchema => false, escape => '"')
python3 baseline/build_baseline.py   # -> baseline/RETURNS_FRAUD.designer.ipynb (drop target tables first)
python3 tools/build_fixed.py         # -> designer/RETURNS_FRAUD.designer.ipynb
# import both to the workspace folder, run_designer.py for each; then
python3 ~/lakeflow_migration_skills_work/complex_2026_12/common/run_job.py designer/job.json
MIG_SCHEMA=daphnedemos_catalog.mig_cx_dku_02 python3 ~/lakeflow_migration_skills_work/complex_2026_12/common/validate.py <targets...>
```
