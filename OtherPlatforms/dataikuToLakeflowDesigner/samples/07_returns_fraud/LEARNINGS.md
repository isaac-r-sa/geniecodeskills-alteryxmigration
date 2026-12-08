# dku_02_returns_fraud: LEARNINGS (transcribed by the coordinator from the agent's final report, 2026-12-08)

Project RETURNS_FRAUD (35 recipes, 50 datasets, 2 scenarios) + FRAUD_REPORTING stub + plugin fraud-score. Schema daphnedemos_catalog.mig_cx_dku_02.

## Results (11 targets, reference = tools/expected.py, plain-Python DSS semantics)
| target | baseline (skill as-is) | fixed | baseline root cause |
|---|---|---|---|
| returns_scored (2981) | PASS | PASS | |
| returns_quarantine (272) | PASS | PASS | |
| customer_return_profile (790) | FAIL 3 rows | PASS | DOUBLE AVG on distance at .xx5 |
| customer_scored | NOT BUILT | PASS | plugin recipe: no path in skill |
| fraud_cases | NOT BUILT | PASS | plugin + CENTILE split |
| fraud_low_risk_sample | NOT BUILT | PASS | plugin (lastRows) |
| fraud_alerts (124) | PASS | PASS | |
| store_risk_summary (37) | PASS | PASS | |
| store_return_kpis (37) | PASS | PASS | |
| weekly_return_rate | NOT BUILT | PASS | R recipe MANUAL in skill |
| fraud_daily_panel (9800) | PASS | PASS | |
Baseline 6/7 built pass, 4 not built. Fixed 11/11. Baseline run 634041395987991; final orchestration 672716093292646 (flow_main, check_fraud_cases WARNING/ERROR, compute_alert_threshold taskValue, warning_gate condition, rebuild_alerts gated on outcome true, publish_reporting run_job_task → job 850544153944550).

Operators: baseline 65 (sql 11, python 2, v1 operators); fixed 74 (sql 11, python 2, inline_udo 1; aggregate 2.0.0 ×5, filter 3 ×9, join 4 ×5, combine 2 ×2, output 4 ×11). Fuzzy, geo, windows, Top N, SQL-script panel, ArrayFolder remain sql; Group, Distinct, Stack and the R recipe moved to visual.

## Learnings
1. Group/Window SUM/AVG on DOUBLE money/distance flips 2-dp at .xx5 → CAST to DECIMAL before aggregating. [Step 5 rule 7: extend to Group and Window]
2. union_by_name widens DECIMAL+DOUBLE to DOUBLE (14 rows off) → cast money to DECIMAL in every Stack branch. [Step 2 Stack + Step 5 rule 4]
3. Stack of 4 inputs = ONE combine 2.0.0 (variadic, union_by_name, missing columns allowed) + a literal-origin Transform per input; replaces 4 align transforms + 3 chained combines (2981 rows validated). v1 combine defaults to DISTINCT → set quantifier ALL. [Step 2 Stack]
4. Group first/last (ordered), concat distinct sorted, countDistinct, custom SQL aggregation all run as aggregate 2.0.0 expression args (MIN_BY, MAX_BY, ARRAY_JOIN(SORT_ARRAY(COLLECT_SET(x)), sep)). Distinct = aggregate group-by-all with no aggregations. The skill's "Group first/last/concat → sql" is outdated. [Step 2 Group, Distinct]
5. first/last/lag ordering must be unique: ArrayFolder fan-out left 397 ambiguous (customer, return_ts) groups → event_seq = unix_ts*100 + reason_item. [Step 5 new rule]
6. v2 generator downgrades filter to 1.0.0 when condition_model is absent → consumers of excluded_data fail with KeyError 'split_store.excluded_data'. Pin version 3.0.0 (generator patch: keep 3.0.0 when a consumer uses excluded_data). [Step 2 Split]
7. Plugin recipe → inline_udo (python-run-function) with the plugin logic, recipe params as config. [Step 2 plugin row]
8. Simple R recipe (week truncate + distinct count) → Transform DATE_TRUNC + aggregate COUNT_DISTINCT. [Step 2 R row]
9. CENTILE split: sql nearest-rank threshold + filter 3.0.0 excluded_data (DSS CENTILE semantics unverified). [Step 2 Split]
10. Top N firstRows/lastRows: sql ROW_NUMBER; lastRows row numbers are relative to the returned rows. [Step 2 Top N]
11. v1 output (no overwriteSchema) failed on a table previously written by v4 (DELTA_FAILED_TO_MERGE_FIELDS); v4 overwrote v1 tables fine → use output 4.0.0. [Step 9]
12. read_files default escape is backslash: RFC-4180 JSON-in-CSV gave NULL from_json, online branch silently empty (900 rows) → escape => '"'. [Step 7/10]
13. Window by value range works natively: RANGE BETWEEN INTERVAL 30 DAYS PRECEDING AND CURRENT ROW on a DATE order. [Step 2 Window]
14. Fuzzy join sql: normalized Levenshtein with 1:1 accent TRANSLATE, ROW_NUMBER best match, tie on id (151 hits validated); normalization must mirror DSS. [Step 2 Fuzzy]
15. Geo join sql: LEFT on purchase key, haversine, radius flag from the pre-rounding distance. [Step 2 Geo]
16. Join CONTAINS → INSTR(LOWER(a), LOWER(b)) > 0; WITHIN_RANGE → BETWEEN with CAST; v4 join_conditions reference t0/t1. [Step 2 Join]
17. No template: UserAgentParser / GeoIP (emulated with CASE, MANUAL), ArrayFolder (POSEXPLODE), Unfold & CustomPython (CASE), JSONFlattener (from_json struct). [Step 3]
18. Python 2-output recipe → visual (filter + sql); PySpark → python validated; PostgreSQL script: generate_series → sequence+explode, DISTINCT ON → ROW_NUMBER, FILTER → COUNT(DISTINCT CASE …), ILIKE kept. [Step 2]
19. Scenarios: verified taskValue from a notebook, condition_task outcome 'true' gating, run_if NONE_FAILED for publish, run_job_task to a persisted job for the cross-project scenario chain. [Step 8]
20. Not verified: SQL trigger, dataset-change trigger, DSS NTILE (omitted), Sort (dropped).
21. Harness: validate.py rounds doubles to 2 dp → false boundary diffs; propose exact/abs-tolerance compare.
