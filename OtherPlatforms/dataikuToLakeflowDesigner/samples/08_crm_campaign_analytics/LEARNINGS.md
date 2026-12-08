# dku_03_marketing: Dataiku DSS → Lakeflow Designer (complex, cross-project)

Schema `daphnedemos_catalog.mig_cx_dku_03` · workspace `fevm-daphnedemos` · warehouse `2070ab597ea5159d`.
Skill under test: `OtherPlatforms/dataikuToLakeflowDesigner` (SKILL.md + v1 `designer_gen.py`, baseline).
Fixed pass uses the Informatica skill's v2 generator + templates (copied to `tools/v2/`, unmodified).

## Caveat on source fidelity (read first)

No Dataiku instance was available. `source/` is a **hand-modelled DSS project export** that follows the
layout of `samples/05_very_complex_customer_360` (params/variables/datasets/recipes/*.shaker|.join|.window|
.grouping|.topn|.split|.distinct|.sql|.python, scenarios). Payload field names for `application`,
`shared dataset`, `split FILTER`, `distinct`, `topn`, and the scenario `dataset_change` trigger are
**my reconstruction, not verified against a real DSS export**. Learnings about those constructs are
therefore "what the skill does not say", not "what DSS does".

## Test case summary

Two DSS projects, synthetic grocery retailer (seed 20261208).

```
CRM_CORE (shared/curated)
  crm_customers_raw ──prep_customers (Prepare, 11 steps)──► crm_customers_prepared
  crm_customers_prepared ──topn_customer_latest (Top N, 1 per customer, DESC signup + row tie-break)──► crm_customers_dedup
  crm_transactions_raw ──prep_txn (Prepare, parseDate x2, round half-up)──► crm_txn_clean (Redshift managed)
  (crm_txn_clean, crm_customers_dedup) ──join_txn_customer (LEFT, computed col on unselected signup_date)──►
     ──window_txn_running (ROWS running sum, lagdiff, row_number, tie-break txn_id)──►
     ──group_rfm (count, sum, avg, max, countDistinct store, sum refunds)──►
     ──sql_rfm_scores (Redshift SQL: NTILE x3 w/ tie-break, PERCENT_RANK, DENSE_RANK, rfm_code)──► crm_rfm  [EXPOSED]
  CRM_NIGHTLY scenario: build crm_rfm, recordCount >= 500, metric mean(amount_sum), email reporter

CAMPAIGN_ANALYTICS (consumer)
  crm_rfm  [shared from CRM_CORE, cross-project read]
  campaign_contacts_raw ──prep_contacts──► contacts_clean ──split_contacts (FILTER rules: T / H / other dropped)──►
     contacts_treated ──distinct_campaign_treated──► campaign_treated
  campaign_calendar (Inline/editable, 3 campaigns) ─┐
  crm_rfm (country not null) ───────────────────────┴─CROSS JOIN──► ──LEFT ANTI campaign_treated──► campaign_control
  conversions_raw ──prep_conversions (round to cents)──► conversions_clean
  APPLICATION ATTRIBUTION_APP (param country) instantiated twice: attribution_de, attribution_at
     join conv x rfm(country) ; join touches x rfm(country) ;
     non-equi join  contact_ts <= order_ts <= contact_ts + 14 days ;
     window: last touch (contact_ts desc, contact_id desc), n_touches, linear credit (round half up)
     python merge_asof(backward, tolerance 14d, by customer)  -> cross-check table
  uplift_script (SQL script: CTE chain + UNION ALL pooled rows) -> campaign_uplift
  CAMPAIGN_WEEKLY scenario: trigger dataset_change(crm_rfm); check rowcount; metric drift; Python set
     variables; conditional build (${build_attribution}); build uplift; Slack reporter; webapp (MANUAL)
```

Targets validated (10): `crm_customers_dedup` (900), `crm_rfm` (1000), `campaign_treated` (1850),
`campaign_control` (921), `conversions_clean` (2500), `attribution_touch_de` (204), `attribution_touch_at` (134),
`asof_last_touch_de` (188), `asof_last_touch_at` (128), `campaign_uplift` (18 = 3 campaigns x (5 segments + pooled ALL)).

Row counts are the expected counts. Sources: 9000 transactions (~4% orphan customers, ~1% bad dates, 3-decimal
amounts with .xx5 boundaries, refunds), 1056 customer rows (150 re-imported duplicates, 6 keyless rows,
mixed-case / padded keys, country variants, 5% unparseable signup dates), 4000 contacts (lowercase campaign ids,
`t ` flags, 10% sent before the window, exact 14-day boundary timestamps), 2500 orders (exact +14 day boundaries,
returns).

## Results table

Baseline = skill as it is today (v1 generator). Fixed = v2 operators where they exist.
"shared" = `common/validate.py` (as shipped). "tol" = `tools/validate_tol.py` (|a-b| <= 0.01 numerics,
'' and NULL both empty; see L1/L2/L3).

| target | baseline shared | baseline tol | fixed shared | fixed tol | root cause of the shared-validator diff |
|---|---|---|---|---|---|
| crm_customers_dedup | FAIL (76 rows) | PASS | FAIL (76 rows) | PASS | validator asymmetry: expected CSV '' is read as NULL (NULLIF), actual '' is not (L2). Engine values are equivalent under DSS "empty" semantics |
| crm_rfm | FAIL (6 rows) | PASS | FAIL (6 rows) | PASS | ROUND(x,2) comparison flips at an exact .xx5 (avg_amount 91.795 = 91.79 vs 91.80) (L1) |
| campaign_treated | PASS | PASS | PASS | PASS | |
| campaign_control | PASS | PASS | PASS | PASS | |
| conversions_clean | PASS | PASS | PASS | PASS | |
| attribution_touch_de | PASS | PASS | PASS | PASS | |
| attribution_touch_at | PASS | PASS | PASS | PASS | |
| asof_last_touch_de | PASS | PASS | PASS | PASS | merge_asof and the SQL last-touch window agree row for row |
| asof_last_touch_at | PASS | PASS | PASS | PASS | |
| campaign_uplift | PASS | PASS | PASS | PASS | ratio-of-sums and 14-day inclusive window match to the cent |

Overall: baseline 10/10 under tol (8/10 under the shipped validator, both diffs are validator artifacts);
fixed 10/10 under tol (8/10 shipped). Neither pass produced a real data-value mismatch, so the
learnings are mainly about **the skill's validation recipe**, **v2 operator pitfalls**, and **coverage gaps**.

Negative control for the tol validator: a +0.02 perturbation in `crm_rfm.amount_sum` is reported FAIL (1 row).

Run ids (final successful runs of the full 9-task workflow, `run_job.py`):
- fixed: **949071576549366** (SUCCESS, all tasks)
- baseline: 1008483198327870 (SUCCESS, all tasks)

Operator counts per Designer file (from `specs/`):

| file | baseline ops (sql / python) | fixed ops (sql / python) |
|---|---|---|
| crm_core_customers | 7 (1 / 0) | 6 (1 / 0) |
| crm_core_rfm | 12 (3 / 0) | 11 (2 / 0) |
| campaign_prep | 19 (1 / 0) | 24 (0 / 0) |
| attribution_de | 11 (1 / 1) | 12 (1 / 1) |
| attribution_at | 11 (1 / 1) | 12 (1 / 1) |
| **total** | **60 (7 sql / 2 py)** | **65 (5 sql / 2 py)** |

Job-level (not Designer): `gate_checks` (sql file), `campaign_uplift` (sql file), `set_vars` (python notebook),
`cond_build_attribution` (condition task). Fixed has **fewer sql operators but more operators overall**:
the extra are `_rescued_data` drop-selects (L10) and the explicit control projection (L9).

## Learnings

Each: evidence / fix / proposed SKILL.md change. Section names refer to the current SKILL.md.

### L1. Step 10 numeric comparison flags false diffs at .xx5 boundaries
- **Evidence:** shared `validate.py` (`ROUND(CAST(x AS DOUBLE),2)` on both sides): `crm_rfm` 6 rows differ, e.g.
  `C000871 avg_amount`: expected 91.79 (Python float 917.95/10 = 91.79499999999999), Designer 91.80 (Spark sum order).
  The brief's own rule is numeric tolerance 0.01; the 2-dp equality is stricter than the rule and fails on noise.
- **Fix:** compare `ABS(a - b) <= 0.01` per numeric column (done in `tools/validate_tol.py`).
- **Proposed SKILL.md change (Step 10, item 2):** replace the normalisation list with:
  "Numerics: `ABS(CAST(a AS DOUBLE) - CAST(e AS DOUBLE)) <= 0.01` (join on the non-numeric columns, compare numerics
  with tolerance). Do **not** compare `ROUND(x, 2)` strings: a value on an exact .xx5 flips on 1-ulp noise."

### L2. Step 10 NULL normalisation is asymmetric for DSS "empty"
- **Evidence:** shared validator: `crm_customers_dedup` 76 rows fail. Expected CSV `first_name` '' is normalised by
  `NULLIF(c,'')` to NULL → `<null>`; actual `first_name` '' (kept by `COALESCE(TRIM(first_name),'')`) stays ''.
  Under DSS semantics (empty = NULL or "") both are the same value.
- **Fix:** normalise both sides the same way, e.g. `NULLIF(TRIM(CAST(x AS STRING)), '')` on actual **and** expected.
- **Proposed SKILL.md change (Step 10):** "Normalise empty strings and NULL identically on both sides
  (`NULLIF(TRIM(CAST(x AS STRING)),'')`). DSS treats both as empty (Step 5 item 1)."

### L3. Step 10 compares timestamps at DATE granularity
- **Evidence:** shared validator casts `timestamp` columns to DATE. The attribution window is a 14-day boundary test
  (contacts placed exactly 14 days before an order) and a date-level compare cannot see a 1-second error.
- **Fix:** `tools/validate_tol.py` compares timestamps to the second, and the attribution outputs carry
  `touch_lag_seconds` so a boundary bug shows up as a numeric diff.
- **Proposed SKILL.md change (Step 10):** "Compare timestamps at full precision (to the second). Only use DATE when the
  DSS column is a DSS date. For interval logic add a `*_seconds` column so boundary errors are visible."

### L4. SQL-recipe ROUND is not DSS round(): dialect semantics differ
- **Evidence (semantic, from the source):** DSS `round()` in a Prepare/formula = Java `Math.round` (half up toward +inf;
  Step 4: `FLOOR(x+0.5)`). The **Redshift SQL recipe** `ROUND(x, 2)` is half away from zero on exact NUMERIC.
  Uplift rows with negative `uplift_pp` (12 of 18) are exposed to the difference, but no exact negative .xx5 landed in this
  data set, so the difference was **not exercised**. The reference uses exact Fractions with half-away-from-zero for
  the SQL recipe and half-up for Prepare.
- **Fix:** convert SQL-recipe ROUND to Spark `ROUND` (HALF_UP = away from zero) on DECIMAL inputs; keep
  `FLOOR(x*100+0.5)/100` only for Prepare/formula `round()`.
- **Proposed SKILL.md change (Step 4 table, and Step 5 item 7):** "`round(x)` (DSS formula / Prepare) = `FLOOR(x+0.5)`.
  A **SQL recipe**'s ROUND keeps its own dialect semantics (Redshift/Postgres/Snowflake ROUND = half away from zero):
  translate to Spark `ROUND` on `DECIMAL` (not to FLOOR), and check negatives."

### L5. Window: NTILE / PERCENT_RANK / DENSE_RANK are not in the DSS Window recipe table
- **Evidence:** RFM quintiles need `NTILE(5)`. DSS Window recipe only has rank/rowNumber/denseRank and frame aggregates
  (Step 2 Window row). `NTILE` and `PERCENT_RANK` ties are non-deterministic without a tie-breaker, so the source
  scores must carry `customer_id` as the tie-break (in both the Redshift source and the Spark rewrite).
- **Fix:** `sql` with an explicit tie-break in every window ORDER BY (done in `sql_rfm_scores` / `rfm_sql`).
- **Proposed SKILL.md change (Step 2, Window row):** add "`NTILE(k)`, `PERCENT_RANK`, `CUME_DIST`, `LEAD`: `sql`. Always
  add a unique tie-break to every ORDER BY (NTILE and LAG are order-sensitive)."

### L6. Group countDistinct → aggregate 2.0.0 (the "countDistinct → sql" rule is outdated)
- **Evidence:** baseline `group_rfm` was `sql` (`COUNT(DISTINCT store_id)`). Fixed `group_rfm` is `aggregate@2.0.0` with
  `COUNT_DISTINCT`, and the fixed run succeeded and validated (`crm_rfm.store_id_distinct`).
- **Fix:** `aggregate@2.0.0` (from `tools/v2`) with `fn: COUNT_DISTINCT`.
- **Proposed SKILL.md change (Step 2 table, Group row):** "countDistinct → `aggregate` 2.0.0 (`COUNT_DISTINCT`). `first/last/concat`
  remain `sql` (DSS first/last depend on row order: add an explicit order or do not convert)."
- Also note: DSS Group `first`/`last` are row-order dependent. I did not use them in this test.

### L7. Prepare recipe → one prepare 3.0.0 operator
- **Evidence:** baseline `prep_customers` was 4 transforms + filter. Fixed is one `prepare@3.0.0` with ordered actions
  (`trim`, `text_case`, `formula` …; each formula sees earlier targets). Output identical (`crm_customers_dedup` validated).
  `prep_txn`: 6 transforms/filters collapsed to prepare + filter.
- **Fix:** `prepare@3.0.0` actions. The v2 action keys: `trim{columns,side}`, `text_case{columns,case: lower|upper|title}`,
  `formula{target,expression}`. `fill_null{columns,with}` only fills NULL; DSS "empty" also needs `''`, so I used a
  `formula CASE WHEN x IS NULL OR x = ''` (L7b).
- **Proposed SKILL.md change (Step 3):** "A whole Prepare recipe is one `prepare` 3.0.0 operator; processors become
  ordered actions (`trim`, `text_case`, `formula`, `parse_date`, `rename_columns`). Use `formula` for DSS 'empty' (NULL or ''),
  because `fill_null` only covers NULL."

### L8. v2 join@4.0.0 defaults change DSS join semantics
- **Evidence:** v2 `join` body: `match_case` defaults to False, which applies `UPPER(TRIM(...))` to string join keys.
  DSS joins compare keys exactly. Fixed pass sets `match_case: true` (keys are already trimmed/uppercased upstream, so this
  did not change results here, but the default is wrong for case-sensitive keys).
- **Fix:** `"match_case": true` on every join. Projection: join@4 keeps **all** columns of both sides (no selectExpr):
  duplicates are renamed `right_<col>`, unchecked edits drop them. Computed columns need a `prepare` after the join.
- **Proposed SKILL.md change (Step 2, Join row):** "Set `match_case: true` (DSS joins are exact). v2 join projects every
  column; drop with `columns[i].edits` (`checked:false`) or a Select. Computed join columns: a `prepare` after the join."

### L9. v2 join: LEFT ANTI and cross join pitfalls (both caused real failures)
- **Evidence 1 (left_anti):** `UNRESOLVED_COLUMN t1.campaign_id` when the right side's columns were not unchecked. Fix:
  unchecked all right-side columns (`drop_right`).
- **Evidence 2 (projection):** `anti_ctl` / `cross_cc` kept every rfm column, so `campaign_control` failed with
  DELTA_METADATA_MISMATCH against the existing 4-column table. Fix: a `transform` select after the join.
- **Cross join:** use `cross_join: true` with `join_type: inner` (`join_type: cross` is the v1 spelling and is not the v2 flag).
- **Proposed SKILL.md change (Step 2, Join rows, anti and cross):** "LEFT ANTI on v2: uncheck every right-side column
  (edits). Cross join: `cross_join: true`. Always end a join with a Select when the target schema is fixed."

### L10. read_files adds `_rescued_data`; pass-through operators leak it into outputs
- **Evidence:** `DELTA_METADATA_MISMATCH` in fixed `campaign_prep`: table schema 3 columns, data schema had
  `_rescued_data: string`. v1 `transform` (explicit list) dropped it implicitly; v2 `prepare` and `join` keep it.
- **Fix:** a `transform` select right after every `file_source` (done for the 5 CSV sources).
- **Proposed SKILL.md change (Step 1/7, file sources):** "`read_files` (file_source) always adds `_rescued_data`. Add a
  Select after every file source that drops it, or every pass-through output will not match the table schema."

### L11. Job wiring details (Step 8) that break runs
- **Evidence:** (a) SQL task files must be `workspace import --format RAW` (type FILE). With `SOURCE`/`AUTO` they become
  NOTEBOOK and the job fails with "Unable to fetch SQL file". (b) Python notebook task path must include the `.py` suffix
  ("Unable to access the notebook …"). (c) Designer file path = the imported `.designer.ipynb` path.
- **Proposed SKILL.md change (Step 8):** "SQL script/checks → a `sql_task` file uploaded with `--format RAW`.
  Python 'set variables' → notebook task, path with `.py`, `dbutils.jobs.taskValues.set`."

### L12. Condition task on a task value gates downstream tasks (worked)
- **Evidence:** `cond_build_attribution` (EQUAL_TO `{{tasks.set_vars.values.build_attribution}}` = "true") set
  `attribution_de/at` to run; both SUCCESS. Positive confirmation for DSS "conditional build".
- **Proposed SKILL.md change (Step 8, scenarios):** "DSS scenario variable + `if` build → `set_vars` notebook task +
  `condition_task` (EQUAL_TO on `{{tasks.<t>.values.<key>}}`) with `depends_on: outcome true`."

### L13. Cross-project shared dataset and trigger: not covered
- **Evidence:** DSS `shared` dataset (CRM_CORE → CAMPAIGN_ANALYTICS) and `dataset_change` trigger are absent from the skill.
  I read the exposed table by UC name (`crm_rfm`) and modelled the trigger as `depends_on` in a single run;
  `runs/submit` cannot carry a `table_update` trigger. The trigger itself is **not tested**.
- **Proposed SKILL.md change (new Step 8b):** "DSS shared/exposed dataset → UC table (same catalog) or a cross-catalog
  read; dataset-change trigger → Lakeflow `trigger.table_update` on the exposed table(s), defined with `jobs.create` (not runs/submit)."

### L14. DSS Application (application-as-recipe): not covered; instantiated by hand
- **Evidence:** `ATTRIBUTION_APP` with parameter `country` instantiated twice. I generated two Designer files from one builder
  (`attribution(cc)`) with the country literal baked into the pre-filter. This is **not parameterised** and the copies
  can drift. Untested: whether a Designer file can take `country` from a job parameter (widget) and be run as one
  `for_each` task.
- **Proposed SKILL.md change (new section):** "DSS Application instance → one Designer file per instance generated from the
  sub-flow template, OR (if the Designer file reads `dbutils.widgets`) one file + `for_each` job task. Document which."

### L15. Variables: skill Step 6 (env_config) was not used. Gap, not a pass.
- **Evidence:** `as_of_date` (2026-11-30) and `attribution_window_days` (14) are hard-coded in the converted
  operators and SQL. DSS `${...}` substitutions in SQL and formulas were resolved by hand. Standard vs local override
  (`build_attribution`) was resolved by hand too.
- **Proposed SKILL.md change (Step 6):** already documented; add "resolve every `${var}` in SQL recipes and formulas to an
  `env_config` row or a job parameter, and state the resolution in the readme."

### L16. Split FILTER: exclusivity only partly exercised
- **Evidence:** the Split rules here are mutually exclusive values (`T` vs `H`), so first-match vs exclusive was not
  stressed. Not validated for overlapping rules.
- **Proposed SKILL.md change (Step 2, Split row):** add an overlapping-rule example and the first-match rewrite
  (`rule2 AND NOT rule1`).

## Things the skill doesn't cover (and how I handled them)

| DSS construct | Handling in this pass |
|---|---|
| Application / application-as-recipe (ATTRIBUTION_APP) | hand-instanced twice, not parameterised (L14) |
| Shared / exposed dataset (cross-project read) | UC table read (L13) |
| Scenario `dataset_change` trigger | not implemented; depends_on in one run (L13) |
| Scenario checks (recordCount, metric drift) | two SQL asserts in `crm_gate.sql` (`assert_true`), drift vs `dq_metric_history`. Passed |
| Scenario "Set variables" Python step | `set_vars` notebook + `taskValues` (L12) |
| Scenario reporters (mail/Slack) | MANUAL. Not converted |
| Webapp "Campaign Uplift" (readme only) | MANUAL. Not converted |
| Pivot dynamic values + otherColumnsAggregation, Fold | **not in this test** (not in the DSS export) |
| Stack with custom column mapping | **not in this test** |
| Sample (first N / random seeded), Split RANDOM | **not in this test** |
| Top N global (no keys) | not in this test (Top N per customer only, sql) |
| ColumnsSelector by pattern, mass Rename | not in this test (explicit column lists only) |
| Step groups (`metaType: GROUP`) | not in this test (flat steps) |
| Join 5-way chain, `maxMatches: 1` with ordering | **not in this test**: joins are 2-way (dedup via Top N) |
| Null concatenation `+`, `inc()`, `trunc()`, `split()`/`join()`, `asDate` edge | **not in this test** (avoided: DSS null-concat semantics unverifiable without DSS) |
| Group `first`/`last`/`concat` | not in this test (order-dependent, see L6) |
| Global instance variables (`dataiku.get_custom_variables`) | not in this test |
| Partitioning | none in the export |

## Operator and template notes (v2 generator, `tools/v2`)

- `prepare@3.0.0` `fill_null` fills only NULL. DSS FillEmpty also fills `''`: use a `formula`.
- `filter@3.0.0` emitted as `templateVersion 1.0.0` by the generator (outputs `filtered_data`): worked.
- `transform@3.0.0` mode `select` with `edits` + `ordered`: worked for drop-columns.
- `unique@1.0.0` with `unique_by_all_columns: false`, `columns`: worked (Distinct on keys).
- `output@4.0.0`: the generator emitted `1.0.0` for outputs here; `write_mode: overwrite` worked.
- `python@2.0.0` (`code` config, `data[i]` list): merge_asof ran and matched the SQL window row for row.

## Files

- `source/` DSS export (hand-modelled, see caveat), `data/` synthetic CSVs, `expected/` reference outputs
- `tools/gen_source.py`, `tools/gen_data.py`, `tools/expected.py` (independent reference), `tools/build_baseline.py`,
  `tools/build_fixed.py`, `tools/make_job.py`, `tools/validate_tol.py`, `tools/designer_gen.py` + `designer_templates.json` (v1 copy),
  `tools/v2/` (v2 copy)
- `baseline/` baseline specs, Designer files, `sql/`, `job/job.json`, validation logs
- `designer/` fixed final files: `*.designer.ipynb`, `specs/`, `sql/`, `set_variables.py`, `job.json`, validation logs

---

## Round 2 (coverage extension): stack, split, top-N ties, samples, 5-way join, pivot, fold, group, dates, parameterised application, env_config

Round-2 targets (14) live in schema `mig_cx_dku_03` with prefix `r2_`. Sources: `source/CAMPAIGN_ANALYTICS` (round-2
recipes added by `tools/gen_source_r2.py`), reference `tools/expected_r2.py` (reads raw CSVs + round-1 reference CSVs).
Baseline = v1 generator (`tools/designer_gen.py`), fixed = v2 generator (`tools/v2/`). Files: `round2/baseline/`, `round2/designer/`.

Round-2 fixed run: **557468670372544** (SUCCESS, 6 tasks incl. two parameterised attribution runs).
Round-2 results: fixed **14/14** under `validate_tol.py` and **14/14** under the shipped `validate.py`.
Baseline (skill as-is): see `round2/baseline/validate_summary.txt`: 5 PASS, 5 FAIL, 1 COLUMNS, 1 no output (fold task failed) out of 14 targets.

### Coverage status (what was asked vs what was done)

| requested feature | status |
|---|---|
| Pivot, dynamic values (most frequent N) + otherColumnsAggregation | done: baseline v1 FAIL (no top-N, no other); fixed python PASS (R2-6) |
| Fold | done: baseline v1 unpivot FAIL on mixed DECIMAL (R2-7); fixed sql stack + CAST PASS |
| Stack, custom mapping (by name) + origin column | done: baseline positional FAIL (R2-1); fixed v2 combine union_by_name PASS |
| Sample first N | done PASS |
| Sample seeded random | **substituted**: DSS seeded random cannot be reproduced; crc32 % 10 = 0 hash sample PASS (R2-4) |
| Top N per group with ties | done: baseline ROW_NUMBER FAIL; fixed RANK PASS (R2-2). DSS ties option is an assumption |
| ColumnsSelector by pattern | **not done** (only explicit column lists were used) |
| Mass rename | **not done** |
| Step groups (metaType GROUP) | **not done** (flat steps) |
| 5-way chained join, computed cols on unselected columns | done: baseline v1 PASS, fixed join@4 + prepare PASS (R2-5) |
| Null-safe string concatenation | done with CONCAT_WS (nulls skipped). DSS `+` with NULL semantics unverified; no NULL seg_label occurred (R2-13) |
| round() half-up on negatives | covered by round 1: refund amounts are negative and flow into amount_sum (PASS) (R2-14) |
| parseDate / diff / inc / trunc | diff, parseDate: round 1 PASS; inc (DATE_ADD) PASS; trunc: baseline DATE_TRUNC FAIL, fixed TRUNC PASS (R2-9) |
| Group first / last / concat | done: baseline unordered concat FAIL; fixed ordered PASS (R2-8) |
| Split FILTER rules (overlapping, first match) | done: baseline PASS (3 outputs), fixed PASS |
| Application as ONE parameterised file | done: one `r2_attr` Designer file, two notebook tasks with base_parameters country DE/AT; outputs PASS (R2-11). `for_each_task` **not tested** |
| env_config (Step 6) incl. local override | done: standard window 10, local 14 used; 55 of 204 DE touches are older than 10 days, so the override changes results (R2-12) |

### R2-1. Stack (DSS vstack, custom mapping by name) is positional in the v1 combine
- **Evidence:** baseline `stack` = v1 `combine` (UNION ALL). The holdout branch's columns were reordered (customer_id before campaign_id), so the union by position swapped them: `r2_contacts_stacked` FAIL, 580 of 3603 rows wrong (exactly the holdout rows).
- **Fix:** v2 `combine@2.0.0` with `union_by_name: true` (fixed, PASS 3603 rows).
- **Proposed SKILL.md change (Step 2, Stack row):** "DSS Stack unions **by name**. Use `combine` 2.0.0 with `union_by_name: true`. The v1 `combine` unions **by position**: use it only when every input has identical column order, and align with a Transform first."

### R2-2. Top N with ties: the skill's Top N mapping drops tied rows
- **Evidence:** baseline `ROW_NUMBER() ... WHERE rnk <= 1`: 3 rows; the reference keeps every row tied on the lowest channel per campaign (1299 rows). Fixed `RANK()` PASS.
- **Assumption:** DSS Top N with ties is modelled as "keep every row with RANK <= N". I could not verify the DSS option against a real DSS instance; document this when converting.
- **Proposed SKILL.md change (Step 2, Top N row):** "Top N keeps one row per group (ROW_NUMBER). If the DSS recipe keeps ties (or the user asks for ties), use `RANK() <= N` and state the tie semantics in the readme."

### R2-3. Split FILTER rules with overlap: skill guidance is sufficient
- **Evidence:** baseline filters with explicit `AND NOT (…)` for rules 2 and 3 gave 1018 / 2005 / 355 rows, all PASS (fixed the same).
- **Proposed SKILL.md change:** none. Optionally cite this as the worked example for overlapping FILTER rules.

### R2-4. Random sample: substitute, and say so
- **Evidence:** DSS "random sample (seeded)" cannot be reproduced in Spark. I used `pmod(crc32(contact_id), 10) = 0` (422 rows, PASS on both passes). The first-N sample (sorted by contact_id, 300 rows) PASS.
- **Proposed SKILL.md change (Step 2, Sample row):** "Seeded random sample: the DSS seed cannot be reproduced. Use a deterministic hash (`pmod(crc32(key), m) = r`), document that the sampled rows differ from DSS, and never claim row-equality with DSS random output."

### R2-5. 5-way chained join with computed columns referencing unselected columns (positive)
- **Evidence:** baseline v1 join chain (4 joins: LEFT, LEFT, INNER, LEFT) with unselected `signup_date` and `campaign_start` carried through each join's expressions and used in a computed column in the last join: 4000 rows PASS. Fixed join@4 + prepare formulas PASS.
- **Note:** the v1 join needs every carried column re-listed in each join's `expressions`. The v2 join keeps all columns and needs `edits` to drop duplicates (see R2-6 and round-1 L8/L9).
- **Proposed SKILL.md change (Step 2, Join row):** add "A chain of N joins: carry unselected columns through each join's expressions (v1) or keep them (v2 projection), and compute the derived columns in the last join."

### R2-6. Pivot with dynamic values and other-column aggregation is not in the v1 pivot
- **Evidence:** v1 `pivot` config keys are `mode, pivot_column, value_column, agg_fn, exclude_columns, null_behavior` (no top-N, no other). The baseline gave `r2_channel_pivot` with `SMS_cnt, EMAIL_cnt` only: `other_cnt` missing (COLUMNS FAIL). Fixed: a python operator computes the top-2 channels at run time, pivots with `F.when(... else 'OTHER')`, and renames to `_cnt`: PASS (3 rows, 4 columns).
- **Proposed SKILL.md change (Step 2, Pivot row):** "Dynamic pivot (most frequent N) with other aggregation: `python` operator that derives the top values at run time, pivots, and folds the rest into `other`. v1 `pivot` is static-or-all-values only."

### R2-7. Fold (unpivot): mixed DECIMAL precisions fail in stack()
- **Evidence:** baseline v1 `pivot` mode `unpivot` (3 rate columns) failed: `DATATYPE_MISMATCH.STACK_COLUMN_DIFF_TYPES`: `DECIMAL(27,2)` vs `DECIMAL(28,2)`. The round-1 SQL script produces decimals of different precision. Fixed: `sql` `stack(3, 'metric', CAST(col AS DOUBLE), …)` PASS (9 rows). v2 has no unpivot operator.
- **Proposed SKILL.md change (Step 2, Fold row):** "Fold/unpivot needs one common type: CAST all value columns to DOUBLE (or one DECIMAL) before the unpivot. Mixed DECIMAL precisions fail in `stack()`."

### R2-8. Group first / last / concat needs an explicit ORDER BY
- **Evidence:** baseline `ARRAY_JOIN(COLLECT_LIST(order_id), ',')`: the concatenated list order differs from the reference for some customers (the number of mismatched customers was not counted; `r2_customer_orders` FAIL; `n_orders`, `first_amount`, `last_order_id` correct). Fixed: `ARRAY_JOIN(TRANSFORM(SORT_ARRAY(COLLECT_LIST(STRUCT(order_ts, order_id))), x -> x.order_id), ',')` PASS (891 rows). `MIN_BY`/`MAX_BY` with `STRUCT(order_ts, order_id)` gave the ordered first/last in both passes.
- **Proposed SKILL.md change (Step 2, Group row):** "DSS first/last/concat depend on row order. Always order explicitly: `MIN_BY/MAX_BY(x, STRUCT(order_cols))`; concat with `SORT_ARRAY(COLLECT_LIST(STRUCT(...)))`. An unordered `COLLECT_LIST` is non-deterministic."

### R2-9. trunc(date, 'month') is a DATE in DSS; DATE_TRUNC returns a TIMESTAMP
- **Evidence:** baseline `DATE_TRUNC('MONTH', signup_date)` → `signup_month` is a timestamp (`2025-01-01 00:00:00`) vs the DSS date (`2025-01-01`): `r2_date_funcs` FAIL (900 rows, type drift). Fixed `TRUNC(signup_date, 'MM')` returns DATE: PASS. `inc(d, 30, 'days')` → `DATE_ADD(d, 30)` PASS in both.
- **Proposed SKILL.md change (Step 4 table):** "`trunc(d, 'month')` → `TRUNC(d, 'MM')` (returns DATE). `DATE_TRUNC` returns TIMESTAMP: cast it when the DSS column is a date. Check the type of every date-function output against the DSS schema."

### R2-10. Re-running a changed output needs a DROP (confirmed twice)
- **Evidence:** the fixed pass hit `DELTA_FAILED_TO_MERGE_FIELDS` (`signup_month` timestamp → date) and `DELTA_METADATA_MISMATCH` (`r2_channel_pivot` 2 columns → 3). Dropping the table once fixed both. This repeats the existing Step 9 rule.
- **Proposed SKILL.md change (Step 9):** "When an output's schema changes between passes (type or column set), `DROP TABLE` once before the run. The Output operator does not merge schemas."

### R2-11. Application as ONE parameterised file (works headless)
- **Evidence:** `r2_attr.designer.ipynb` is one file. The job has two notebook tasks, `r2_attr_de` with `base_parameters {country: DE}` and `r2_attr_at` with `{country: AT}`. Inside the file: a python `env_cfg` operator reads `dbutils.widgets.get('country')`, sql operators `CROSS JOIN env_cfg` to filter by country and carry the window, and a final python operator writes `r2_attribution_touch_<country>`. Both runs SUCCESS; outputs PASS (204 and 134 rows).
- **Not tested:** `for_each_task` over a list of countries (I used two explicit tasks). A UDO was not tried.
- **Proposed SKILL.md change (new section, "DSS Application instance"):** "Do not copy the Designer file per instance. Make one file that reads its instance parameters from `dbutils.widgets` (through `env_config`), and run it once per instance with `notebook_task.base_parameters`. The output table name is set by a final python operator, because the Output operator's table name is static."

### R2-12. env_config with a local override (Step 6 works; local must win)
- **Evidence:** `env_cfg` merges `standard` (`attribution_window_days` 10) and `local` (14) with local winning, and returns a 1-row DataFrame. The attribution output uses 14 days (PASS). 55 of 204 DE touches have a lag above 10 days, so a standard-only read would have changed the result, so the local override is covered by the data.
- **Proposed SKILL.md change (Step 6):** "Merge standard then local (`cfg = {**standard, **local}`, local wins), emit one `env_config` row with the resolved values, and list each value's source in the readme. Consume it with `CROSS JOIN env_config` in SQL or with a formula."

### R2-13. Null-safe concatenation (partial)
- **Evidence:** `seg_label = CONCAT_WS('-', CONCAT('M', m), CONCAT('R', r))` (PASS, 4000 rows). Nulls are skipped by `CONCAT_WS`. No NULL segment occurred, so the null path is not exercised. DSS `+` with a null operand is not verified.
- **Proposed SKILL.md change (Step 4, string concatenation row):** "DSS `+` on strings with a NULL operand: verify before converting. Use `CONCAT_WS` (skips NULL) or `COALESCE(x,'')` (keeps the empty part). State which one in the readme."

### R2-14. round() half-up on negative values (covered by round 1)
- **Evidence:** refund transactions are negative and feed `amount_sum`, `avg_amount` and `spend_running_max` in `crm_rfm`, which passes in both passes. `FLOOR(x*100 + 0.5)/100` on negatives matches the reference.
- **Proposed SKILL.md change:** none. The existing Step 4 `round()` row already covers this.

### Not covered in round 2 (do not claim these)
- ColumnsSelector by pattern, mass rename, step groups (metaType GROUP), `for_each_task`, UDO, DSS seeded random. These need a separate test.
