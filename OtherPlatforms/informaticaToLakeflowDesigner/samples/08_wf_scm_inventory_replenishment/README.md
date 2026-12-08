# infa_02_supply_chain

Complex PowerCenter test case for `informaticaToLakeflowDesigner`: `wf_SCM_INVENTORY_REPLENISHMENT` (synthetic grocer, ASN XML, product feed, SCD2 suppliers, inventory snapshots). Six mappings, one workflow with three worklet levels, Decision, Event Raise/Wait, Command, Email, Timer and a cron schedule. Schema `daphnedemos_catalog.mig_cx_infa_02`. Findings are in `LEARNINGS.md`.

Result: baseline (skill as written) 4 of 11 targets match; fixed 11 of 11 match row-for-row, in the orchestrated Lakeflow Job (run 146897040365370).

## Layout

- `source/` PowerCenter POWERMART export and parameter file (generated)
- `data/` seeded synthetic feeds, `data/asn/*.xml` (generated)
- `expected/` reference outputs, independent of Designer (generated)
- `baseline/designer/`, `baseline/job.json`, `baseline/tools/` (the skill as written, frozen generator)
- `designer/`, `job.json` (fixed pass), `job_false_branch_variant.json`
- `tools/` generators, builders, deploy and run helpers, control notebooks in `tools/ctl/`
- `logs/` run and validation output

## Re-run

Requires the fevm profile `fevm-daphnedemos` and warehouse `2070ab597ea5159d`. Tools run with plain python3.

```bash
cd tools
python3 gen_data.py && python3 gen_source.py && python3 expected.py   # data/, source/, expected/
cd ..
CMN=~/lakeflow_migration_skills_work/complex_2026_12/common
databricks fs cp -r data dbfs:/Volumes/daphnedemos_catalog/mig_cx_infa_02/raw/src -p fevm-daphnedemos --overwrite
databricks fs cp -r expected dbfs:/Volumes/daphnedemos_catalog/mig_cx_infa_02/raw/expected -p fevm-daphnedemos --overwrite
python3 $CMN/run_sql.py -f tools/setup.sql                              # seed tables, ops tables, fn_reorder_point
python3 tools/build_fixed.py baseline/tools designer                    # fixed Designer files
python3 tools/build_job_fixed.py /Users/daphne.koch@databricks.com/migration_skill_tests/complex_2026_12/infa_02_supply_chain designer job.json
./tools/deploy.sh designer /Users/daphne.koch@databricks.com/migration_skill_tests/complex_2026_12/infa_02_supply_chain
python3 $CMN/run_job.py job.json                                        # orchestrated run
for t in stg_asn_line asn_reject dim_product dim_product_reject asn_line_enriched inv_delta_daily inv_dos_oos store_replen_kpi store_sku_rank reorder_point reorder_point_reject; do
  MIG_SCHEMA=daphnedemos_catalog.mig_cx_infa_02 python3 $CMN/validate.py $t; done
```

Baseline: `tools/build_designer.py baseline/tools baseline/designer`, deploy to `.../baseline`, `tools/build_job.py`. Reset seed tables with `setup.sql` before each run (the dimension is a merge target).

Failure-branch test: `INSERT INTO ...ops_run_flags VALUES ('force_inv_guard_fail', current_timestamp())`, run the job, then delete the flag row. Decision FALSE branch: `job_false_branch_variant.json`.
