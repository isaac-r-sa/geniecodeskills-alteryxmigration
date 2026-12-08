# Informatica + Dataiku → Lakeflow Designer skills: what changed (2026-12-08)

The two skills were stress-tested with six new, deliberately hard source workflows (three Informatica, three Dataiku), converted by following the skills as written, run in a Databricks workspace as Lakeflow Jobs, and validated row-for-row against an independent reference implementation of the source tool's semantics. Every failure was traced to a root cause, fixed, and turned into a change of the skill text, the generator or the validator.

## Results

| Test (new sample) | Source | Targets | Skill as of 2026-11 (baseline) | After the update | What broke in the baseline |
|---|---|---|---|---|---|
| `informatica…/samples/07_wf_fin_gl_month_close` | PowerCenter workflow + second workflow (cross-workflow dependency) | 13 | 12/13 | **13/13** | inner Joiner read as an anti-join (`left_unmatched` is empty on inner joins) |
| `informatica…/samples/08_wf_scm_inventory_replenishment` | PowerCenter workflow, 3-level nested worklets | 11 | 4/11 | **11/11** | dynamic lookup cache (MERGE failed), `TRUNC(number, n)`, XML whitespace, Rank ties, one cascade |
| `informatica…/samples/09_idmc_loyalty` | IDMC CDI export + taskflow | 11 | 9/11 (watermark never advanced) | **11/11**, watermark advances | Rank ties, source filter missing on a fan-out branch, no SETMAXVARIABLE write-back |
| `dataiku…/samples/06_demand_planning` | DSS project, 4 flow zones, partitions, 2 scenarios | 18 | 2/18 | **18/18** | DateParser timezone, DateDifference, ISO week, Pivot counts, maxMatches, dropped Sort, Stack origin |
| `dataiku…/samples/07_returns_fraud` | DSS project + chained reporting project, plugin | 11 | 6/11 (4 not buildable) | **11/11** | plugin and R recipe had no path, CENTILE split, DOUBLE averages at .xx5 |
| `dataiku…/samples/08_crm_campaign_analytics` | 2 DSS projects + application instantiated per country | 24 | 16/24 (2 more not built as one parameterised file) | **24/24** | positional Stack, Top N ties, dynamic Pivot + other, Fold types, unordered concat, `trunc` type |
| **Total** | | **88** | **49/88** | **88/88** | |

All 88 targets were re-validated together at the end with the updated validator (`_test_harness/validate_all_2026-12-08.txt`). A negative control (one value +0.01, one string set to NULL) is still detected. The **ten older samples** were rebuilt with the new generator and re-run: **14/14 targets** still match (job run 40190315200177).

Final job runs (fevm-daphnedemos): GL close 10668080175790 (TRUE branch) + 449565207394781 (FALSE branch) + reopen 702121978279646 · supply chain 146897040365370 + failure branch 798441134900005 + FALSE branch 371676766727582 · IDMC 875895720454064 · demand planning 1063679524608093 + forced check failure 43036101537537 · returns fraud 672716093292646 · CRM/campaign 949071576549366 + 557468670372544.

## What changed

### 1. `designer_gen.py` v2.1 (same file in the Informatica, Dataiku and Alteryx skills)
- A Filter whose `excluded_data` port is consumed is pinned to 3.0.0. Before, a Filter without `condition_model` fell back to 1.0.0, which has no excluded port, and the run failed with `KeyError '<id>.excluded_data'` (hit by 3 of 6 tests).
- Wiring to a port the upstream operator does not have, or to a node that does not exist, is a build error instead of a run-time failure.
- Aggregate 2.0.0: `columnExpr` / `group_bys` without `type` get `type: expr` when the text is not a plain column name (before: `F.col("CASE WHEN …")` → UNRESOLVED_COLUMN).
- A Filter read by plain id into a node named `*rej*`, `*err*`, `*default*` prints a CHECK line (the silent wrong-branch bug of sample 07).
- Behaviour-neutral for every spec of the six tests (45 specs rebuilt; the only diff is an explicit `type: column` on plain columns) and for the ten older samples (re-run 14/14).

