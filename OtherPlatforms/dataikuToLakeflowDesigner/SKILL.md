---
name: dataiku-to-vdp
description: Convert Dataiku DSS flows (project exports / bundles with datasets/*.json and recipes/*.json + payload files) into Databricks Lakeflow Designer Visual Data Prep pipelines (.designer.ipynb). Maps every visual recipe (Prepare/shaker with its processors, Join incl. pre-filters/computed columns/non-equi conditions, Group, Window, Pivot, Split, Stack, Distinct, Top N, Sort, Sample/Filter, Sync, Fuzzy join, Geo join), code recipes (SQL query/script in PostgreSQL, Snowflake, Redshift, BigQuery dialects, Python/pandas, PySpark, R), plugin recipes, Dataiku Applications, shared/exposed datasets, flow zones, partitions, the DSS formula language, project variables and scenarios (triggers, checks, conditional steps, scenario chains) to Designer operators and Lakeflow Jobs. Preserves DSS output column naming (col_sum, col_distinct, {value}_{col}_{agg}), always materializes output to Unity Catalog Delta tables and validates against expected output.
---

# Skill: Convert Dataiku DSS Flows to Lakeflow Designer Visual Data Prep

## Objective

When a user provides a Dataiku DSS project export (zip or unzipped folder, a bundle, or individual recipe JSON/payload files), convert the Flow into a fully functional Lakeflow Designer (Visual Data Prep) pipeline that:

1. Reproduces the exact logic of every recipe between the selected input datasets and output datasets, including DSS-specific semantics: empty = NULL **or** `""`, Prepare steps applied in order, Group/Window/Pivot output column naming, Split default/missing routing, Stack by column name, row-order-dependent first/last/concat.
2. Always materializes every output dataset that is consumed downstream of DSS (dashboards, exports, other projects) to a Unity Catalog Delta table.
3. Is validated against expected output (Step 10). If the user has none, ask for an export of the DSS output datasets from the same input snapshot.
4. Converts **code recipes to visual operators first** (pandas → windows/aggregates, PySpark groupBy → Aggregate), and keeps `python` for what genuinely needs it.
5. Converts scenarios into Lakeflow Jobs whose checks really gate the downstream steps (Step 8).
6. Flags partitioning, ML models, webapps, reporters and anything else with no equivalent in the top-level `markdown` note. Never silently drop logic.

Companion skills: `alteryx-to-vdp` and `informatica-to-vdp` use the same operator catalog, the same generator and the same Designer file format.

---

## CRITICAL RULE: Operator Selection Priority

> ### MANDATORY PRE-CHECK: run it before every operator decision
> Check the live operator catalog first (this file was last verified **2026-12-08**). Then, in order:
> 1. Can **Prepare** express it? (a whole Prepare recipe: string/number/date processors, formulas, FindReplace with ≤ 10 values, renames, literal columns; one ordered action per processor, later actions see earlier results) → **USE PREPARE. STOP.**
> 2. Only selecting / renaming / reordering columns? → **SELECT** (`transform` 3.0.0, `mode: select`). **STOP.**
> 3. Can a **Filter** express it? (FilterOnValue / range / date, Join pre/post-filter, Split rules chained through `excluded_data`) → **USE FILTER. STOP.**
> 4. Can an **Aggregate** express it? (Group recipe incl. countDistinct, ordered first/last via `MIN_BY/MAX_BY`, sorted concat, custom SQL aggregations, Distinct, Pivot with counts/several aggregations as conditional aggregates, a PySpark groupBy) → **USE AGGREGATE. STOP.**
> 5. Can a **Join** express it? (Join recipe incl. non-equi conditions, lookups, LEFT ANTI) → **USE JOIN with `match_case: true`. STOP.**
> 6. Can **Combine** (Stack, union by name), **Unique** (Distinct keep-first), **Pivot** (Fold/unpivot), **Sort**, **Limit**, **Output** express it? → **USE THE VISUAL OPERATOR. STOP.**
> 7. Plugin recipe or a small reusable function? → **inline custom operator**. **STOP.**
>
> Only then use `sql` (Window recipe, Top N, Split CENTILE/RANDOM, fuzzy/geo joins, JSON explode, SQL recipes). Use `python` only as the last resort (pandas logic with no SQL form such as `ewm`, dynamic pivots, external libraries).

**One recipe = one or more operators.** Name operators after the recipe or step (`prep_clean`, `join_customers`, `group_sales`). A whole Prepare recipe becomes **one** `prepare` 3.0.0 operator whose actions keep the step order (sample 08: 4 Transforms + 1 Filter in the v1 conversion became 1 Prepare).

### Operator templates verified headless (generator v2.1, Dec 2026)

`designer_gen.py` (next to this file, same generator as the Informatica and Alteryx skills) emits these. The run() bodies were captured from UI-saved Designer files and every one ran as a serverless job in the test suite (samples 06–08, Dec 2026: 53 targets row-for-row; the five older samples re-ran 14/14 on this generator).

| Template @ version | Inputs → output ports | Config | Verified behaviour |
|---|---|---|---|
| `source` 3.0.0 | → `data` | `table_source: {tableName}` or `file_source` | **`file_source` (read_files) adds `_rescued_data`**: put a Select after it, or the column leaks to the Output (DELTA_METADATA_MISMATCH) |
| `prepare` 3.0.0 | `data` → `prepared_data` | `actions: [{type, id, enabled: true, …}]`: `formula{target, expression}`, `trim{columns, side}`, `text_case{columns, case: lower/upper/title}`, `fill_null{columns, with}`, `cast`, `regex_replace`, `extract`, `parse_date`, `parse_json`, `rename_columns`, `replace_value`, `multi_column_formula` | actions run in order and see earlier targets. **`fill_null` fills only NULL**: DSS "empty" (NULL or `''`) needs a `formula` `CASE WHEN c IS NULL OR c = '' THEN v ELSE c END` |
| `transform` 3.0.0 (Select) | `data` → `transformed_data` | `mode: select` + `edits: [{column, alias?}]` (keeps only those, in order) or `mode: passthrough` + edits (`checked: false` drops) | output column contract, drop `_rescued_data` |
| `filter` 3.0.0 | `data` → `filtered_data`, `excluded_data` | `condition` | Excluded = false **or NULL**. Wire it explicitly: `{"node": "<filter>", "output_port": "excluded_data"}` |
| `join` 4.0.0 | `left`, `right` → `joined_data`, `left_unmatched`, `right_unmatched` | `join_type` (inner, left, right, full; `left_anti` / `left_semi`), `cross_join: true` for a cross join, **`match_case: true`**, `conditions: [{left_input: 0, right_input: 1, join_keys: [{left, right}], join_conditions: "t1.start <= t0.d AND t1.end >= t0.d"}]`, `columns: [{edits}, {edits}]` | `match_case: false` (default) compares string keys as `UPPER(TRIM())`: DSS compares exactly. **Keeps every column of both sides** (duplicates → `right_<col>`); drop with `edits` `checked: false` or a Select. LEFT ANTI: uncheck **all** right-side columns (else UNRESOLVED_COLUMN). Keys use each input's own column names |
| `aggregate` 2.0.0 | `data` → `aggregated_data` | `group_bys: [{expr, type}]`, `aggregations: [{columnExpr: {expr, type}, fn, alias}]`; fn SUM, AVG, COUNT, COUNT_DISTINCT, MIN, MAX, MEDIAN, STDDEV, VARIANCE, PERCENTILE (`percentage`), CONCAT (`separator`), `-` (expression as is) | expressions (`CASE WHEN …`, `MIN_BY(x, k)`, `ARRAY_JOIN(…)`) need **`type: expr`** (the generator defaults non-identifiers to expr). `fn: FIRST/LAST` have **no order guarantee**: use `MIN_BY/MAX_BY`. No aggregations + group-bys = Distinct |
| `combine` 2.0.0 | `data` (variadic list) → `combined_data` | `operator: UNION`, `quantifier: ALL`, `union_by_name: true` | N inputs in one operator, **by name** (DSS Stack). Cast money to one type in every branch: DECIMAL + DOUBLE widens to DOUBLE |
| `unique` 1.0.0 | `data` → `unique_data` | `unique_by_all_columns`, `columns`, `sort_expressions` | keep first per key in the given order |
| `sort` 1.0.0 | `data` → `sorted_data` | `sort_expressions` | only before an order-sensitive operator inside the file |
| `output` 4.0.0 | `data` → `result` | `output_type: table`, `catalog`, `schema`, `table_name`, `write_mode: overwrite/append/merge`, `merge_keys` | overwrite does not merge schemas: drop the table once after a type or column-set change (also TIMESTAMP ↔ TIMESTAMP_NTZ). The table name is static |
| `sql` 1.0.0 | `data` (list) → `result` | `query` | upstream operators are temp views named by operator id |
| `python` 2.0.0 | `data` (list) → `result` | `code` (assign `result`) | `toPandas()` → compute → NaN → None → `spark.createDataFrame(rows, explicit_schema)` |
| inline custom operator | `data` → `data` | spec key `inline_udos: {name: {description, properties, code}}`, node `{"template": "inline_udo", "udo": name}` | `run(config, inputs, spark)` returns **`{"data": df}`** (plugin recipes, sample 07) |
| `pivot` 1.0.0 | `data` → `pivoted_data` | `mode` (pivot / unpivot), `pivot_column`, `value_column`, `agg_fn`, `exclude_columns`, `null_behavior`; unpivot: `unpivot_columns`, `key_column_name`, `value_column_name` | columns named after the pivot **values**; unpivot needs **one** type across the columns (mixed DECIMAL precisions fail with STACK_COLUMN_DIFF_TYPES) |
| `limit`, `ai_function` 1.0.0 | | | older captures, still verified |
| `markdown`, `group` | none | `md` / `dimensions` | notes / containers (`parent` on nodes) |

**Generator spec checks (v2.1):** a Filter whose `excluded_data` is consumed is pinned to 3.0.0 (it used to fall back to 1.0.0 and fail with `KeyError '<id>.excluded_data'`); wiring to a port that does not exist is a build error; aggregate expressions get `type: expr`. Old v1 specs (Transform `expressions`, Join `expressions`, Output without `output_type`) still build with their 1.0.0 bodies.

**Not captured yet (UI only):** Multi-Row Formula, Geospatial, Guardrails, Enter Data.

---

## Designer file format

`<pipeline>.designer.ipynb`: one cell per operator, made of a triple-quoted YAML header (`id`, `template`, `templateVersion`, `name`, `position`, `description`, `config`, `input`), the generated `run()` body, and `ctx` wiring (`ctx["<id>.<port>"]`). Notes are markdown cells with a `---` YAML block. **Double-quote YAML scalars** containing `:`, `#`, `{`, `}`, `[`, `]`, `,`. DSS formulas and `${variables}` break unquoted YAML. A header that fails to parse is silently dropped.

**Generator:** `designer_gen.py` + `designer_templates.json` build a valid Designer file from a JSON spec, handling quoting, layout, verified bodies and wiring:

```bash
python3 designer_gen.py spec.json CUSTOMER_360.designer.ipynb
databricks workspace import /Users/<me>/migrations/CUSTOMER_360.designer.ipynb --file CUSTOMER_360.designer.ipynb --format AUTO
```

Spec: `{"name", "readme", "nodes": [{"id", "template", "version"?, "desc", "config", "inputs": ["node_id" | {"node", "output_port"}], "parent"?}], "inline_udos"?}`. See the docstring and `samples/06_*/designer/specs/`. The import lands as a `DESIGNER_FILE`, opens in the editor, and runs headless as a job `notebook_task`.

---

## Step 1: Read the export

| Path | Content | Use |
|---|---|---|
| `params.json` | project key, name, **flow zones** | pipeline name; zone → one Designer file (or a `group`) |
| `variables.json` (or `project-variables` in the UI) | `standard` + `local` variables | `env_config` (Step 6); **local overrides standard** |
| `datasets/<name>.json` | `type` (PostgreSQL, Snowflake, Filesystem, S3, Azure Blob, UploadedFiles, Inline/Editable), `params.connection/table/path`, `schema.columns`, `managed`, `partitioning`, `projectKey` of shared datasets | sources, outputs, partitions (Step 7) |
| `recipes/<name>.json` | `type`, `inputs.<role>.items[].ref` (`PROJECT.dataset` = a **shared dataset** from another project), `outputs`, `params` | graph edges + recipe type |
| `recipes/<name>.shaker` | Prepare: ordered `steps[]` (`type`, `params`, `disabled`, `metaType: GROUP` for step groups, `appliesTo: PATTERN` for mass actions) | one Prepare |
| `recipes/<name>.join` | `virtualInputs` (pre-filters, computed columns), `joins` (type, `on` conditions incl. `GT/LTE/WITHIN_RANGE/CONTAINS`, `maxMatches`), `selectedColumns` (aliases, prefixes), `computedColumns`, `postFilter` | Filter + Join + Prepare |
| `recipes/<name>.grouping` | `keys`, `values[]` with flags (sum, avg, min, max, count, countDistinct, first, last, concat, concatDistinct, stddev…; `orderColumn`), `globalCount`, `customAggregates`, pre/post filters, computed columns | Aggregate |
| `recipes/<name>.window` | `windows[]` (partitioning, orders, frame: rows `limitPreceding/Following` or **value range**, rowNumber/rank/denseRank), `values[]` (sum, avg, lag, lead, lagDiff…) | SQL window |
| `recipes/<name>.pivot` | `explicitIdentifiers` (row keys), `keyColumns`, `valueColumns`, `explicitValues` or "most frequent N", `computeCount`, `otherColumnsAggregation` | Aggregate / Pivot / python |
| `recipes/<name>.split` | `mode` (VALUES, FILTER rules, RANDOM, CENTILE), `values[]→outputIndex`, `defaultOutputIndex`, `missingValueOutputIndex` | Filter chain |
| `recipes/<name>.vstack` | `mode` (UNION / INTERSECT / CUSTOM column selection), `addOriginColumn`, `originColumnName`, **`originColumnMapping`** | Prepare per input + Combine |
| `recipes/<name>.topn` / `.distinct` / `.sort` / `.sampling` / `.fuzzyjoin` / `.geojoin` | Top N (keys, orders, firstRows/lastRows, row number column), Distinct, Sort, Sample/Filter, fuzzy/geo joins | see Step 2 |
| `recipes/<name>.sql` / `.py` / `.R` / `.scala` | code recipes (DSS expands `${var}` in SQL before execution) | SQL operator / visual rewrite / python |
| plugin recipes (`type: CustomCode_<plugin>`), `plugins/<id>/` | custom recipe code + params | inline custom operator |
| `apps/` / application-as-recipe (`type: App_<id>`) | a reusable sub-flow instantiated with parameters | one parameterised Designer file (Step 8) |
| `scenarios/<id>.json` | triggers (temporal, dataset change, SQL, custom), steps (build, checks, SQL, Python, set variables, run scenario), `runConditionType`, reporters | Lakeflow Jobs (Step 8) |

Procedure:
1. Build the Flow graph from recipe inputs/outputs. Pick the target outputs (datasets read by dashboards, exports or other projects) and walk back to the source datasets.
2. Skip `disabled: true` Prepare steps, expand step groups (`metaType: GROUP`) in order, and expand `appliesTo: PATTERN` mass actions against the schema known at conversion time (say in the note that new matching columns are not picked up).
3. Note each dataset's connection. **Managed** intermediate datasets don't need their own UC table unless something outside the flow reads them.
4. Read the project variables and every `${...}` in recipes; resolve each to an `env_config` column or a job parameter and list the resolution in the readme.
5. Note every **Sort** recipe upstream of Group / Window / Top N: its keys are load-bearing for first/last/concat/lag (Step 5.12).

---

## Step 2: Recipe → operator mapping

| DSS recipe | Designer | Notes |
|---|---|---|
| **Sync** | `source` → Prepare `cast` → `output` | type casts to the target schema |
| **Prepare** (shaker) | **one** `prepare` (+ `filter` for row-removing steps) | Step 3 maps each processor |
| **Join**: pre-filter per input | `filter` before the join | |
| Join INNER / LEFT / RIGHT / OUTER | `join` inner / left / right / full, `match_case: true` | multi-way joins are chained in the order of `joins[]`; `table1` = left; FULL: COALESCE the keys of both sides |
| Join CROSS | `join` `cross_join: true` (v1 spelling `join_type: cross`) | e.g. the 1-row `env_config` |
| Join LEFT ANTI | `join` `join_type: left_anti`, all right columns unchecked | or LEFT + Filter `right_<key> IS NULL` |
| Join non-equi (`GT`, `LTE`, `WITHIN_RANGE`, `CONTAINS`) | `join_conditions` on `t0`/`t1`: `WITHIN_RANGE` → `t0.d BETWEEN t1.start AND t1.end` (CAST both sides); `CONTAINS` → `INSTR(LOWER(t0.a), LOWER(t1.b)) > 0` | |
| Join **`maxMatches: 1`** | join, then `sql` `QUALIFY ROW_NUMBER() OVER (PARTITION BY <left row key> ORDER BY <explicit tie-break>) = 1` (or `unique`) | **not** enforced by the join: overlapping promo windows added 3 rows in sample 06. DSS does not export its tie-break: ask, or state the assumption |
| Join `selectedColumns` (+ `alias`, prefix) and `computedColumns` | `join` `columns.edits` (aliases, drops) + `prepare` after the join | computed columns may use unselected columns: keep them through the join, drop them in a final Select. A chain of 5 joins with such columns works (sample 08) |
| Join `postFilter` | `filter` after the join | |
| **Group**: sum/avg/min/max/count/stddev/variance | `aggregate` | DSS aliases: `col_sum`, `col_avg`, `col_min`, `col_max`, `col_count`, `col_stddev`, `col_var` |
| Group **countDistinct** | `aggregate` `COUNT_DISTINCT` → `col_distinct` | |
| Group **first / last** (with or without `orderColumn`) | `aggregate` `MIN_BY(c, STRUCT(<order cols>))` / `MAX_BY(…)` (`type: expr`) → `col_first` / `col_last` | DSS takes the row order of the input (often a Sort recipe upstream): put those keys in the STRUCT, with a unique tie-breaker |
| Group **concat** / concatDistinct | `aggregate` `ARRAY_JOIN(TRANSFORM(SORT_ARRAY(COLLECT_LIST(STRUCT(<order cols>, c))), x -> x.c), '<sep>')` / `ARRAY_JOIN(SORT_ARRAY(COLLECT_SET(c)), '<sep>')` | an unordered `COLLECT_LIST` is non-deterministic |
| Group `globalCount` | `COUNT` on a non-null key → `count` | |
| Group custom aggregations (SQL expression) | `aggregate` `fn: "-"` with the expression (`type: expr`) | |
| Group pre/post filter, computed columns | `filter` / `prepare` around the aggregate | |
| **Distinct** | `aggregate` with every key as group-by and no aggregations (+ `COUNT` → `count` when "count duplicates") | |
| **Window** | `sql` | `ROW_NUMBER()` / `RANK()` / `DENSE_RANK()`; `NTILE`, `PERCENT_RANK`, `CUME_DIST` too. Ordered without limits = `ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW`; `limitPreceding n / limitFollowing m` = `ROWS BETWEEN n PRECEDING AND m FOLLOWING`; **frame by value range** = `RANGE BETWEEN INTERVAL 30 DAYS PRECEDING AND CURRENT ROW` on a DATE order (works natively); `LAG(c, n)` → `c_lag{n}`; `lagDiff` → `c_lagdiff{n}`. **Every ORDER BY needs a unique tie-breaker** |
| **Pivot** (explicit values, one aggregation) | `pivot` + Select rename to `{value}_{col}_{agg}` | |
| Pivot with **computeCount / several aggregations / several value columns** | **one `aggregate`** with one conditional aggregate per (value, agg): `SUM(CASE WHEN k = 'v' THEN x END)` → `v_x_sum`, `COUNT(CASE WHEN k = 'v' THEN 1 END)` → `v_count` | the v1 `pivot` cannot add counts |
| Pivot with **dynamic values** ("most frequent N") + `otherColumnsAggregation` | `python`: derive the top N values at run time, map the rest to `OTHER`, pivot, rename | `explicitValues` absent = the column set depends on the data |
| **Fold** / FoldMultipleColumns | `pivot` `mode: unpivot` (or `sql` `stack()`) | CAST the folded columns to one type first |
| **Split** VALUES | one `filter` per value; default = `c IS NULL OR c NOT IN (...)` (respect `missingValueOutputIndex`) | `dropOutputIndex` = dropped rows |
| Split **FILTER rules** (first match wins) | chain `filter` 3.0.0: rule k+1 reads `{"node": rule_k, "output_port": "excluded_data"}`; default = `excluded_data` of the last rule | exactly DSS first-match, no `NOT COALESCE` expressions needed (samples 06, 08) |
| Split RANDOM (seeded) / Sample random | `filter` `pmod(xxhash64(<key>), 100) < p` (or `crc32`) | the DSS seed cannot be reproduced: validate counts and shares only, say so |
| Split **CENTILE** | `sql` threshold (`PERCENTILE`/nearest rank) + `filter` | check the DSS centile definition on one real output |
| **Stack** (UNION / column mapping) | `prepare` per input adding the origin literal → **one `combine` 2.0.0** (`union_by_name: true`, `quantifier: ALL`) | origin value = **`originColumnMapping`** value, not the dataset name; columns missing in an input become NULL; cast money to one type per branch |
| **Top N** firstRows | `sql` `ROW_NUMBER() OVER (PARTITION BY keys ORDER BY …, <tie-break>) <= N` | DSS Top N returns N rows; ties are arbitrary: add a tie-breaker. Keep ties (`RANK() <= N`) only if the user confirms that DSS output had more than N rows |
| Top N lastRows | `ROW_NUMBER()` over the reversed order; the row number column is relative to the returned rows | |
| **Sort** | drop it, but carry its keys into the downstream first/last/concat/lag (Step 5.12) | Delta tables are unordered |
| **Sample / Filter** | `filter` + `limit` (first N after a sort) | random → hash filter |
| **Fuzzy join** | `sql`: normalize exactly like the recipe (case, accents via `TRANSLATE`, punctuation via `REGEXP_REPLACE`), `LEVENSHTEIN(a, b) / GREATEST(LENGTH(a), LENGTH(b))` ≤ threshold, `ROW_NUMBER` best match with a tie-break | low cardinality only; validated in sample 07 (151 matches) |
| **Geo join** / distance processor | `sql`: haversine `2 * 6371 * ASIN(SQRT(POW(SIN(RADIANS(lat2-lat1)/2),2) + COS(RADIANS(lat1))*COS(RADIANS(lat2))*POW(SIN(RADIANS(lon2-lon1)/2),2)))`, or `ST_` functions | compute flags from the unrounded distance |
| **SQL query recipe** | `sql` | rewrite the dialect (Step 5.7); `${var}` → `env_config` |
| **SQL script recipe** | `sql` operators (temp tables → upstream operators), DDL → job SQL task | PostgreSQL: `generate_series` → `explode(sequence(...))`, `DISTINCT ON` → `ROW_NUMBER() = 1`, `FILTER (WHERE …)` → `CASE` inside the aggregate, `::date` → `CAST`, `ILIKE` works |
| **Python (pandas) recipe** | rewrite visually first (sort+shift → `LAG`, cumsum → `SUM OVER`, groupby.agg → `aggregate`, merge → `join`, `merge_asof` → join + `ROW_NUMBER`, `np.where` → CASE); else `python` with `inputs["data"][i]` | `ewm`, complex rolling → `python` (sample 06); NaN → None and an explicit schema |
| Python recipe with **several outputs** (`dataiku.Dataset(...).write_with_schema` ×2) | one branch per output (filters / sql), each with its own `output` | |
| **PySpark recipe** | groupBy/agg/select/filter only → `aggregate`/`prepare`/`filter`; real logic → `python` | replace `dkuspark` reads/writes |
| **R recipe** | simple rules → visual (e.g. `DATE_TRUNC` + `COUNT_DISTINCT`, sample 07); otherwise MANUAL / `python` rewrite | |
| Scala / Shell recipes | MANUAL (`python` rewrite or a job task) | |
| **Plugin recipe** | inline custom operator with the plugin's code; recipe params → operator `properties` | returns `{"data": df}` |
| Prediction/clustering train & score, Evaluate | MANUAL: MLflow model + `ai_query` / UC function | |
| Export / Download / Push to editable / Upload | MANUAL: Volume + `read_files`, or Output `file` | |
| Editable / inline dataset | a UC table (load it once), or a literal table in Prepare when tiny | |

---

## Step 3: Prepare processors → Prepare actions

| DSS processor | Designer | Notes |
|---|---|---|
| `ColumnRenamer` / mass rename | `rename_columns` action or Select aliases | expand `PATTERN` at conversion time |
| `ColumnsSelector` keep / remove (`appliesTo: PATTERN`) | final Select | expand the regex against the known schema |
| `StringTransformer` TRIM / TO_LOWER / TO_UPPER / TO_TITLE / CAPITALIZE / NORMALIZE_WHITESPACE | `trim` / `text_case` / formula `CONCAT(UPPER(LEFT(c,1)), SUBSTR(c,2))` / `REGEXP_REPLACE(TRIM(c), '\\s+', ' ')` | |
| `FillEmptyWithValue` | formula `CASE WHEN c IS NULL OR c = '' THEN v ELSE c END`; numeric: `COALESCE(c, v)` | **DSS "empty" = NULL or `''`**; `fill_null` only covers NULL |
| `RemoveRowsOnEmpty` | `filter c IS NOT NULL AND c <> ''` | |
| `FilterOnValue` KEEP_ROW / REMOVE_ROW / CLEAR_CELL | `filter c IN (...)` / `filter c IS NULL OR c NOT IN (...)` / formula `CASE WHEN c IN (...) THEN NULL ELSE c END` | `matchingMode` SUBSTRING → `LIKE '%v%'`, PATTERN → `RLIKE`; `normalizationMode` LOWERCASE → compare `LOWER()` |
| `FilterOnNumericalRange` / `FilterOnDate` | `filter c BETWEEN a AND b` | REMOVE_ROW inverts, NULLs kept |
| `FlagOnValue` | formula `CASE WHEN c IN (...) THEN 1 ELSE 0 END` | |
| `FindReplace` | formula `CASE c WHEN 'from' THEN 'to' … ELSE c END`; > 10 pairs → `join` to a mapping table (TRIM/LOWER the key like the processor) | SUBSTRING matching → nested `REPLACE` |
| `RegexpExtractor` | formula `NULLIF(REGEXP_EXTRACT(c, pattern, n), '')` | one column per group |
| `ColumnSplitter` | formula `ELEMENT_AT(SPLIT(c, sep), i)` | split to rows / `ArrayFold` → `sql` `POSEXPLODE` |
| `DateParser` (formats list, `timezone`) | local strings: `COALESCE(CAST(TRY_TO_TIMESTAMP(c, f1) AS TIMESTAMP_NTZ), CAST(TRY_TO_TIMESTAMP(c, f2) AS TIMESTAMP_NTZ))`; strings with a zone (`Z`, `+01:00`): `CONVERT_TIMEZONE('UTC', '<timezone>', CAST(TRY_TO_TIMESTAMP(c, "yyyy-MM-dd'T'HH:mm:ssXXX") AS TIMESTAMP_NTZ))` | DSS tries the formats in order. **Never `TRY_TO_TIMESTAMP` alone**: it returns a session-zone instant and moves late-evening rows to another day (sample 06: 1,276 rows). `try_to_timestamp_ntz` does not exist: use the CAST form. Cast to DATE when the target is a date |
| `DateFormatter` | `DATE_FORMAT(c, fmt)` | |
| `DateComponentsExtractor` | `YEAR(c)`, `MONTH(c)`, … ; ISO day of week `WEEKDAY(c) + 1` | |
| `DateDifference` | DATE columns: `DATEDIFF(b, a)`; timestamps in DAYS: `CAST(TIMESTAMPDIFF(SECOND, a, b) / 86400 AS INT)` (elapsed days) | verify with one midnight-crossing row on real DSS output |
| `RoundProcessor` (ROUND/FLOOR/CEIL, places) | `ROUND(c, n)` / `FLOOR` / `CEIL` | |
| `NumericalCombinator` | `a + b`, `a * b`, … | |
| `Binner` | `CASE WHEN c < b1 THEN … END` | |
| `Coalesce` | `COALESCE(...)` | |
| `CreateColumnWithGREL` (Formula) | Step 4 translation | |
| `Fold` / `FoldMultipleColumns` | `pivot` `mode: unpivot` | one type across columns |
| `Unfold` (dummy columns) | formula `CASE WHEN c = 'v' THEN 1 ELSE 0 END` per value (or Aggregate COUNT) | column names `c_v` |
| `JSONFlattener` | `from_json(c, '<struct schema>')` + field access, or `get_json_object` | read the CSV with `escape => '"'` when JSON sits in a quoted field |
| `ArrayFold` / split to rows | `sql` `POSEXPLODE` | add a position to keep later ordering unique |
| `GeoPointCreator` / distance | formula / `sql` haversine (Step 2) | |
| `GeoIP`, `UserAgent`, `CurrencyConverter`, `Translator` | MANUAL, or emulate with a lookup table / `ai_function`; say so | |
| Python processor (`CustomPython`) | rewrite as an expression; else inline custom operator / `python` | |

---

## Step 4: DSS formula language → Databricks SQL

| DSS formula | Databricks SQL | Watch out |
|---|---|---|
| `a + " " + b` (strings) | `COALESCE(a,'') \|\| ' ' \|\| COALESCE(b,'')` | DSS concatenates empty for null; `CONCAT_WS` skips the separator too: pick one, state it |
| `if(cond, a, b)` | `CASE WHEN cond THEN a ELSE b END` | |
| `==`, `!=`, `&&`, `\|\|`, `!` | `=`, `<>`, `AND`, `OR`, `NOT` | |
| `isBlank(x)` / `isNull(x)` / `isNotBlank(x)` | `x IS NULL OR TRIM(x) = ''` / `x IS NULL` / negation | |
| `coalesce(a, b)` | `COALESCE(a, b)` | |
| `round(x)` | `FLOOR(x + 0.5)` | **no digits argument**; `round(x*100)/100` = `FLOOR(x*100 + 0.5)/100` (Java `Math.round`, half up towards +∞, also for negatives). A **SQL recipe's** `ROUND` keeps its dialect semantics (half away from zero): translate it to Spark `ROUND` on DECIMAL, not to FLOOR |
| `floor`, `ceil`, `abs`, `pow`, `sqrt`, `log`, `exp` | same | |
| `toString(x)` / `toNumber(x)` / `toInt` | `CAST(x AS STRING)` / `TRY_CAST(x AS DOUBLE)` / `TRY_CAST(x AS INT)` | |
| `substring(s, from, to)` | `SUBSTRING(s, from + 1, to - from)` | **0-based, end-exclusive** in DSS |
| `length`, `trim`, `toLowercase`, `toUppercase`, `replace(s, a, b)` | `LENGTH`, `TRIM`, `LOWER`, `UPPER`, `REPLACE` | |
| `split(s, sep)` / `join(arr, sep)` | `SPLIT(s, sep)` (regex!) / `ARRAY_JOIN(arr, sep)` | escape regex characters in `sep` |
| `startsWith`, `endsWith`, `contains` | `STARTSWITH`, `ENDSWITH`, `CONTAINS` / `LIKE` | |
| `asDate(s)` / `parseDate(s, fmt)` | `CAST(s AS DATE)` / `TRY_TO_TIMESTAMP(s, fmt)` (zone rules as DateParser) | |
| `datePart(d, "month")` | `MONTH(d)` (`year`, `day`, `dayofweek`, `hours`…) | DSS dayofweek is ISO (Mon = 1): `WEEKDAY(d) + 1` |
| `diff(d1, d2, "days")` | `DATEDIFF(d1, d2)` (dates) | sign = d1 − d2; timestamps/other units → `TIMESTAMPDIFF` |
| `inc(d, n, "days")` | `DATE_ADD(d, n)` | months: `ADD_MONTHS` |
| `trunc(d, "month")` | `TRUNC(d, 'MM')` (returns DATE) | `DATE_TRUNC('MONTH', d)` returns a TIMESTAMP: cast it when the DSS column is a date |
| `now()` | `CURRENT_TIMESTAMP()` | |
| ISO week label (`yyyy-'W'ww` of a weekly partition) | `CONCAT(YEAR(DATE_ADD(monday, 3)), '-W', LPAD(WEEKOFYEAR(monday), 2, '0'))` | `YEAR(monday)` is wrong around New Year (191 rows in sample 06) |
| `${variable}` | column from `env_config` (Step 6) | |
| `val("col with space")` / `numval` / `strval` | `` `col with space` `` | |

---

## Step 5: Semantics that silently break conversions

1. **Empty = NULL or `""`.** DSS storage blurs them, and FillEmpty / RemoveRowsOnEmpty / isBlank catch both. Test `IS NULL OR = ''` (after TRIM when an earlier step trimmed).
2. **Prepare is sequential.** A Prepare 3.0.0 action sees the result of every earlier action, exactly like DSS.
3. **Output column naming** is part of the contract: Group → `col_sum`, `col_avg`, `col_distinct`, `col_first`, `col_last`, `col_concat`, `count`; Window → `row_number`, `rank`, `col_sum` (running), `col_lag1`, `col_lagdiff1`; Pivot → `{value}_{col}_{agg}` / `{value}_count`.
4. **Stack unions by name.** Combine 2.0.0 with `union_by_name: true` does the same; the v1 `combine` unions by position and defaults to DISTINCT (580 rows swapped in sample 08's v1 conversion).
5. **Window frames.** An ordered window without limits is a running frame (unbounded preceding → current row). Without ordering it covers the whole partition.
6. **Split** routes each row to exactly one output (first matching rule). Default and missing-value outputs need explicit conditions.
7. **SQL recipes run in the source engine's dialect.** PostgreSQL: `::numeric` → `CAST(... AS DECIMAL(p,s))`, `generate_series`, `DISTINCT ON`, `FILTER (WHERE)` (Step 2). Snowflake: `IFF` works, `QUALIFY` works, `::number(12,2)` → `CAST(x AS DECIMAL(12,2))`, `DATEADD(day, n, d)` returns a TIMESTAMP (cast to DATE), `GENERATOR`/`seq4()` → `EXPLODE(SEQUENCE(...))`. Redshift/BigQuery: `ROUND` = half away from zero (Spark `ROUND` on DECIMAL). `NOW()` → `CURRENT_TIMESTAMP()`, quoted `"schema"."table"` → UC names. **Keep exact decimals.**
8. **Money and distances in DOUBLE.** `SUM`/`AVG` over DOUBLE flips 2-decimal rounding at `.xx5`: CAST to `DECIMAL(p,s)` before Group and Window aggregates (sample 07: 3 rows), and in every Stack branch.
9. **Python recipes on pandas**: `sort_values` + `groupby().shift()` + `cumsum()` = `LAG` + running `SUM`; `groupby().agg()` = `aggregate`. Validate that the sort keys are deterministic (tie-breakers).
10. **Top N, first/last, NTILE, LAG ties**: DSS row numbers among ties follow the input order. Add a unique tie-breaker (e.g. `event_ts * 100 + item_no` after an explode) and mention it.
11. **Dates** are timestamps in UTC in DSS. Parsed zone-aware strings must be converted to the recipe's timezone (Step 3 DateParser); cast to `DATE` when a dataset column is a date.
12. **A Sort recipe feeding first/last/concat/lag is load-bearing.** Dropping it without moving its keys into `MIN_BY/MAX_BY/SORT_ARRAY/ORDER BY` changes values silently (sample 06).
13. **`maxMatches: 1`** is not a join property in Databricks: dedupe explicitly (Step 2).
14. **`read_files` adds `_rescued_data`** and uses backslash as the default CSV escape (RFC-4180 doubled quotes inside JSON fields give NULL `from_json`: a whole branch went silently empty in sample 07). Use `escape => '"'`.

## Step 6: Project variables, application parameters

Standard and local variables become one `env_config` `python` operator that returns a 1-row DataFrame. **Local overrides standard** (in sample 08, 55 of 204 rows depended on the local value):

```python
standard = {"as_of_date": "2026-11-30", "attribution_window_days": 10}   # variables.json standard
local = {"attribution_window_days": 14}                                    # variables.json local
cfg = {**standard, **local}
try:                                                                        # job / application parameters win
    cfg["country"] = dbutils.widgets.get("country")
except Exception:
    cfg["country"] = "DE"
result = spark.createDataFrame([tuple(cfg.values())], list(cfg))
```

Consume it with `CROSS JOIN env_config` in `sql`, or a `join` (`cross_join: true`) + Prepare. Pass run-time values with `notebook_task.base_parameters` (or `{{job.parameters.x}}` in a created job). Scenario-level variable overrides become job parameters; global instance variables become job parameters or a config table.

## Step 7: Datasets, shared datasets, partitions

- SQL connections (PostgreSQL, Snowflake, Oracle, SQL Server, BigQuery, Redshift): the migrated UC table, or a Lakehouse Federation foreign catalog.
- Filesystem / S3 / ADLS / GCS / uploaded files: UC Volume or external location + `file_source`, then a Select that drops `_rescued_data`.
- **Shared / exposed datasets** (`OTHERPROJECT.dataset`): the UC table written by the other project's pipeline (same catalog, or cross-catalog / Delta Sharing). The DSS "dataset change" dependency becomes a job trigger (Step 8).
- **Editable datasets**: a UC table loaded once (and maintained by the business in a Databricks App / Lakebase writeback if they edit it regularly).
- **Partitioned datasets** (`partitioning.dimensions`, time dimension `day`/`week`): Designer has no partition build. Convert to a normal column + full build, or a job parameter (`partition_id`) that the first Filter / `sql` uses; a dependency function such as "time range: last 28 days" becomes a date-range filter relative to that parameter. State which in the note.
- Managed outputs: UC tables (`output`), named after the DSS dataset. Intermediates stay as operators unless something reads them.

## Step 8: Flow zones, scenarios, applications → Lakeflow Jobs

**Flow zones**: one Designer file per zone (zone outputs = UC tables), one job task per file, `depends_on` = the zone graph. Task keys allow only letters, digits, `-` and `_`.

| DSS | Databricks | Verified (samples 06–08) |
|---|---|---|
| Scenario time trigger | job `schedule` (cron + timezone) | set with `jobs create` |
| **Trigger on dataset change** (incl. a shared dataset of another project) | `trigger.table_update` on the UC table(s) | set with `jobs create`, not in `runs/submit` |
| SQL trigger / custom Python trigger | first task evaluates the condition and sets a task value → `condition_task` | |
| Build step (recursive / forced, partitions) | notebook task per Designer file; partitions → `base_parameters` | yes |
| **Run checks** step (metrics + checks) | `sql_task` (SQL file) with `assert_true(cond, 'msg')` per ERROR check; custom Python check → notebook that raises; downstream `depends_on` the checks | yes: a forced failure blocked publish and ran quarantine |
| Check level WARNING vs ERROR | ERROR = the task fails; WARNING = a notebook that sets `taskValues` (`status = "WARNING"`) and does not raise; "run if previous step succeeded with warnings" → `condition_task` on that value | yes |
| **Set project variables** (from SQL / Python step) | python task `dbutils.jobs.taskValues.set(key, value)`; consumers read `{{tasks.<t>.values.<key>}}` (condition) or `base_parameters` | yes (a `sql_task` cannot set task values) |
| Conditional step (`runConditionType`: if previous failed / always / if variable) | `run_if: AT_LEAST_ONE_FAILED` / `ALL_DONE` / `condition_task` + `depends_on: [{task_key, outcome: "true"}]` | yes |
| Execute SQL step (e.g. quarantine on failure) | `sql_task` with the right `run_if` | yes |
| **Run another scenario** / scenario chain across projects | `run_job_task` to the other project's job (`job_id`) | yes |
| Reporters (mail, Slack, Teams, webhook) | job `email_notifications` / `webhook_notifications` | |
| **Dataiku Application / application-as-recipe** (instantiated N times) | **one** Designer file that reads its parameters from `dbutils.widgets` (through `env_config`) + one notebook task per instance with `base_parameters` (or one `for_each_task` over the instance list) | yes with two tasks (`for_each_task` not tested). A static Output table name cannot vary: write the per-instance table from a final `python` operator, or one table with an instance column |
| Webapps, dashboards, insights | MANUAL (AI/BI dashboard, Databricks App) | |

**Job spec gotchas:** `sql_task` needs a workspace SQL **file** (`sql_task.file.path`; inline query text is rejected). Import it as a FILE: `.sql` extension, no `-- Databricks notebook source` header, check `workspace get-status`. Notebook paths must match what `workspace list` shows. `runs/submit` (one-off test runs) has no `parameters`, `trigger`, `schedule`: test with `base_parameters`, then `jobs create`.

## Step 9: Output (always)

Every consumed DSS output dataset becomes an `output` 4.0.0 writing a UC Delta table. A final Select sets the column names and types the consumers expect (and drops `_rescued_data` and helper columns). After a type or column-set change, drop the existing table once (the Output does not merge schemas; also TIMESTAMP ↔ TIMESTAMP_NTZ after a timezone fix).

## Step 10: Validation (required)

1. Expected output: export the DSS output datasets (CSV) from the same input snapshot, or compute a reference independently.
2. Compare **as sets** in both directions:

```sql
WITH a AS (SELECT <cols normalized> FROM cat.sch.actual),
     e AS (SELECT <cols normalized> FROM read_files('/Volumes/.../expected.csv', format => 'csv', header => true))
SELECT (SELECT COUNT(*) FROM a) AS actual_rows, (SELECT COUNT(*) FROM e) AS expected_rows,
       (SELECT COUNT(*) FROM (SELECT * FROM a EXCEPT ALL SELECT * FROM e)) AS only_in_actual,
       (SELECT COUNT(*) FROM (SELECT * FROM e EXCEPT ALL SELECT * FROM a)) AS only_in_expected
```

   Normalize: numerics `ROUND(CAST(CAST(x AS DOUBLE) AS DECIMAL(38,9)), 2)` (the DECIMAL step removes binary float noise such as 30.0049999999 vs 30.005 that otherwise shows up as false diffs at `.xx5`; a real 0.01 difference still fails); timestamps `DATE_FORMAT(x, 'yyyy-MM-dd HH:mm:ss')` (to the second, not the day); dates `CAST(x AS DATE)`; strings `COALESCE(NULLIF(CAST(x AS STRING), ''), '<null>')` (DSS empty = NULL or `''`). Exclude `_rescued_data`.
3. Report per output and iterate until both differences are 0. Random splits/samples: validate counts and shares only.
4. Validate after a clean run of the upstream zones, and force each scenario branch (check failure, conditional build) once.

## Step 11: Layout

x = dependency depth (≈ 300 px), parallel branches on y (≈ 155 px). The `readme` note goes top-left, with: the project key, a recipe → operator table, variables and their resolution, and MANUAL items (partitions, triggers, reporters, ML, webapps). `designer_gen.py` does the layout.

---

## Samples (all executed in a workspace and validated row-for-row)

| Sample | Project | Patterns | Designer operators | Result |
|---|---|---|---|---|
| `01_simple_customer_prep` | CUSTOMER_PREP | Prepare: TRIM, case, FillEmpty, DateParser (2 formats), 2 formulas, FilterOnValue, ColumnsSelector, Renamer | 6 | 315/315 rows match |
| `02_medium_sales_by_country_channel` | SALES_BY_COUNTRY_CHANNEL | 3-way Join (pre-filter, INNER + LEFT, computed column), Prepare, Group (globalCount, countDistinct, sum/avg/max) with DSS names | 10 | 15/15 |
| `03_medium_order_channel_split` | ORDER_CHANNEL_SPLIT | Prepare formulas (datePart), **Split by value with default + missing**, **Stack with origin column** | 11 | 1,906 + 339 |
| `04_complex_customer_order_behaviour` | CUSTOMER_ORDER_BEHAVIOUR | Join + SQL computed column, Group, **Window** (row number, running sum, lagDiff days), Group, **Pivot** naming, Join, Prepare (GREL `round`), **Top N** | 17 | 397 + 10 |
| `05_very_complex_customer_360` | CUSTOMER_360 | **project variables**, **PostgreSQL SQL recipe** (numeric → DECIMAL), **pandas sessionization recipe → SQL windows**, Group, Pivot count, Prepare (FindReplace, REMOVE_ROW), 3 × LEFT join, cross join to variables, Prepare formulas, Window rank, **scenario → job** | 24 | 380/380 |
| `06_demand_planning` (Dec 2026) | DEMAND_PLANNING: 4 flow zones, shared dataset from MASTERDATA, editable dataset, daily/weekly **partitions**, 2 scenarios (checks gate, set variables from SQL, run-if-failed, reporters, dataset-change trigger) | Prepare step groups + disabled steps, FindReplace > 10, DateParser with **timezone**, DateDifference, Fold/Unfold, **Window** (lag 1/2/52, lead, rolling frame, rank, lagDiff), **Pivot with counts**, Group first/last/concat/percentile, Join non-equi + **maxMatches 1** + LEFT ANTI, Split FILTER + RANDOM, Stack mapping, Top N, Distinct, Sample, **pandas ewm**, **PySpark**, **Snowflake SQL** | 80 in 3 files + job | v1 skill 2/18 → **18/18** |
| `07_returns_fraud` (Dec 2026) | RETURNS_FRAUD + FRAUD_REPORTING: scenario chain across projects, dataset-change + SQL triggers, Python step setting a variable, WARNING vs ERROR checks | **Fuzzy join**, **Geo join**, JSONFlattener, ArrayFold, Unfold, UserAgent/GeoIP (emulated), custom Python processor, mass actions, Group first/last/concat distinct/custom SQL, Window by **value range**, Split by values + **CENTILE**, Stack of 4 (union of schemas), 4-input Join with CONTAINS/WITHIN_RANGE, Top N lastRows, **PySpark**, **R**, **PostgreSQL SQL script**, Python recipe with 2 outputs, **plugin recipe** | 74 + job + chained job | v1 skill 6/11 (4 not buildable) → **11/11** |
| `08_crm_campaign_analytics` (Dec 2026) | CRM_CORE + CAMPAIGN_ANALYTICS: exposed datasets, **Dataiku Application** instantiated per country, standard + local variables, conditional build | RFM (NTILE, dense rank), Group countDistinct, 5-way Join with computed columns, LEFT ANTI control group, cross join to variables, last-touch + linear attribution (non-equi join + window), **uplift ratio-of-sums**, Stack by name, Split FILTER overlap, Top N ties, samples, **dynamic Pivot + other**, Fold, ordered concat, `trunc`/`inc`/`diff`, pandas `merge_asof`, Redshift SQL | 65 + 5 files, one parameterised application file | v1 skill 16/24 (2 more not built as one parameterised file) → **24/24** |

`gen_test_samples.py` regenerates the five older DSS project exports. Samples 06–08 hold the project export (`source/`), `tools/` (data generator, an independent expected-output generator with DSS semantics, build, job, validation), specs, the Designer files, the job JSON and `LEARNINGS.md` (every baseline failure with evidence and fix). Data and expected CSVs are regenerated by the tools (seeded), not stored.
