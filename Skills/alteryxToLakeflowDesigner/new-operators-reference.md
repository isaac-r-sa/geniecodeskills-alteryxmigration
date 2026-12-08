# New Operator Details for Lakeflow Designer Migrations

This reference covers operators that were previously marked **MANUAL** or had only brief entries in the main skill. They are now native visual operators and should always be preferred over `python` or `sql` workarounds.

---

## 1. Notifications (`template: notifications`)

Maps the **Alteryx Email** tool. Sends email notifications with optional data attachments.

### Config

| Key | Type | Default | Description |
| --- | --- | --- | --- |
| `subscribers` | array | `[]` | `{type: "email", id: "<address>", name: "<address>"}`. **Must be a workspace member.** |
| `subject` | string | `""` | Subject line (static). |
| `subject_from_column` | bool | `false` | Read subject from a column. |
| `subject_column` | string | `""` | Column for subject (first row). |
| `body` | string | `""` | Body text (plain). |
| `body_from_column` | bool | `false` | Read body from a column. |
| `body_column` | string | `""` | Column for body (first row). |
| `attach_data` | bool | `false` | Attach input data as a file. |
| `attachment_format` | string | `"csv"` | `csv` or `xlsx`. |
| `show_email_input` | bool | `false` | Enable `email` input port for column-driven recipients. |
| `email_column` | string | `""` | Column with addresses. Sends ONE message to ALL addresses, not one per row. |

### Ports

- **Input:** `data` (variadic), `email` (optional, enabled by `show_email_input`)
- **Output:** terminal (no downstream)

### Pattern A: Simple (one email to all)

```yaml
- id: notif_report
  template: notifications
  templateVersion: 1.0.0
  name: Send report
  config:
    subscribers:
      - type: email
        id: user@company.com
        name: user@company.com
    subject: "Weekly Report"
    body: "Please find the report attached."
    attach_data: true
    attachment_format: csv
  input:
    - node: final_select
      input_port: data
      output_port: transformed_data
```

### Pattern B: Per-Recipient (Filter -> Notifications pairs)

Alteryx sent personalised emails by filtering data per person. Replicate with Filter -> Notifications per recipient:

```
Select (all data) --+-- Filter (Region=A) -> Notifications (manager_a@)
                    +-- Filter (Region=B) -> Notifications (manager_b@)
```

Each Filter narrows to one person's rows; Notifications attaches only that filtered data.

### Constraint

Subscribers must be **workspace members**. External addresses are rejected at runtime.

---

## 2. Visualization (`template: visualization`)

Maps **Alteryx Charting Tool, Interactive Chart, Scatterplot, Histogram**. Renders charts inline on the canvas.

### Config

| Key | Type | Description |
| --- | --- | --- |
| `editorSpec.type` | string | Chart type (see below). |
| `editorSpec.xAxis` | object | `{columnName, columnExpression}` for X axis. |
| `editorSpec.yAxis` | object | `{columnName, columnExpression}` for Y axis. |
| `editorSpec.color` | object | Series/group encoding. |
| `editorSpec.size` | object | Bubble size (scatter). |

### Chart Types

| Type | Description | Key Channels |
| --- | --- | --- |
| `bar` | Vertical bar | xAxis, yAxis, color |
| `line` | Line chart | xAxis, yAxis, color |
| `area` | Area chart | xAxis, yAxis, color |
| `scatter` | Scatter plot | xAxis, yAxis, color, size |
| `pie` | Pie/donut | angle, color |
| `table` | Tabular view | all columns |
| `histogram` | Frequency distribution | xAxis (numeric) |
| `box` | Box-and-whisker | xAxis (category), yAxis (numeric) |
| `heatmap` | 2D heat grid | xAxis, yAxis, color |
| `combo` | Mixed bar+line | xAxis, yAxis, yAxis2 |
| `counter` | Single KPI | value |
| `funnel` | Funnel | category, value |
| `waterfall` | Waterfall | xAxis, yAxis |
| `pivot` | Pivot table | rows, columns, values |

### Key Rule

> **Aggregates internally.** Never add a separate Aggregate upstream for charting.

---

## 3. HTML (`template: html`)

Maps **Alteryx Render, Layout, Report Text**. Custom formatted reports beyond what Visualization can produce.

### Config

| Key | Type | Description |
| --- | --- | --- |
| `code` | string | HTML fragment. No `<!DOCTYPE>`, no external fetches. Sandboxed iframe. |

### Data Binding

`window.inputs[0]` -> `{name, columns, rows, truncated}`

### Constraints

- No external fetches (no `fetch()`, no external `<script>`).
- Inline `<style>` and `<script>` are allowed.

---

## 4. Guardrails (`template: guardrails`, v2.0.0)

Maps **Alteryx Test tool, Message tool (error/warning)**, reject branches.

### Config

| Key | Type | Description |
| --- | --- | --- |
| `on_failure.mode` | string | `warn` (continue), `block` (empty passed), `stop` (halt run). |
| `checks` | array | Ordered list of check objects. |

### Check Types (9)

| Type | Description | Fields |
| --- | --- | --- |
| `required_columns` | Columns exist | `columns` |
| `row_count` | Row count in range | `min`, `max` |
| `not_null` | No NULLs | `columns` |
| `unique` | Values unique | `columns` |
| `accepted_values` | Allowlist | `column`, `values` |
| `disallowed_values` | Denylist | `column`, `values` |
| `value_range` | Numeric bounds | `column`, `min`, `max` |
| `regex_match` | Regex pattern | `column`, `pattern` |
| `expression` | Custom SQL boolean | `expression` |

