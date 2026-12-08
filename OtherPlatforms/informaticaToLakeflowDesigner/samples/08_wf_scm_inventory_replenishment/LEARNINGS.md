# infa_02_supply_chain: wf_SCM_INVENTORY_REPLENISHMENT (PowerCenter to Lakeflow Designer)

Skill under test: `OtherPlatforms/informaticaToLakeflowDesigner` (SKILL.md as of 2026-11-21, designer_gen.py v2, unchanged).
Schema: `daphnedemos_catalog.mig_cx_infa_02`. Workspace folder: `/Users/daphne.koch@databricks.com/migration_skill_tests/complex_2026_12/infa_02_supply_chain/` (`baseline/` and root).

## 1. Test case summary

### Source (`source/wf_SCM_INVENTORY_REPLENISHMENT.xml`, POWERMART, repo REP_SCM_PRD, 93 KB)

Folders: `SCM_SHARED` (shared: source `DIM_SUPPLIER`, reusable Expression `EXP_R_TRIM_UPPER`), `SCM_REPLEN` (shortcuts to both, 6 mappings, 6 sessions, 6 worklets, 1 workflow). Cosmetic: the `EXP_R_TRIM_UPPER` instance in m_ASN_ENRICH is declared but not wired (orphan instance in the XML); it does not affect the conversion. Parameter file `source/wf_SCM_INVENTORY_REPLENISHMENT.par` (`$$LOAD_DATE`, `$$WF_MIN_ASN_ROWS`).

```
wf_SCM_INVENTORY_REPLENISHMENT   scheduler SCHED_NIGHTLY_0430 (cron 0 30 4 * * ?, America/Chicago), concurrent run NO
  Start
  tmr_SETTLE_WAIT                 Timer (relative 00:30:00)
  cmd_LANDING_CHECK               Command (landing_check.sh)
  s_m_PRODUCT_DYN_CACHE           -> m_PRODUCT_DYN_CACHE   (dynamic lookup cache + Router)
  wklt_ASN_INGEST       [L1]      s_m_ASN_XML_LOAD -> m_ASN_XML_LOAD (XML Parser, DD_REJECT forward)
                                  evt_RAISE_ASN_READY (Event Raise)
  dec_ASN_VOLUME                  Decision: $s_m_ASN_XML_LOAD.Status = SUCCEEDED AND TgtSuccessRows >= $$WF_MIN_ASN_ROWS
     TRUE  -> evt_WAIT_ASN_READY (Event Wait, same workflow)
              wklt_ASN_ENRICH    [L1]  wklt_SUPPLIER_LOOKUP [L2]  s_m_ASN_ENRICH -> m_ASN_ENRICH (range lookup, SQL override)
     FALSE -> eml_LOW_ASN_VOLUME      Email
  wklt_INV_REPLEN       [L1]      cmd_INV_SNAPSHOT_GUARD (Command)
                                  s_m_INV_SNAPSHOT_DELTA_DOS -> m_INV_SNAPSHOT_DELTA_DOS (Fail parent if this task fails)
                                  eml_ALERT_INV_FAILED  ($cmd.PrevTaskStatus = FAILED, $s.PrevTaskStatus = FAILED)
                                  wklt_REPLEN_CALC [L2]
                                     wklt_KPI_RANK [L3]  (worklet variable $$WKLT_STORE_SCOPE)
                                        s_m_STORE_REPLEN_KPI -> m_STORE_REPLEN_KPI
                                     s_m_REORDER_POINT_SP  (REUSABLE session) -> m_REORDER_POINT_SP
  cmd_WRITE_DONE                  Command (touch done flag)
```

Mappings (one Designer file each):

