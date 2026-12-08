# infa_01_gl_close: wf_FIN_GL_MONTH_CLOSE (PowerCenter to Lakeflow Designer + Job)

Synthetic retail finance month-close: 2 folders, shared mapplet with a nested mapplet, 5 interdependent mappings
(fixed-width + indirect list, Normalizer, SCD2 with DD_DELETE, overlapping Router, self-joins, Rank, Java, SQL),
2 workflows with worklets (one nested), Decision, Assignment, Timer, Email, Command, Event Wait, a reusable session
used in both workflows, and a cross-workflow indicator dependency. See `LEARNINGS.md` for results and learnings.

Layout: `source/` PowerCenter export + parameter file · `data/` synthetic inputs · `expected/` independent reference ·
`tools/` generators and harness · `baseline/` skill-as-written conversion (12/13) · `designer/` fixed conversion (13/13)
· `helpers/` notebooks for Event Wait, Assignment/gate, Command/Email.

## Re-run
```bash
cd tools
python3 gen_data.py && python3 gen_xml.py && python3 expected.py && python3 export_seed.py
python3 load_sources.py                      # uploads data + expected, rebuilds src_* and dim_account from the seed
python3 build_designer.py ../designer        # fixed pass (uses the skill's designer_gen.py read-only)
python3 build_designer_baseline.py ../baseline/designer   # baseline pass
# import designer/*.designer.ipynb (--format AUTO) and helpers/*.py (--format SOURCE --language PYTHON) to the workspace folder
python3 build_job.py <ws folder> /tmp/jobs <last_extract_date>   # job_close.json, job_reopen.json
python3 ~/lakeflow_migration_skills_work/complex_2026_12/common/run_job.py /tmp/jobs/job_close.json
python3 ~/lakeflow_migration_skills_work/complex_2026_12/common/run_job.py /tmp/jobs/job_reopen.json
MIG_SCHEMA=daphnedemos_catalog.mig_cx_infa_01 python3 ~/lakeflow_migration_skills_work/complex_2026_12/common/validate.py <13 targets>
python3 checks.py
```
Before each run: `load_sources.py` (resets the SCD2 state) and remove stale indicator files under
`raw/indicators/` (close_hold.flag, fin_month_close.done, fin_reopen.done). Run order used: run B (watermark 2026-11-10,
FALSE branch), then run A (2026-10-31, TRUE branch), then reopen. Final tables are run A's.