### Output Ports

- `passed` -- rows passing all checks
- `failed` -- rows failing one or more checks
- `errors` -- metadata about which checks failed

---

## 5. Group (`template: group`)

Maps **Alteryx Tool Container**. Visual container for organising operators.

### Config

| Key | Type | Description |
| --- | --- | --- |
| `color` | string | Hex border colour (e.g. `"#ffe0b2"`). |
| `collapsed` | bool | Visually collapsed in UI. |

### Child Membership

Set `parentId: <group_id>` on each child operator. Position is relative to group top-left.

The group cell itself uses `---` front matter with no templateVersion (verified):

```yaml
---
id: g148
template: group
name: Container 148
position: {x: 223, y: 747}
dimensions: {width: 519, height: 420}
---
```

### Disabling

`config_overrides: { disabled: true }` or `config_overrides: { disabled: ":skip_param" }` for parameterised disable.

---

## 6. Inline Custom Operator (`template: inline_udo`)

Maps **Alteryx .yxi Custom Tool**. Pipeline-local custom operator with declared ports.

### When to Use

- No visual operator fits AND logic is complex enough for a named operator.
- Preferred over raw `python` for non-trivial transforms.

### Definition Structure

`config.operator`: `schema`, `type` (python-run-function), `name`, `description`, `config.properties`, `ports.input`, `ports.output`, `version`, `run_function` (inline code).

---

## 7. Enter Data (`template: enter_data`)

Maps **Alteryx Text Input**. Inline table with markdown syntax.

### Config

`data`: markdown table (header + separator + rows). Types auto-detected.

Advanced option (docs, 2026-11-30): **Treat all columns as strings** turns off type detection. Use it when Alteryx Text Input fields are all `V_String` or leading zeros must be kept (YAML key not verified).

### Known Issue

Crashes with `'DataFrame' object has no attribute 'map'` on pandas < 2.1.0. Fallback: `python` with `spark.createDataFrame()`.

---

## 8. Unique (`template: unique`)

Maps **Alteryx Unique**. Deduplicates rows.

### Config

| Key | Type | Default | Description |
| --- | --- | --- | --- |
| `unique_by_all_columns` | bool | `true` | Full-row dedup. |
| `columns` | array | `[]` | Key columns (when false). |
| `sort_expressions` | array | `[]` | Controls which row survives. |

**Anti-pattern:** Do NOT use SQL `ROW_NUMBER() WHERE rn = 1` for simple dedup.

---

## 9. Markdown Note (`template: markdown`)

Maps **Alteryx Comment/Annotation**. Documentation node, no data flow.

`config.md`: markdown string. Always set `dimensions` (default is very small -- use width ~480, height ~120-300).

---

## 10. Pipeline Parameters

Maps **Alteryx Interface tools** (Text Box, Drop Down, Date, Action, Control Parameter).

Create with `manage_parameters`. Reference with `:parameter_name` in operator configs. Works in source, output, sql, filter, combine, limit, group (disabled).

For Alteryx **Analytic Apps** (.yxwz) that end users run with their own inputs, also build a Designer App on top of these parameters (see §25).

---

## 11. Updated Anti-Patterns

| Alteryx Tool | Old (WRONG) | Correct (NOW) |
| --- | --- | --- |
| Email | MANUAL | `notifications` (Pattern A broadcast, Pattern B Filter pairs) |
| Charting / Chart | MANUAL -> Lakeview | `visualization` (aggregates internally) |
| Render / Layout | MANUAL -> Lakeview | `html` (window.inputs data binding) |
| Test / Message | SQL assertion | `guardrails` (typed checks, on_failure) |
| Tool Container | `group` (no membership) | `group` with `parentId` on children |
| Text Input | `python` createDataFrame | `enter_data` (markdown table) |
| Unique | SQL ROW_NUMBER | `unique` operator |
| Custom Tool (.yxi) | `python` inline | `inline_udo` (named, declared ports) |
| Comment | omit | `markdown` (set dimensions) |
| Interface tools | MANUAL -> App | Pipeline parameters (`:param`); multi-select lists via Filter `IN (:param)`; Analytic App (.yxwz) -> Designer App form on those parameters (§25) |
| Multi-Row Formula / Running Total / Record ID | `sql` window functions | `multi_row_formula` (§19) |
| Append Fields | `sql` CROSS JOIN | `join` with `cross_join: true` (§14) |
| Spatial tools | `python` + Sedona | Geospatial operator (§20), then ST functions in Prepare/`sql` |
| Google Sheets / SharePoint / OneDrive Input | MANUAL | Source `mcp_file_source` (§17) |

---

## 12. AI Function -- Complete Function List

15 functions in the current Designer palette:

| Function | Description | New? |
| --- | --- | --- |
| `ai_analyze_sentiment` | Sentiment analysis | |
| `ai_classify` | Classify by labels | |
| `ai_decide` | Decisions with probabilities/scores | NEW (Beta) |
| `ai_extract` | Extract structured fields | |
| `ai_fix_grammar` | Grammar correction | |
| `ai_forecast` | Time-series forecasting (TVF) | |
| `ai_gen` | Generic LLM prompt | |
| `ai_mask` | PII masking | |
| `ai_parse_document` | Extract text/tables from PDFs/images | NEW |
| `ai_prep_search` | Chunk docs for RAG | NEW |
| `ai_query` | Prompt any foundation model | NEW |
| `ai_similarity` | Semantic similarity score | |
| `ai_summarize` | Summarise text | |
| `ai_transcribe` | Audio transcription | NEW |
| `ai_translate` | Language translation | |