| Mapping | Source(s) | Targets | Features exercised |
|---|---|---|---|
| m_ASN_XML_LOAD | ASN XML files (260 docs) | stg_asn_line, asn_reject | XML source + XML Parser (from_xml, Lines array), row-order variable port (line number), REPLACECHR, REG_MATCH, IS_NUMBER, LPAD, three TO_DATE formats, TO_DATE timestamps, Update Strategy DD_REJECT with forwarded rejects |
| m_PRODUCT_DYN_CACHE | product_feed.csv (3,000 rows, keys repeated in one file) | dim_product, dim_product_reject | Dynamic lookup cache, NewLookupRow, Router (INSERT / UPDATE / DEFAULT), insert-within-the-same-load dedupe, DECODE, ROUND on cost, reject filter |
| m_ASN_ENRICH | stg_asn_line, dim_supplier (SCD2), loc_master | asn_line_enriched | Range lookup (valid_from / valid_to) with Use First Value, Lookup SQL override (WHERE + ORDER BY), DATE_DIFF hours, ADD_TO_DATE 'MM', REG_EXTRACT |
| m_INV_SNAPSHOT_DELTA_DOS | inv_snapshot_stage (one source, 3 pipelines) | inv_delta_daily, inv_dos_oos | Sorter Distinct, self-join today vs yesterday (Joiner Sorted Input, Detail Outer), Joiner Master Outer against DIM_PRODUCT, variable ports (previous snapshot per SKU+location, OOS streak reset when stock > 0), session SQL override |
| m_STORE_REPLEN_KPI | inv_dos_oos | store_replen_kpi, store_sku_rank | Sorted Aggregator: SUM(IIF), COUNT(x, cond), MEDIAN, PERCENTILE, FIRST / LAST, MAX; Rank top 3 by OOS streak and bottom 2 by days of supply (ties); Union |
| m_REORDER_POINT_SP | inv_dos_oos, lead_time_master | reorder_point, reorder_point_reject | Connected lookup, Stored Procedure transformation (converted to a UC SQL function), TRUNC on numbers and dates, ADD_TO_DATE 'MM', Update Strategy DD_REJECT with forwarded rejects |

### Data (`data/`, seed 20261207, `tools/gen_data.py`)

| Table | Rows | Dirty data on purpose |
|---|---|---|
| dim_product_seed (target preload) | 800 | none (clean target) |
| product_feed.csv | 3,000 | 1,000 keys, about 3 rows per key in one file, mixed case / padded keys, invalid SKU / UPC / cost, ACTIVE / active / ON HOLD statuses, 3-decimal costs (rounding boundary) |
| asn_xml (260 files, 809 lines) | 809 lines, 668 valid, 141 rejected | padded and lower-case SupplierCode and LocCode, three ShipDate formats, invalid date, `<Lines/>` empty docs, SKU with underscore / space / letter O, qty 0 / -4 / X12 |
| dim_supplier (SCD2) | 60 | 10 suppliers with overlapping versions (2026-11-15 to 2026-11-30) |
| loc_master | 24 | newer inactive row per location (must be ignored by the SQL override), two active versions for 8 stores |
| lead_time_master | 56 | 4 SKUs missing (reject path) |
| inv_snapshot_stage | 6,667 (6,526 after distinct) | 2% exact duplicate extract rows, 3% missing snapshot days, shuffled order |

### Expected output (`expected/`, `tools/expected.py`)

Independent plain-Python reference with PowerCenter semantics (it does not read any Designer output). Targets and row counts: stg_asn_line 668, asn_reject 141, dim_product 986, dim_product_reject 474, asn_line_enriched 668, inv_delta_daily 465, inv_dos_oos 6,526, store_replen_kpi 8, store_sku_rank 68, reorder_point 438, reorder_point_reject 32.

## 2. Results

Baseline = the skill as written (SKILL.md + designer_gen.py v2, literal reading, `baseline/designer/`). Fixed = `designer/`, after the four fixes in section 3.

