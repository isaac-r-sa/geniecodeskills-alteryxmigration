# dku_03_marketing

Dataiku DSS → Lakeflow Designer test: two DSS projects (CRM_CORE shared, CAMPAIGN_ANALYTICS consumer with a per-country
application and a cross-project read). Synthetic grocery data, seeded. Read LEARNINGS.md first.

Layout: `source/` hand-modelled DSS export · `data/` synthetic CSVs · `expected/` independent reference outputs ·
`baseline/` skill-as-is conversion · `designer/` fixed conversion (final) · `tools/` generators, reference, validators.

Re-run (fevm-daphnedemos, schema daphnedemos_catalog.mig_cx_dku_03, volume raw/src + raw/expected):

```
cd dku_03_marketing
python3 tools/gen_data.py data && python3 tools/gen_source.py source && python3 tools/expected.py data expected
python3 tools/build_baseline.py baseline        # baseline Designer specs + notebooks
python3 tools/build_fixed.py fixed && cp fixed/designer/*.designer.ipynb designer/
# upload: databricks fs cp data/*.csv / expected/*.csv to the volume; workspace import each .designer.ipynb (--format AUTO),
# sql/*.sql with --format RAW, set_variables.py with --format SOURCE --language PYTHON
python3 tools/make_job.py fixed <ws>/designer designer/job.json
python3 ../common/run_job.py designer/job.json  # one run: CRM tasks -> CAMPAIGN tasks
MIG_SCHEMA=daphnedemos_catalog.mig_cx_dku_03 python3 tools/validate_tol.py crm_customers_dedup crm_rfm campaign_treated \
  campaign_control conversions_clean attribution_touch_de attribution_touch_at asof_last_touch_de asof_last_touch_at campaign_uplift
```

Final fixed run: 949071576549366 (SUCCESS). 10/10 targets match under the tolerance rule; the shipped validator reports
8/10 (two validator artifacts, see LEARNINGS L1/L2).

## Round 2 (coverage extension)

Files: `tools/gen_source_r2.py` (DSS recipes), `tools/expected_r2.py` (reference), `tools/build_r2.py <baseline|fixed> <dir>`,
`tools/make_job_r2.py <baseline|designer> <job.json>`. Output dirs: `round2/baseline/`, `round2/designer/`.
Fixed run: 557468670372544 (SUCCESS). 14/14 r2_ targets match under validate_tol.py and validate.py.
Baseline summary: `round2/baseline/validate_summary.txt`. New learnings: LEARNINGS.md, "Round 2" section.
Not covered: ColumnsSelector by pattern, mass rename, step groups, for_each_task, UDO, DSS seeded random.