### 2. Dataiku skill
- **Moved from the v1 generator (1.0.0 operators only) to the shared v2.1 generator.** This alone made recipes visual that the old skill sent to `sql` or could not convert: Group countDistinct / ordered first-last / sorted concat / custom aggregations (Aggregate 2), Distinct (Aggregate without aggregations), Stack by name (Combine 2), Split FILTER chains (Filter 3 `excluded_data`), a whole Prepare recipe as one Prepare 3 operator, plugin recipes (inline custom operator), PySpark groupBy (Aggregate).
- SKILL.md rewritten: v2 operator table with verified behaviour; new rows for Join maxMatches, non-equi CONTAINS/WITHIN_RANGE, LEFT ANTI, Pivot with counts / dynamic values, Fold types, Split CENTILE/RANDOM, Stack origin mapping, Top N ties and lastRows, fuzzy join, geo join, PostgreSQL SQL script, Python recipe with two outputs, R, plugin recipes; DateParser timezone, DateDifference elapsed days, `trunc` returns DATE, ISO week label, `split`/`join`, SQL-recipe ROUND vs formula `round()`; Step 5 rules for DOUBLE money, tie-breakers, load-bearing Sort, `_rescued_data` and CSV escape; Step 6 standard + local variables + widgets; Step 7 shared datasets, editable datasets, partitions; Step 8 flow zones, all scenario step types, triggers, scenario chains, **Dataiku Applications as one parameterised Designer file**, job spec gotchas; Step 10 normalization.

### 3. Informatica skill (SKILL.md)
- Operator table: join keys use source column names; inner joins have no unmatched output; Filter `excluded_data` must be wired explicitly; Aggregate expressions need `type: expr`, FIRST/LAST unordered → `MIN_BY/MAX_BY`; inline operator returns `{"data": df}`; Normalizer config; `_rescued_data`.
- Step 1: **new IDMC/CDI export section** (the "read it the same way as PowerCenter" sentence could not be followed); indirect file lists.
- Step 2: anti-join pattern, full outer key COALESCE, Router DEFAULT wiring, Lookup Report Error check / Return any / Return all, **dynamic lookup cache replay**, Aggregator FIRST/LAST and PERCENTILE, fan-out branches keep the source filters, Stored Procedure → UC SQL function, XML Parser whitespace + posexplode, IDMC Hierarchy Parser / Structure Parser / Hierarchy Builder / REST / dynamic field rules.
- Step 3: `TRUNC(number, n)` (Spark TRUNC is date-only), `TRUNC(date)` returns DATE, `LEAST/GREATEST`.
- Step 4: resetting counters (gaps and islands), sliding time windows as self-joins, **Rank ties marked OPEN with an empirical check**, dynamic cache within one load, JSON numbers are DOUBLE, branches keep filters.
- Step 6: parameters from widgets / `base_parameters`, worklet variables, run-control table, **SETMAXVARIABLE / in-out parameter write-back** with a forward-only MERGE (test two runs).
- Step 8: task keys `<worklet>__<task>` (dots are rejected), Pre/Post SQL, Data driven, Transaction Control, `PrevTaskStatus = FAILED` is transitive, compound Decisions, task values only from python, Event Raise/Wait inside a workflow, Command, mid-flow Email, Timer, Fail parent, concurrency/schedule, **IDMC taskflow steps table**, job spec gotchas, Decision JSON example.
- Step 10: new normalization, clean upstream runs, two-run test for incremental loads, force every Decision branch.

### 4. Validation rules (both skills, Step 10, and `_test_harness/validate.py`)
- numerics: `ROUND(CAST(CAST(x AS DOUBLE) AS DECIMAL(38,9)), 2)`: removes binary float noise (30.0049999999 vs 30.005 produced false failures in 3 tests, up to 404 rows);
- timestamps compared to the second, not the day (DATE granularity hid boundary bugs);
- `''` and NULL equal by default (`STRICT_EMPTY=1` to compare strictly).

### 5. New samples (sources, tools, specs, Designer files, jobs, LEARNINGS.md)
Informatica 07–09, Dataiku 06–08 (table above). Each `LEARNINGS.md` lists every baseline failure with evidence (error text or row diff), the fix and the exact SKILL.md change. Data and expected CSVs are regenerated by the seeded tools and are not stored.

## Still open (do not claim these)
- **Rank / Top N ties at the cutoff.** PowerCenter and IDMC: public sources contradict each other on whether a tie at N returns more than N rows; the skill now prescribes checking the last production output. DSS Top N: assumed N rows (ties arbitrary).
- **IDMC export layout** was reconstructed (no real CDI export available). Verify against a real export.
- DSS semantics assumed by the references and not confirmed on a real DSS instance: DateDifference on timestamps, maxMatches tie-break, CENTILE split definition, concat order, Top N ties.
- Not exercised: file-arrival and table-update triggers (`runs/submit` cannot carry triggers), `for_each_task`, backward Jump, Transaction Control, forced IDMC custom-error path, DSS partition builds, ColumnsSelector by pattern / mass rename (handled by expanding at conversion time).
- Multi-Row Formula, Geospatial, Guardrails, Enter Data templates are still not captured headless.