| Target | Baseline (standalone run) | Fixed (standalone and final job) | Root cause (baseline) |
|---|---|---|---|
| stg_asn_line | PASS (668) | PASS (668) | none |
| asn_reject | FAIL (9 rows differ) | PASS (141) | from_xml trims leading spaces of raw SKU text (L3) |
| dim_product | FAIL (table not updated; 800 vs 986) | PASS (986) | Output merge on duplicate keys: DELTA_MULTIPLE_SOURCE_ROW_MATCHING_TARGET_ROW_IN_MERGE (L1) |
| dim_product_reject | FAIL (table not created) | PASS (474) | same Designer file failed before the reject output was written |
| asn_line_enriched | PASS (668) | PASS (668) | none (range lookup + Use First Value + SQL override matched) |
| inv_delta_daily | FAIL (72 rows differ) | PASS (465) | Cascade: product names came from the unchanged seed because M2 failed. The M4 spec is identical in both runs (L8) |
| inv_dos_oos | PASS (6,526) | PASS (6,526) | none (variable ports as window functions matched) |
| store_replen_kpi | PASS (8) | PASS (8) | none (MEDIAN / PERCENTILE with DECIMAL(38,9) cast matched) |
| store_sku_rank | FAIL (40 vs 68: 28 tie rows missing) | PASS (68) | ROW_NUMBER <= N drops ties at the cutoff (L4, semantics assumption) |
| reorder_point | FAIL (table not created) | PASS (438) | TRUNC(number, 1) does not exist in Spark: DATATYPE_MISMATCH (L2) |
| reorder_point_reject | FAIL (table not created) | PASS (32) | same Designer file as reorder_point |

Baseline: 4 of 11 PASS. Fixed: 11 of 11 PASS, row-for-row (`logs/final_validate.log`).

Orchestrated job (`job.json`, 15 tasks, runs/submit):
- Baseline job run `419691646270656`: FAILED at `s_m_PRODUCT_DYN_CACHE` (MERGE error). The inventory worklet (M4 to M6) was skipped. The alert task still ran (see L6).
- Fixed final run `146897040365370`: SUCCESS, all 11 targets PASS.
- Failure-branch run `798441134900005` (`ctl_inv_guard` raises because flag `force_inv_guard_fail` is set): guard FAILED, the alert ran once, `cmd_WRITE_DONE` UPSTREAM_FAILED, run FAILED. (Earlier run `255448081027793` with two alert tasks fired both: the double alert that led to the single-alert design.)
- Decision FALSE branch run `371676766727582` (threshold 100000): eml_LOW_ASN_VOLUME SUCCESS, Event Wait and enrichment EXCLUDED, run SUCCESS.
- Earlier fixed run before the REG_EXTRACT column: `744822542497588` (SUCCESS, 11 of 11 PASS at that point, `logs/fixed_job_validate_1.log`; superseded by the final run).

Standalone run ids (baseline, `logs/standalone_1.log`): m_ASN_XML_LOAD `1027677071971066` OK, m_PRODUCT_DYN_CACHE `910673108507614` FAILED (MERGE), m_ASN_ENRICH `7242254892394` OK, m_INV_SNAPSHOT_DELTA_DOS `926394386457513` OK, m_STORE_REPLEN_KPI `638942708794651` OK, m_REORDER_POINT_SP `711199898248746` FAILED (TRUNC). Fixed standalone: `156430837056600`, `1045718063334601`, `600448100222325`, `636390412391598`, `626003221282388`, `605622005118296` (all OK).

Operator counts (nodes excluding source and output; `sql` and `python` in brackets):

| Designer file | Baseline ops | Fixed ops | Notes |
|---|---|---|---|
| m_ASN_XML_LOAD | 8 [sql 3, python 1] | same | python = task value for the Decision |
| m_PRODUCT_DYN_CACHE | 7 [sql 0] | 7 [sql 1] | fixed: NewLookupRow replay in one sql window, unique keep last |
| m_ASN_ENRICH | 7 | 7 | |
| m_INV_SNAPSHOT_DELTA_DOS | 15 [sql 1] | same | variable ports as one sql window |
| m_STORE_REPLEN_KPI | 8 [sql 2] | same | ranks as sql RANK |
| m_REORDER_POINT_SP | 7 [sql 1] | same | UDF call in sql |
| Total | 52 ops, sql 7, python 1 (73 nodes incl. sources/outputs) | sql 8, python 1 | |