---

## 13. Output -- Advanced Features

- **Split by distinct values**: one file per unique value (up to 50). Excel: separate worksheets.
- **Excel cell range writes**: starting cell + optional end cell. Preserves formatting outside range.
- **Sheet name**: target worksheet for Excel output.
- **Outgoing port**: after write, reads from the persisted asset (table/MV/file). Enables chaining Output -> Notifications. YAML port name: `result` (verified, output v4.0.0).
- **v4.0.0 file output keys** (verified): `output_type: file`, `catalog`, `schema`, `volume`, `directory_path`, `file_name`, `write_mode`, `file_type: excel|csv|json`, `sheet_name`.
- **Merge (upsert)**: `merge_keys` for matching. Updates existing, inserts new.

Additional details from the [Built-in operators docs](https://docs.databricks.com/aws/en/designer/built-in-operators/) (checked 2026-11-13; the docs do not give templateVersions, so "Output 5.0.0" is not confirmed and YAML keys for these options are not verified):

- **Include header row**: CSV/Excel option for volume file outputs.
- **Cell range** works only in Overwrite mode, fails the run if data doesn't fit a fixed range, and cannot be combined with Split by distinct values.
- **Outgoing port caveat**: for split outputs, Excel range writes and files without headers, the outgoing port passes the input rows through instead of reading the written file.
- **Overwrite + split warning**: Designer deletes existing files in the folder that match the generated name pattern, including manually created ones.
- **Google Drive / SharePoint file output**: Output type File, Destination Google Drive or Microsoft 365; requires the Genie Code connector, an account with write access, and a Folder URL. Each run replaces the whole file (all Excel worksheets). Max 2.75 MiB per export; previews don't write; scheduled runs use the run-as user's connector credentials. No write modes for these destinations. Maps Alteryx SharePoint / OneDrive / Google Sheets Output tools.
- **Materialized view output** (docs 2026-11-30): Output type **Materialized view** publishes the result as a UC materialized view.
- **JSON file output** (docs 2026-11-30): File type CSV, Excel or JSON.

### Output 4.0.0 -- full config (verified 2026-12-08 from the generated code of 23 exports)

The newest Output version in any export is still 4.0.0. Its code reads these keys:

| Key | Values / notes |
| --- | --- |
| `output_type` | `table` (default), `file`, `materialized_view` |
| `catalog`, `schema`, `table_name` | Table target |
| `view_name` | Materialized view name (`output_type: materialized_view`) |
| `write_mode` | `overwrite` (default), `append`, `merge` (tables only; needs `merge_keys`) |
| `merge_keys` | List of key columns for merge |
| `format` | `default` (default), `delta`, `uniform`, `iceberg` (`iceberg` adds `USING ICEBERG`). Not in the docs |
| `cluster_by_mode`, `cluster_by_column` | `auto` (default, `CLUSTER BY AUTO`) or `column` + one column. Not in the docs |
| `comment`, `table_properties` | Table comment and properties; `table_properties` can use `:param` markers |
| `volume`, `directory_path`, `file_name` | File target in a UC volume |
| `file_type` | `csv` (default), `json`, `excel`, `hyper` (Tableau Hyper via `pantab`, with `hyper_table_name`; no append). Hyper is not in the docs, so confirm it in the catalog before using it for Alteryx Tableau output |
| `include_header` | bool, default `true` |
| `sheet_name`, `range_start`, `range_end` | Excel sheet and cell range. `range_end` needs `range_start` |
| `split_by_column`, `split_mode` | Split by distinct values; `split_mode: sheets` (default, Excel only) or `files` |
| `__fast_csv_overwrite` | Internal; set by Designer, do not write by hand |

Ports: input `data`, output `result`.

---

## 14. Join -- v4.0.0 config, Multi-Table and Case-Insensitive Keys (verified from UI exports, Nov 2026)

- **Multi-table (3+ inputs)**: Advanced -> Join more than two tables -> Add input. Inner or cross joins, single output; duplicate names get `_2`, `_3` suffixes.
- **Case-insensitive keys**: Match case is **off by default**. The generated code compares string keys as `UPPER(TRIM(key))`. Alteryx Join is exact, so **set `match_case: true`** unless the workflow deliberately trimmed/upper-cased both sides. Custom conditions are not affected.
- **Custom expression columns**: computed columns on the joined result, directly in the Join config.
- **Ports**: inputs are wired to `left` and `right` (verified v1.0.0, v3.0.0, v4.0.0). Outputs: `joined_data`; `split_join` (verified v3.0.0) adds `left_unmatched` and `right_unmatched`.

v4.0.0 YAML (verified 2026-11 export):

```yaml
template: join
templateVersion: 4.0.0
config:
  join_type: inner
  match_case: false
  multi_table: false
  conditions:
    - left_input: 0
      right_input: 1
      join_keys:
        - left: Pricing_KEY
          right: Pricing_KEY
      join_conditions: ""
  columns:
    - edits: []
      ordered: []
    - edits: []
      ordered: []
input:
  - node: n6
    input_port: left
    output_port: filtered_data
  - node: n3
    input_port: right
    output_port: filtered_data
```

`columns` holds one Select-style block (`edits: [{column, alias}]`, `ordered`) per input and replaces the old `expressions` list. Before emitting `split_join` with v4.0.0, confirm it in the live catalog; otherwise use v3.0.0. (2026-12-08: the generated v4.0.0 code supports `split_join` when there are exactly two inputs and `cross_join` is off.)

### Join 4.0.0 updates (verified 2026-12-08 from generated code; cross join released 2026-11-09)

- **Cross join**: `cross_join: true` ignores `conditions` and `match_case` and pairs every row with every row. Guard keys: `cross_join_max_rows` (positive integer) and `cross_join_on_exceed`: `error` (default), `warn` or `ignore`. Maps Alteryx **Append Fields** (instead of a `sql` CROSS JOIN).
- **Multi-table**: with 3+ inputs, only inner join or cross join is allowed. Inputs come from `left`, `right` and the variadic `data` port. Each added table needs one relationship to another input.
- **Custom conditions**: `join_conditions: "t1.valid_from <= t0.order_date"` (aliases `t0`, `t1`, `t2`, … by input position), combined with `join_keys`.
- **`columns` edits** carry `checked: true|false` per column (unchecked = dropped) plus an optional `alias`. With two inputs, duplicate right-side names can get a prefix such as `right_`.
- Outputs: `joined_data`, and `left_unmatched` / `right_unmatched` for `split_join`.

---

## 15. Pivot and Aggregate -- Type-Specific Functions

**Correction (docs of Nov 18, 2026):** the type-specific list below is the **Pivot** value-aggregation list. The **Aggregate** operator's UI list is `AVG, COUNT, COUNT DISTINCT, MAX, MEAN, MEDIAN, MIN, PERCENTILE, STDDEV, SUM, VARIANCE` (the function picker only offers functions compatible with the column type). The Aggregate 2.0.0 run body still executes `FIRST` and `CONCAT` configs, but don't emit them for new pipelines: use Pivot, or the `MAX(named_struct(order_key, value)).value` pattern for "last value per group". `columnExpr.type: expr` accepts expressions (`SUM(CASE WHEN status = 'Y' THEN 1 ELSE 0 END)`).

| Data Type | Pivot functions |
| --- | --- |
| Numeric | AVG, CONCAT, COUNT, FIRST, LAST, MAX, MEAN, MEDIAN, MIN, STDDEV, SUM, VARIANCE |
| Text/Date/Timestamp | CONCAT, COUNT, FIRST, LAST, MAX, MIN |
| Boolean | ANY, CONCAT, COUNT, EVERY, FIRST, LAST, NONE |
| Complex/Binary/Geo | COUNT, FIRST, LAST |

Boolean functions `ANY`, `EVERY`, `NONE` map Alteryx "Any True" / "All True" / "None True".

---

## 16. Filter -- v3.0.0

UI labels **Included** / **Excluded**; YAML ports are still `filtered_data` / `excluded_data` (verified Nov 2026). Excluded contains the rows where the condition is false **or NULL**. v3.0.0 config carries the condition builder model next to the SQL string:

```yaml
template: filter
templateVersion: 3.0.0
config:
  condition: Material IS NOT NULL
  condition_model:
    operator: AND
    groups:
      - operator: OR
        conditions:
          - type: structured
            expression: Material IS NOT NULL
```

Updates (verified 2026-12-08):

- Condition units can be `type: structured` (built in the condition builder) or `type: expression` (free SQL).
- **List parameters**: a condition ending in `IN (:param)` is expanded so each comma-separated value of the parameter becomes its own bound marker. Use this for Alteryx List Box / multi-select Drop Down interface tools.
- Docs condition types: is equal / not equal, is one of / is not one of (value list with **Load more**), contains / does not contain, starts with / ends with (and negations), greater than / less than, is null / is not null.

---

## 17. Source -- Metric Views and Google Drive / SharePoint / OneDrive

Sources can target a **Unity Catalog metric view**. Select dimensions and measures; Designer generates the aggregated query. YAML (verified in Source 3.0.0 code): `table_source.metricView` with `dimensions` and `measures` lists; both must be set.

### Source 3.0.0 -- Google Drive / SharePoint / OneDrive files (`mcp_file_source`)

Verified 2026-12-08 in generated code; sheet and cell range selection released 2026-11-11 ([Ingest data into Lakeflow Designer](https://docs.databricks.com/gcp/en/designer/ingest-data)). Maps Alteryx **Google Sheets Input, SharePoint Input, OneDrive Input**.

| Key | Values / notes |
| --- | --- |
| `provider` | `google_drive` or `microsoft_365` (SharePoint and OneDrive) |
| `serviceName` | `system.ai.google_drive` or `system.ai.microsoft_365` (must match `provider`) |
| `fileUrl` | Required. SharePoint: use the direct file link (Preview the file, copy the address bar URL), not a sharing link |
| `spreadsheetRange` | Optional sheet / range for Google Sheets and Excel, e.g. `A1:B10`, `A:A`; first sheet if no sheet is given. Not supported for CSV/TSV. If the content is truncated, use a smaller range |

Exactly one of `file_source`, `table_source` or `mcp_file_source` may be set. Needs the Genie Code connector for that service. Volume Excel files do not support whole-column (`A:A`) or single-cell (`A1`) ranges.
- Groups combine conditions with **All** / **Any**; **Invert condition** negates a group.

---

## 18. Verified Config Shapes (2026-11-13 scan, updated 2026-12-08 from 102 exports)

| Operator | Version | Verified config |
| --- | --- | --- |
| Limit | 1.0.0 | `limit: "300"` (string; not `n`) |
| Select (`transform`) | 3.0.0 | `mode: passthrough` or `mode: select`, `edits: [{column, alias}]`, `ordered: []` |
| Prepare | 3.0.0 | actions `{type: formula, id, enabled: true, target, expression}` |
| Pivot | 1.0.0 | `mode`, `pivot_column`, `value_column`, `agg_fn`, `null_behavior`, `unpivot_columns`, `key_column_name`, `value_column_name`, `exclude_columns` |
| Unique | 1.0.0 | `unique_by_all_columns: false`, `columns: [list]`, `sort_expressions: []` |
| Aggregate | 2.0.0 | `group_bys: [{expr, type: expr}]`, `aggregations: [{columnExpr: {expr, type: expr}, fn, alias}]` |
| Combine | 2.0.0 | `operator`, `quantifier`, `union_by_name`, `allow_missing_columns`; all inputs on `data` |
| Source | 3.0.0 | `table_source.tableName` or `file_source` with JSON-encoded option strings |
| Inline UDO | 1.0.0 | exported as `template: inline_udo_<uuid>`, input port `data`, output port `data` |
| Multi-Row Formula | 1.0.0 | `template: multi_row_formula`, `formulas: [...]`, input `data`, output `result` (see §19) |
| Join | 4.0.0 | `join_type`, `match_case`, `conditions`, `columns`, `cross_join`, `cross_join_max_rows`, `cross_join_on_exceed` (see §14) |
| Output | 4.0.0 | see the §13 key table; output port `result` |
| Prepare | 3.0.0 | 12 action types: `formula`, `multi_column_formula`, `cast`, `replace_value`, `fill_null`, `text_case`, `trim`, `regex_replace`, `extract`, `parse_date`, `parse_json`, `rename_columns`; output `prepared_data` |
| Aggregate | 2.0.0 | `fn` values in code: SUM, AVG, COUNT, COUNT_DISTINCT, MIN, MAX, MEAN, MEDIAN, STDDEV, VARIANCE, PERCENTILE, FIRST, LAST, CONCAT; output `aggregated_data` |
| SQL | 1.0.0 | `query`; variadic `data` input with `data__sources` (each input is a temp view named by its `df_name`); output `result` |
| Sort | 1.0.0 | `sort_expressions`; output `sorted_data` |
| Limit | 1.0.0 | output `limited_data` |
| Pivot | 1.0.0 | output `pivoted_data` |
| HTML | 1.0.0 | `code`; inputs `data` + `data__sources` |
| Select (`transform`) | 3.0.0 | also reads `dynamic` (by type, name pattern or metadata formula); output `transformed_data` |

Every cell carries `checkpoint: {mode: auto}`. `codegenHash`, `previewCodeHash`, `updatedAt` and `description.hash` are written by Designer.

---

## 19. Multi-Row Formula (`template: multi_row_formula`, v1.0.0, Public Preview)

Source: [Built-in operators in Lakeflow Designer](https://docs.databricks.com/aws/en/designer/built-in-operators/); released as Public Preview 2026-11-05. Template name, version and ports verified 2026-12-08 from `alteryx_migration/MARS_MAINT_WEEKLY_WORKBANK_20211001_2025.designer.ipynb` (node n60, a `custom` formula) and its generated code. The `offset` formula below is an example built from the keys the code reads:

```yaml
id: n60
template: multi_row_formula
templateVersion: 1.0.0
name: "Multi-Row Formula: CHANGE IN WORKBANK"
config:
  formulas:
    - type: offset
      target: PREV_VOLUME
      source: WORKBANK VOLUME
      direction: lag
      offset: 1
      default: zero
      partition_by: [WCC]
      order_by:
        - column: MONTH COMMENCING
          direction: asc
input:
  - node: n56_rename
    output_port: transformed_data
    input_port: data
```

Ports: input `data`, output `result`.

Formula keys from the generated code (`enabled: false` skips a formula):

| `type` | Keys (defaults) |
| --- | --- |
| `running_aggregate` | `target`, `source`, `agg`: `sum` (default), `avg`, `min`, `max`, `count` |
| `row_number` | `target`, `mode`: `row_number` (default), `rank`, `dense_rank`; `start_value` (1); `output_type`: `integer` (default) or `string` |
| `offset` | `target`, `source`, `direction`: `lag` (default) or `lead`; `offset` (1); `default`: `null` (default), `zero`, `self` |
| `delta` | `target`, `source`, `offset` (1) |
| `moving_average` | `target`, `source`, `window` (3) |
| `exp_smoothing` | `target`, `source`, `alpha` (0.3) |
| `custom` | `target`, `expression` (Spark SQL with its own `OVER` clause; no `order_by` / `partition_by`) |

All types except `custom` also take `partition_by` (list of column names = Group by) and `order_by` (list of `{column, direction: asc|desc}`). The only export so far uses `custom`, so the other types come from the code, not from a saved cell.

Maps **Alteryx Multi-Row Formula, Running Total, Record ID, Tile (rank-style)**. Computes columns from other rows. Use it instead of `sql` window functions. Prepare works one row at a time; Multi-Row Formula looks at neighbouring rows. The operator search also finds it as "Record ID".

### Behaviour

- Ordered list of formulas, run top to bottom; each adds one column (or overwrites one with the same name). Later formulas can use columns created by earlier ones.
- Empty list, or all formulas off = pass-through.
- Shared fields (all types except Custom expression): **New column name** (required), **Order by** (required, columns + Ascending/Descending), **Group by** (optional; restarts the calculation per group).
- Ties in Order by give non-deterministic results. Add a unique tiebreaker column (ID or timestamp).

### Formula types

| Type | Fields | Alteryx equivalent |
| --- | --- | --- |
| Running aggregate | Aggregate: Sum (default), Average, Minimum, Maximum, Count; Of column | Running Total; Multi-Row `[Row-1:total] + [x]` |
| Row number / rank | Mode: Row number (default), Rank (gaps), Dense rank (no gaps); Start at (default 1, may be 0 or negative); Output type: Number or Text | Record ID (Start value, String type) |
| Value from another row | Direction: Lag (default) or Lead; Of column; Rows away (default 1); If no such row: Null (default), Zero, Current row value | `[Row-1:col]` / `[Row+1:col]`; Alteryx "Values for rows that don't exist" = If no such row |
| Difference from previous row | Of column (numeric); Rows back (default 1). First rows of a group return null | `[col] - [Row-1:col]` |
| Moving average | Of column (numeric); Window (rows, default 3, includes current row; fewer rows at group start) | Moving average via Multi-Row |
| Exponential smoothing | Of column (numeric); Smoothing factor alpha, 0 < alpha <= 1, default 0.3; nulls skipped | Custom smoothing formulas |
| Custom expression | Expression: Spark SQL, usually a window function with its own OVER clause; no Order by / Group by fields | Anything else, e.g. `SUM(amount) OVER (PARTITION BY customer_id)` |

Input rules: Rows away, Rows back and Window accept whole numbers of 1 or more (fractions round down; invalid or empty values use 1). Alpha out of range uses 0.3. Empty Start at uses 1.

### Migration notes

- Alteryx Multi-Row Formula uses the incoming row order. Map that order to Order by. If the workflow has no upstream Sort, ask the user which column defines the order.
- Alteryx "Group By" checkboxes map to Group by.
- Alteryx Multi-Row expressions that self-reference the new column (recursive, e.g. `IIF([Row-1:flag]=1, ...)` on the column being created) usually need Running aggregate, Exponential smoothing, or a Custom expression; truly recursive logic may still need `python`.

---

## 20. Geospatial operator (docs 2026-11-30; YAML not yet verified)

The [Built-in operators](https://docs.databricks.com/aws/en/designer/built-in-operators/) page (updated 2026-11-30) now lists a **Geospatial** operator. No workspace export contains it yet, so the `template` name, `templateVersion`, config keys and ports are unknown. Add one on a canvas and copy its YAML before emitting it by hand.

Requires compute that supports the ST and H3 geospatial functions. Locations are either **Latitude / longitude** (lat -90..90, lon -180..180; invalid values fail) or a **Geometry column** (point geometries for point operations).

| Operation | What it does | Alteryx equivalent |
| --- | --- | --- |
| Distance between points | Adds a distance column for two locations in the same row | Distance |
| Find nearest | Attaches the closest records of the reference input with distances | Find Nearest |
| Make grid | Assigns points to H3 hexagon cells | Make Grid |
| Make shape | Builds a line or polygon from ordered points per group | Poly-Build |
| Split geometry | One row per part, ring or vertex (geometry input only) | Poly-Split |
| Spatial match | Matches records to shapes in the reference input by relationship (e.g. point in polygon) | Spatial Match |
| Trade area | Fixed-radius area around each point | Trade Area |
| Spatial join | Joins two datasets by relationship or distance | Spatial Match / Find Nearest joins |
| Spatial aggregations | Combines geometries by group; area or length (geometry input only) | Spatial Process, Spatial Info |

Find nearest, Spatial match and Spatial join need a second dataset on the **reference input**. Distance operations use **Projected** (faster, local) or **Spheroid** (global) and units meters, kilometers, miles or nautical miles.

Fallback, previous guidance (2026-11-13), for anything the operator does not cover: Aggregate lists Geo types only for COUNT, FIRST, LAST (§15). Databricks SQL has native [ST geospatial functions](https://docs.databricks.com/aws/en/sql/language-manual/sql-ref-st-geospatial-functions/) (e.g. `st_point`, `st_buffer`, `st_centroid`, `st_convexhull`, `st_simplify`, `st_makepolygon`, `st_makeenvelope`, `st_envelope_agg`). For Alteryx Spatial tools, try these in a Prepare `formula` (row-level) or `sql` (spatial joins, nearest-neighbour ranking) before falling back to `python` with Sedona. Confirm the functions run on the pipeline's compute during preview.

---

## 18. Multi-Row Formula (`multi_row_formula`) -- NEW (Nov 2026)

Maps **Alteryx Multi-Row Formula, Running Total, Record ID, Tile (equal records)** and the "previous row" patterns that used to need `sql` window functions. An ordered list of formulas; each adds or overwrites one column; later formulas can use earlier ones.

| Formula type | Fields (+ New column name, Order by, Group by) | Alteryx |
|---|---|---|
| Running aggregate | Sum / Average / Minimum / Maximum / Count, Of column | Running Total, `[Row-1:Total] + [x]` |
| Row number / rank | Row number, Rank (1,1,3), Dense rank (1,1,2); Start at; Number or Text | Record ID, rank formulas |
| Value from another row | Lag / Lead, Rows away, If no such row: Null / Zero / Current row value | `[Row-1:x]`, `[Row+1:x]` (Alteryx "Values for rows that don't exist") |
| Difference from previous row | Of column, Rows back | `[x] - [Row-1:x]` |
| Moving average | Of column, Window (rows) | Multi-Row with N-row average |
| Exponential smoothing | Of column, α (0 < α ≤ 1) | iterative smoothing formulas |
| Custom expression | any window SQL (`NTILE(4) OVER (...)`, `SUM(x) OVER (PARTITION BY k)`) | Tile, anything else |

Rules: Order by is required (except Custom expression); add a unique tie-breaker (Record ID) so results are deterministic; Running aggregates accumulate row by row even on ties (unlike SQL's default RANGE frame); exponential smoothing fails on DECIMAL (cast to DOUBLE first). **YAML keys:** take them from the live catalog (Step 0) or a UI-saved file; until a captured template exists, headless generators emit `sql` window functions and the markdown note says "replace with Multi-Row Formula in the UI".

## 19. Geospatial (`geospatial`) -- NEW (Nov 2026)

One operator with an **Operation**: Distance between points, Find nearest, Make grid (H3), Make shape, Split geometry, Spatial match, Trade area, Spatial join, Spatial aggregations. Locations are Latitude/Longitude columns or a geometry column; Find nearest / Spatial match / Spatial join take a second (reference) input; distance mode Projected (fast) or Spheroid (global); units m, km, mi, nmi. Needs compute with ST / H3 SQL functions. See the Spatial table in SKILL.md §2.9.

## 20. Output -- Destinations and pass-through port (v4.0.0)

- Destinations for **File**: UC volume, **Google Drive**, **Microsoft 365 (SharePoint)** (Genie Code connector, folder URL, ≤ 2.75 MiB, replaces the whole file each run). Maps Alteryx Output to Google Sheets / SharePoint Output.
- Output port **`result`**: reads the persisted table / MV / single file just written (or passes the input rows for split outputs, Excel ranges and headerless files). Chain Output → Notifications or Output → downstream checks.
- `write_mode: merge` + `merge_keys` generates `MERGE … ON t.k <=> s.k` (null-safe). Maps Alteryx "Update; Insert if new" database outputs.

## 21. AI Function -- Clean outputs

Select **Clean outputs** for `ai_classify`, `ai_extract`, `ai_decide`, `ai_query` (`failOnError => false`): each output `answer` becomes `answer` (typed value or struct), `answer_ai_error` (NULL on success) and `answer_raw`. Route `answer_ai_error IS NOT NULL` to a reject Output. Not available for table-valued functions (`ai_forecast`).

## 22. Notifications -- fill fields from an input table

`Fill fields from an input table`: recipients from a string column (must exactly match workspace users' emails, case included), Subject / Body from the first row (`subject_from_column`, `body_from_column`). Limits: body ≤ 10,000 characters, ≤ 10 attached tables, ≤ 10,000 rows each (the run fails above that). Verified 1.0.0 config: `subscribers, show_email_input, email_column, subject, subject_from_column, subject_column, body, body_from_column, body_column, attach_data, attachment_format`.

## 23. Enter Data, Python, HTML -- small but important options

- Enter Data: **Treat all columns as strings** keeps leading zeros and text dates (Alteryx Text Input fields typed V_String); cells are trimmed, empty cells are NULL.
- Python 2.0.0: `config["is_preview"]` is True during previews; guard side effects (API calls, emails, external writes). Parameters: `dbutils.widgets.get("name")`.
- HTML: `window.inputs[i]` = `{name, columns, rows, truncated}`; `window.parameters` maps parameter names to string values; previews receive ≤ 10,000 rows in total.

## 24. Inline custom operator -- verified file format (Nov 2026)

A definition cell (markdown, `template: inline_udo`, `config.operator` with `schema: user-defined-operator-v0.3.0`, `type: python-run-function`, `config` JSON schema, `ports`, `run_function: {type: inline, code}`) plus one code cell per use with `template: inline_udo_<uuid>` whose body is that `run(config, inputs, spark)` function; output port `data`. `designer_gen.py` (`inline_udos` in the spec) emits both.

## 25. Analytic Apps (.yxwz) -> Designer Apps (Beta; docs 2026-12-08, not yet tested on a real .yxwz)

Sources: [Designer Apps in Lakeflow Designer](https://docs.databricks.com/aws/en/designer/apps/), [Build the form for a Designer App](https://docs.databricks.com/aws/en/designer/app-form/), [Build and publish a Designer App](https://docs.databricks.com/aws/en/designer/build-publish-app/). No export with a Designer App exists in the workspace yet, so the app's file format / YAML is unknown: build the form in the UI, do not write it by hand.

A Designer App belongs to one visual data prep file (a file can have several apps) and has a **form** (inputs that each send a value to a pipeline parameter), **output blocks** (table, chart, HTML, file downloads) and **Markdown blocks**. Publishing creates a runner job and a Databricks app in an **App Space**. Requires a workspace admin to turn on the **Governed agentic app-building** preview.

### Core difference

Alteryx Interface tools feed Action tools that rewrite the XML of the connected tools at run time. In Designer, every form input sends a value to a **parameter**, and operators read it as `:param` (Filter, SQL, Source path, Output name, Group `disabled`). Each Interface -> Action pair becomes one parameter (§10) plus the operator config that references it.

### Interface tool mapping

| Alteryx Interface tool | Designer App equivalent | Notes |
| --- | --- | --- |
| Text Box | Text or Long text control on a text parameter | Optional "Required while shown" |
| Numeric Up Down | Number control; parameter data type Integer or Decimal | No min / max / step |
| Date | Date control; parameter data type Date | Timestamp parameters only get a Text control |
| Drop Down (manual values) | Dropdown-widget parameter; control Dropdown, Radio buttons or Segmented buttons | Choices live on the parameter; the form can hide or relabel them but not add values |
| Drop Down / List Box filled from data (external source, field names) | **Gap**: choices are static | Hardcode the current distinct values, or use a Combobox widget |
| List Box (multi-select) | Multiselect-widget parameter; Multi-select dropdown or Checkboxes | Consume with Filter `IN (:param)` (§16) |
| Check Box | Toggle on a dropdown parameter with exactly two choices | "On sends" picks the value sent |
| Radio Button group (with dependent inputs) | **Choice** item; each option has its own inputs | Only the selected option's inputs send values. A choice cannot be nested in another choice. To make the flow see the picked option, set the choice's Sends to a dropdown parameter |
| Condition tool / Group Box visibility | Item setting **Show: Only when** (is, is not, is one of, is empty, is not empty; all conditions must match) | Hidden inputs send nothing, so the run uses the parameter default. Conditions can't read file uploads and must reference an earlier input in the same part of the form |
| File Browse (input) | **File upload** input | Needs a UC storage volume in App settings; max 5 GB. Run is disabled until a file is chosen |
| Folder Browse, Map, Tree | Not available | Use a text path or dropdown instead |
| Action: Update Value / Update Value with Formula | `:param` reference in the operator config | Build derived values (e.g. date offsets) in Prepare or SQL, not in the form |
| Action: Enable/Disable Container | Group `config_overrides: { disabled: ":param" }` (§5), or a Filter on a mode parameter | |
| Error Message tool | Partly: "Required while shown" | Validate the rest in the flow with Guardrails `on_failure.mode: stop` (§4) |
| Label, Link, Interface Designer layout / tabs | Markdown blocks and form **sections** | |
| Browse / App Results outputs | Output blocks: table (shows up to 1,000 rows), chart (Visualization), HTML, file downloads | Max 20 output + Markdown blocks per app |
| Output tools writing files | Output operator added to the app as a **file output** | Publishing fails if an output depends on a file-writing Output operator that is not in the app as a file output |
| Chained apps | Not available | Merge into one app, or create several apps from one file |
| Interface-driven batch / iterative macros | Not available | Convert the macro logic separately |
| Publish to Gallery / Server | Publish app into an App Space, then share the URL | The App Space can't be changed after creation |
| Gallery run-as credentials | Runner job run-as identity (normally the author) | Each app user sees only their own runs, results and downloads |

### Conversion steps

1. Convert the workflow logic with the normal rules; treat Interface and Action tools as parameter definitions, not operators.
2. Create one parameter per Interface tool in the Parameters pane with the right widget type (Text, Dropdown, Combobox, Multiselect) and data type; use the Alteryx default as the parameter default. The form's "Create a parameter" shortcut only makes text parameters.
3. Replace each Action tool target with a `:param` reference in the matching operator.
4. Build the form in the UI: inputs, choices, sections, Only-when conditions from Condition tools, Markdown from Label tools.
5. App settings: storage volume for uploads; optional App output volume for file outputs (required if an Output writes to a Home volume in a nested schema).
6. Publish into an App Space; acknowledge the "Publish with the Job's data permissions" dialog. Publishing grants the app's service principal CAN MANAGE on the runner job, CAN READ on the source folder, read on used volumes and write on the storage volume.
7. Document the mapping (Interface tool -> parameter -> form input) in the conversion .md.

### Constraints

- Parameter names starting with `_lb_` (and a few other reserved names) can't be in the form.
- Apps with file outputs run one job run at a time; other apps up to five; extra runs queue.
- Changes to the visual data prep or app reach users only after **republishing** (publish takes a snapshot).

---

## Complete Operator Summary

| Category | Operators |
| --- | --- |
| Data I/O | Source (table, file, metric view, Google Drive / SharePoint / OneDrive), Output (table, materialized view, file incl. Drive / SharePoint), Enter Data |
| Transformation | Prepare (12 actions), Multi-Row Formula, Select, Filter, Aggregate, Join (incl. cross join, multi-table), Combine, Sort, Limit, Pivot/Unpivot, Unique |
| Spatial | Geospatial (9 operations) |
| AI | AI Function (15 functions) |
| Quality and Ops | Guardrails, Notifications |
| Reporting | Visualization, HTML |
| Code | SQL, Python |
| Documentation | Markdown (Note), Group |
| Custom | Inline UDO (local), Shared UDO (registered) |
| Configuration | Parameters (pipeline-level) |
| Apps | Designer Apps (Beta): form + output blocks on top of parameters (§25) |
