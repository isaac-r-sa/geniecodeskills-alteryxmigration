# infa_03_idmc_loyalty: IDMC (CDI) customer-loyalty program, converted to Lakeflow

Synthetic IDMC (Informatica Cloud CDI) asset export for a loyalty program (7 mappings, 1 shared mapplet, 7 mapping
tasks, 2 taskflows), converted with the Informatica skill (`OtherPlatforms/informaticaToLakeflowDesigner`) into Designer
files plus one Lakeflow Job. Results and learnings: `LEARNINGS.md`.

The IDMC export is a **reconstruction** (no real CDI export was available). See LEARNINGS "Caveat on the source".

```
source/      reconstructed IDMC export (exportMetadata.v2.json, Explore/LOYALTY_PROJ/Loyalty/...)
data/        synthetic inputs (members, nested JSON events, reference tables); data/hist = pre-run staging
expected/    reference output (tools/expected.py, source semantics; reads data/ only)
baseline/    skill as written: 7 Designer files + job.json        -> 9/11 targets match
designer/    fixed pass: 7 Designer files + job.json + job_create_extras.json -> 11/11 match
tools/       generators, SQL setup/reset, build_all.sh, build_job.py, helpers/, runx.py, validate_strict.py
LEARNINGS.md results, learnings, IDMC/CDI gaps for SKILL.md
```

## Re-run

Catalog/schema/warehouse are the test workspace's (`daphnedemos_catalog.mig_cx_infa_03`, warehouse `2070ab597ea5159d`,
profile `fevm-daphnedemos`).

```bash
cd tools
python3 gen_data.py && python3 expected.py && python3 gen_source.py     # regenerate data, expected, export
# upload ../data/. -> raw/src/ and ../expected/. -> raw/expected/ (databricks fs cp -r)
python3 run_sql.py -f setup_sources.sql                                  # once: source and reference tables
./build_all.sh baseline                                                  # specs, notebooks, import, job.json
./build_all.sh fixed                                                     # (fixed -> designer/)
python3 run_sql.py -f reset_state.sql                                    # restore pre-run staging before EACH run
python3 runx.py ../baseline/job.json                                     # or ../designer/job.json
MIG_SCHEMA=daphnedemos_catalog.mig_cx_infa_03 python3 validate_strict.py lo_stg_txn_line lo_stg_redemption lo_stg_coupon \
  lo_member_masked lo_points_ledger lo_member_tier lo_tier_top_spenders lo_points_expiry lo_fraud_flag dim_member lo_member_summary
```

Notes: the staging tables are append targets, so reset before every run. The workspace folder is
`/Users/daphne.koch@databricks.com/migration_skill_tests/complex_2026_12/infa_03_idmc_loyalty/{baseline,fixed,helpers}`
(the local `designer/` is the workspace `fixed/`). The file-arrival trigger is in `designer/job_create_extras.json`
and is not applied by the test.