Job tasks: 15 in the fixed job (6 Designer notebooks, 7 SQL notebooks, 1 Python Timer notebook, 1 condition_task). sql-based control tasks are the Command / Event / Email equivalents (section 4).

## 3. Learnings

Each item: evidence, fix, proposed SKILL.md change. No generator or template patch was needed: `designer_gen.py` v2 and `designer_templates.json` were used unchanged (frozen copy in `baseline/tools/`).

### L1. Dynamic lookup cache with duplicate keys in one feed breaks Output merge (the biggest gap)
- Evidence: baseline job `419691646270656` and standalone `910673108507614`: `DELTA_MULTIPLE_SOURCE_ROW_MATCHING_TARGET_ROW_IN_MERGE`. The baseline lookup was a left join to the pre-run target, so every duplicate of a key looked "new" or "changed" against the same seed row. Dimension stayed at 800 rows.
- Fix (verified, 986/986): replay the dynamic cache with a window. The cache state at feed row i is the target row (seq 0) or the previous valid row of the same key. NewLookupRow = 1 when no previous state, 2 when the hash of the tracked ports differs from the previous state, 0 otherwise. Filter `new_lookup_row <> 0` is the Router, then `unique` keeps the last applied row per key (sort feed_seq DESC), then merge. The replay gives 186 INSERT / 1,939 UPDATE / 401 NOCHANGE, identical to the reference.

```sql
WITH seed AS (SELECT product_key AS k, 0 AS seq, 1 AS is_seed, CAST(NULL AS INT) AS feed_seq,
                     sha2(concat_ws('|', product_name, category, brand, CAST(unit_cost AS DECIMAL(10,2)), upc, status), 256) AS h
              FROM src_dim_product_lkp),
feed AS (SELECT o_product_key AS k, o_feed_seq AS seq, 0 AS is_seed, o_feed_seq AS feed_seq,
                sha2(concat_ws('|', o_product_name, o_category, o_brand, CAST(o_unit_cost AS DECIMAL(10,2)), o_upc, o_status), 256) AS h
         FROM flt_valid_product),
st AS (SELECT * FROM seed UNION ALL SELECT * FROM feed),
ev AS (SELECT k, seq, is_seed, feed_seq, h, LAG(h) OVER (PARTITION BY k ORDER BY seq) AS prev_h FROM st)
SELECT f.*, CASE WHEN ev.prev_h IS NULL THEN 1 WHEN ev.prev_h <> ev.h THEN 2 ELSE 0 END AS new_lookup_row
FROM ev JOIN flt_valid_product f ON f.o_feed_seq = ev.feed_seq
WHERE ev.is_seed = 0
```

- Proposed SKILL.md change: Step 2 table row "Dynamic lookup cache" becomes: "`sql` window replay of NewLookupRow (state = target row, then previous valid row per key), Router as `filter` on `new_lookup_row <> 0`, `unique` keep last per key (feed order DESC), then `output` merge. A plain join to the target is wrong when a key repeats in one feed (MERGE fails with DELTA_MULTIPLE_SOURCE_ROW...)." Add to Step 4 as item 20: "Dynamic cache within one load: the cache is updated row by row, so the second occurrence of a key compares with the first, not with the target."

### L2. `TRUNC(number, n)` is not Spark SQL (skill table is wrong)
- Evidence: standalone `711199898248746`: `[DATATYPE_MISMATCH.UNEXPECTED_INPUT_TYPE] Cannot resolve "trunc(days_of_supply, 1)" ... The first parameter requires the "DATE" type`. Spark `trunc` is date-only. Dates are fine: `TRUNC(snapshot_date, 'MM')` works.
- Fix (verified, 438 rows): `SIGN(x) * FLOOR(ABS(x) * 10) / 10` (truncates toward zero, n = 1). For n digits multiply by 10^n.
- Proposed SKILL.md change: Step 3 table, replace the `TRUNC(d, 'MM') / LAST_DAY(d)` row with two rows: "`TRUNC(date, 'MM')` → `TRUNC(date, 'MM')` (date only, works)" and "`TRUNC(number, n)` → `SIGN(x) * FLOOR(ABS(x) * 10^n) / 10^n` (Spark TRUNC is date-only; the Designer error is DATATYPE_MISMATCH)". Remove the sentence "`TRUNC(number, n)` → `TRUNC(x, n)` on numbers".

### L3. `from_xml` trims surrounding whitespace; PowerCenter keeps element text
- Evidence: validate sample for `asn_reject`: expected `" SKU-10592"` (raw text with a leading space, kept by the reference), actual `"SKU-10592"`. 9 rows. Spark's XML reader defaults to `ignoreSurroundingSpaces = true`. Clean columns (stg_asn_line) were unaffected because the SKU is trimmed anyway.
- Fix (verified, 141/141): `from_xml(xml_doc, '<schema>', map('ignoreSurroundingSpaces', 'false'))`, and TRIM in Prepare where the target needs it.
- Proposed SKILL.md change: Step 2 "XML Parser / Generator" row: add the snippet above, with the note "Spark XML trims text by default; set `ignoreSurroundingSpaces=false` when the raw value lands in a target." Also: `Lines/Line` arrays from XML need an explode with `posexplode` for the line position; `<Lines/>` produces no rows (verified).

### L4. Rank with ties at the cutoff: the skill and the source semantics disagree (OPEN)
- Evidence: `store_sku_rank`, baseline 40 rows (ROW_NUMBER <= 3 per location, <= 2 bottom), expected 68. The 28 missing rows are exactly the tied rows at the cutoff.
- What the test assumed: all rows whose RANK() <= N are returned (ties inclusive). This is my reading of the PowerCenter Rank transformation. The skill (Step 4.7) says "at most N rows per group".
- Fixed: `RANK() <= N` (passes against the inclusive reference). Result: 68/68.
- Action needed: confirm the PowerCenter Rank tie behaviour with a real session run (rows returned when ties sit on the cutoff). Until then the skill should show both options and tell the SA to test. Proposed Step 4.7 text: "Rank ties: PowerCenter returns [confirm: all tied rows or N rows]. Check with a real session on a tied fixture before choosing `ROW_NUMBER` or `RANK`."

### L5. Event Raise / Event Wait / Email / Command / Timer have no direct Lakeflow task (skill Step 8 is incomplete)
- Evidence: the mid-flow Email task (`eml_LOW_ASN_VOLUME`, `eml_ALERT_INV_FAILED`) cannot be a Lakeflow task. The skill says "Email task → job notifications", but job notifications are job-level only (on_failure / on_success), not per task on a branch.
- Conversions used and verified:
  - Email (mid-flow) → `sql` task inserting an alert row (`ops_alert`). Job-level `email_notifications` stays for run-level alerts.
  - Command (`landing_check.sh`, `check_inv_snapshot.sh`, `touch done`) → `sql` task that re-implements the check (count of ASN files via `read_files(... 'binaryFile')`, snapshot row-count guard with `assert_true`) or writes an audit row. Shell cannot run in a Lakeflow task. The shell logic must be rewritten by hand.
  - Event Raise → `sql` insert into `ops_event_log`. Event Wait (same workflow) → `sql` `assert_true(EXISTS ...)` plus `depends_on` on the raise (verified SUCCESS).
  - Timer (relative 00:30:00) → Python notebook with `time.sleep` (20 s in the test). Production value must be parameterised. No Timer equivalent exists.
- Proposed SKILL.md change: Step 8 table, replace the Email row and add rows: "Email (mid-flow) → `sql` alert task (`INSERT INTO ops_alert`) on the branch; job notifications are job-level only." "Command → `sql` guard task (re-implement the check) or a notebook; shell commands cannot run as Lakeflow tasks." "Timer → Python notebook `time.sleep(n)`; parameterise n." "Event Wait in the same workflow → `depends_on` plus an `assert_true(EXISTS ...)` task."

### L6. `run_if: AT_LEAST_ONE_FAILED` is transitive: skipped-by-upstream-failure tasks count as failed
- Evidence: baseline job `419691646270656`: `wklt_INV_REPLEN__eml_ALERT_INV_FAILED` ran SUCCESS although neither its guard nor its session had run (both UPSTREAM_FAILED because `s_m_PRODUCT_DYN_CACHE` failed). PowerCenter's `$s.PrevTaskStatus = FAILED` would not fire here.
- Evidence 2: run `255448081027793` (guard raised): two alert tasks fired (one for the guard link, one for the session link because the session was UPSTREAM_FAILED). With one alert task depending on both, a guard failure alerts once (run `798441134900005`).
- Fix: one failure task per container that depends on all links, with `AT_LEAST_ONE_FAILED`. Residual difference: an upstream failure (for example the product task) also triggers it. Document this, or check upstream status in the alert SQL.
- Proposed SKILL.md change: Step 8 link condition row: "`$s.PrevTaskStatus = FAILED` → `run_if: AT_LEAST_ONE_FAILED`, but it also fires when a dependency was skipped because of an upstream failure (UPSTREAM_FAILED counts). Use one failure task per branch, and note the over-trigger."

### L7. Decision with a workflow variable and `$s.Status` (positive, verified; with one gap)
- Evidence: `condition_task` `GREATER_THAN_OR_EQUAL` with left `{{tasks.wklt_ASN_INGEST__s_m_ASN_XML_LOAD.values.tgt_success_rows}}` worked (SUCCESS; both TRUE and FALSE branches verified). The value is set by a `python` operator at the end of the Designer file: `dbutils.jobs.taskValues.set(key='tgt_success_rows', value=int(n))`.
- Gap: `runs/submit` has no job parameters, so the workflow variable `$$WF_MIN_ASN_ROWS` is a literal (`100`) in the submitted spec. In a created job use `{{job.parameters.wf_min_asn_rows}}`.
- Proposed SKILL.md change: Step 8 Decision row: add the recipe above (task value from a Designer `python` operator, `condition_task`, `outcome` true/false on `depends_on`). Note that run-submit has no job parameters.

### L8. Shared-state dependency: a failed upstream rewrites downstream results (test design note, not a skill bug)
- Evidence: baseline `inv_delta_daily` FAIL (72 rows). The M4 spec is identical in the baseline and fixed runs. Only dim_product differed (M2 failed, so names were stale). In the fixed run it passes.
- Proposed SKILL.md change: none. Add to the validation step: "Validate each target after a clean standalone run of its upstream mappings, so one failure does not masquerade as another."

### L9. Stored Procedure transformation → UC SQL function (works)
- Evidence: `m_REORDER_POINT_SP` PASS (438 + 32 rows) with `fn_reorder_point(daily, lead, safety) = CAST(CEIL(daily * (lead + safety)) AS INT)` (the call text and connection of the Oracle procedure are not translated; the logic is re-implemented in the UDF).
- Proposed SKILL.md change: Step 2 "Stored Procedure" row: replace "MANUAL" with: "Stateless SP (returns one value) → UC SQL function `CREATE OR REPLACE FUNCTION` and call it in a `sql` operator; SP with side effects → Lakeflow SQL task. Re-implement the logic from the procedure body; the SP's connection and call text are not portable."

### L10. Aggregator FIRST / LAST are not order-guaranteed (risk, passes in this data)
- Evidence: the v2 `aggregate` template maps FIRST and LAST to `F.first` / `F.last` with no ordering. Sorting upstream does not guarantee that Spark's grouped first/last follow the sort. `store_replen_kpi` passed (8 rows) but this is luck on a small input.
- Fix proposed (not tested here): use `MIN(sku_key)` / `MAX(sku_key)` when the group is ordered by sku_key, or `MIN_BY` / `MAX_BY` with the sort key.
- Proposed SKILL.md change: Step 2 Aggregator row: "PowerCenter FIRST / LAST = `MIN_BY(x, sort_key)` / `MAX_BY(x, sort_key)` (the aggregate template's F.first / F.last have no order guarantee)."

### L11. PERCENTILE algorithm is not in the export (assumption)
- Evidence: `store_replen_kpi` PASS on P90 with linear interpolation (Spark `percentile(x, 0.9)`). The export does not say which algorithm PowerCenter uses for PERCENTILE. The reference uses linear interpolation. Only the agreement with the reference is evidence.
- Proposed SKILL.md change: Step 4.16 add: "PERCENTILE's interpolation method is not in the PowerCenter export. Confirm it against one real output before relying on it at a .5 boundary."

### L12. Validation caveat in the common validator (not a skill item)
- `validate.py` normalises every date and timestamp to DATE, so time-of-day differences in `ship_ts`, `receipt_ts` are not compared. I covered time with `lead_hours` (numeric, 2 dp). Worth a timestamp mode in the validator.

### L13. Mapping-level patterns that worked (positive evidence for the skill)
- Range lookup with Use First Value: join with `join_conditions` (t0 / t1) then `unique` keyed on the input row (`asn_no`, `line_no`), sort `valid_from ASC`. PASS, 668 rows including overlapping supplier versions.
- Lookup SQL override with WHERE and ORDER BY: `filter` (active_flag = 'Y') and `unique` (loc_code, effective_from DESC) on the lookup source before the join. PASS. The inactive newest row is correctly ignored.
- Joiner Sorted Input Detail Outer: left = master (yesterday) keeps every master row; Master Outer: left = detail. PASS (after the cascade fix, L8).
- Self-join from one source (three branches: yesterday filter, today filter, full history with variable ports). PASS.
- Sorter Distinct to `unique` with `unique_by_all_columns: true`: removed the 141 exact duplicate snapshot rows. PASS.
- Variable ports with state as a window: previous snapshot per SKU+location via LAG, OOS streak reset when stock > 0 via gaps and islands (`SUM(IIF(on_hand > 0)) OVER (ROWS UNBOUNDED PRECEDING)` plus `ROW_NUMBER` in each island). PASS, 6,526 rows, including missing snapshot days. Proposed SKILL.md addition: put this recipe in Step 4.4 (the skill has LAG only).
- Aggregator with `SUM(CASE WHEN ...)`, `COUNT(sku, cond)` as `COUNT(CASE WHEN cond THEN sku END)`, MEDIAN, PERCENTILE with `percentage: 0.9`, MAX. PASS. MEDIAN / PERCENTILE rounding through `CAST(... AS DECIMAL(38,9))` before ROUND matched the reference (Step 4.16 advice works).
- XML Parser with `posexplode` over `Lines.Line` gives the line number in document order (equivalent to the PowerCenter parser row order). PASS.
- Update Strategy DD_REJECT: filter with the reject reason and the excluded port wired to the reject output (`ex()` helper). PASS (stg_asn_line 668, asn_reject 141 after L3).
- REG_EXTRACT (whole-string) → `REGEXP_EXTRACT(x, '^...$', 1)` with anchors. PASS.
- Worklet and session flattening: keys with `__` (for example `wklt_INV_REPLEN__s_m_INV_SNAPSHOT_DELTA_DOS`). The `{{tasks.<key>.values}}` reference works with these keys. Three-level nesting flattened without problems.

### L14. Worklet variables and parameters are not carried into the Lakeflow job (GAP, not fixed)
- `$$WKLT_STORE_SCOPE` (worklet variable, passed to `s_m_STORE_REPLEN_KPI` through an instance parameter) became a literal `'ALL'` in the M5 filter. The par file values (`$$LOAD_DATE`, `$$WF_MIN_ASN_ROWS`) are literals in the Designer files and the job spec. The skill's Step 6 `env_config` pattern is the only documented route, and it does not cover flows from a task parameter.
- Proposed SKILL.md change: Step 6 add: "Worklet variables passed as session parameters → notebook `base_parameters` in the job; read them in the `env_config` python operator with `dbutils.widgets.get`. Not yet tested headless; verify before relying on it."

### L15. "Fail parent if this task fails" and concurrency (equivalence, no construct)
- "Fail parent if this task fails" on `s_m_INV_SNAPSHOT_DELTA_DOS` has no separate construct. The failing task fails the job run (verified: run `798441134900005` FAILED). Record this equivalence in the Step 8 table.
- Concurrent run (Do not allow) and the schedule (cron, timezone) belong to the job definition, not to the submitted run. `runs/submit` cannot set them. For the created job: `schedule.quartz_cron_expression = "0 30 4 * * ?"`, `timezone_id = America/Chicago`, `max_concurrent_runs = 1`. Not created here (no create-job step was run).

## 4. Things the skill does not cover (and how this test converted them)

| PowerCenter construct | Conversion used | Gap |
|---|---|---|
| Command task (shell) | `sql` task re-implementing the check (L5) | no shell in Lakeflow tasks |
| Email task (mid-flow) | `sql` alert task (L5, L6) | job notifications are job-level only |
| Timer task | Python notebook `time.sleep(20)` (test), 1800 s in production | no timer construct |
| Event Raise / Wait inside a workflow | `sql` raise and wait-check plus `depends_on` (L5) | skill says Raise is "not needed" |
| Decision with `$s.Status` and a workflow variable | `condition_task` on a task value (L7) | run-submit has no job parameters |
| Worklet variables passed by parameters | literal in the Designer file (L14) | not carried |
| Three-level nested worklets | flattened into the job (keys `__`) | none |
| Reusable session | one Designer file, one task (instance in one worklet) | none |
| Fail parent if this task fails | job fails on task failure (L15) | none |
| Concurrent run / scheduler | job definition, not run (L15) | none |
| Stored Procedure transformation | UC SQL function (L9) | call text and connection not portable |
| Session SQL override on the source | `filter` with a 14-day window literal (see m_INV spec) | skill says session overrides beat mapping; the window is a literal, not the session parameter |

## 5. Files

- `source/wf_SCM_INVENTORY_REPLENISHMENT.xml`, `source/wf_SCM_INVENTORY_REPLENISHMENT.par`
- `data/` (CSV feeds and seeds, `data/asn/*.xml`), `expected/` (11 CSVs)
- `tools/`: `gen_source.py`, `gen_data.py`, `expected.py`, `setup.sql`, `build_designer.py` (baseline), `build_fixed.py` (fixed), `build_job.py` (baseline job), `build_job_fixed.py` (fixed job), `deploy.sh`, `run_standalone.sh`, `show_run.py`, `ctl/*.sql|py` (control notebooks)
- `baseline/designer/` (6 Designer files), `baseline/job.json`, `baseline/tools/` (frozen copy of designer_gen.py and designer_templates.json)
- `designer/` (6 Designer files + specs, fixed), `job.json` (fixed job, final run), `job_false_branch_variant.json` (FALSE-branch variant)
- `logs/` (run logs and validation output)

## 6. Assumptions I made about PowerCenter semantics (review these)

1. Rank ties: all rows with RANK() <= N are returned (L4). Unverified.
2. Joiner Detail Outer keeps all master rows; Master Outer keeps all detail rows (standard definitions). Joiner Sorted Input with unsorted inputs is not modelled.
3. Lookup range, Use First Value: cache order is supplier_code, valid_from ASC.
4. Dynamic lookup: a NOCHANGE row does not update the cache, and `last_feed_seq` is the last row that changed the record. Compare ports are product_name, category, brand, cost, upc, status.
5. PERCENTILE: linear interpolation (L11). MEDIAN: exact mean of the two middle values, then ROUND half away from zero.
6. Variable ports: "previous" means the previous snapshot row of the same SKU+location in sort order (missing days are not filled).
7. Reject reason priority: BAD_SHIP_DATE, then BAD_SKU, then BAD_QTY (ASN); BAD_SKU, BAD_UPC, BAD_COST (product).
