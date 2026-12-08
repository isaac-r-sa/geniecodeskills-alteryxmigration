---
name: informatica-to-vdp
description: Convert Informatica PowerCenter mappings, mapplets and workflows (POWERMART XML exports, and Informatica Cloud / IDMC CDI exports: mapping JSON, mapping tasks, taskflows) into Databricks Lakeflow Designer Visual Data Prep pipelines (.designer.ipynb). Maps every PowerCenter transformation (Source Qualifier, Expression, Filter, Router, Joiner, Lookup connected/unconnected/SQL override, Aggregator, Rank, Sorter, Sequence Generator, Update Strategy, Union, Normalizer, Mapplet, SQL, Java, Stored Procedure, XML Parser, dynamic lookup cache, Transaction Control, IDMC Hierarchy Parser/Builder, Structure Parser, Data Masking) and the Informatica expression language (IIF, DECODE, ISNULL, IS_DATE, TO_DATE, TO_CHAR, ADD_TO_DATE, :LKP, $$parameters) to Designer operators, handles SCD Type 1/2 and Update Strategy targets, converts the containers and dependencies around them (shared folders and shortcuts, nested mapplets, reusable transformations, worklets and nested worklets, reusable sessions, Decision / Event Wait / Command / Assignment / Email / Timer tasks, IDMC taskflow steps, cross-workflow dependencies, parameter files and persistent watermarks) into one Lakeflow Job per workflow, always materializes output to Unity Catalog Delta tables and validates against expected output.
---

# Skill: Convert Informatica PowerCenter Mappings to Lakeflow Designer Visual Data Prep

## Objective

When a user provides an Informatica export (PowerCenter `POWERMART` XML from Repository Manager / `pmrep objectexport`, or an IDMC/Informatica Cloud CDI mapping export), convert each **mapping** into a fully functional Lakeflow Designer (Visual Data Prep) pipeline that:

1. Reproduces the exact logic of the mapping, including Informatica-specific semantics (Router multi-group routing, NULL-as-empty string concatenation, Joiner master/detail outer joins, Lookup multiple-match policy, Rank ties, Sequence Generator, Update Strategy).
2. Always materializes every target to a Unity Catalog Delta table.
3. Is validated against expected output (Step 10). If the user has no expected output, ask for one (a target-table extract from the last production run is ideal) before you call the conversion done.
4. Keeps the orchestration: every workflow (with its worklets) becomes a Lakeflow Job whose task graph reproduces the links, decisions and cross-workflow dependencies (Step 8).
5. Flags everything with no automatic equivalent (session/workflow settings, Transaction Control, Java/Custom transformations, stored procedures) in the pipeline's top-level `markdown` note. Never silently drop logic.

Companion skill: `alteryx-to-vdp` uses the same operator catalog and Designer file format. This skill repeats the parts you need, and adds Informatica semantics.

---

## CRITICAL RULE: Operator Selection Priority

> ### MANDATORY PRE-CHECK: run it before every operator decision
> Check the live operator catalog first (new operators and versions appear every few weeks; this file was last verified **2026-12-08**). Then, in order:
> 1. Can **Prepare** express it? (Expression output ports, IIF/DECODE as CASE, CAST, COALESCE, TRIM, string/date functions, arithmetic, literals; one `formula` action per port. Actions run in order, so a port may use an earlier port) → **USE PREPARE. STOP.**
> 2. Is it only selecting / renaming / reordering ports? → **SELECT** (`transform` 3.0.0, `mode: select`). **STOP.**
> 3. Can a **Filter** express it? (Filter transformation, SQ Source Filter, Router group; the Router DEFAULT group is the **Excluded** port) → **USE FILTER. STOP.**
> 4. Can an **Aggregate** express it? (Aggregator incl. COUNT DISTINCT and conditional aggregates such as `SUM(IIF(...))`: the aggregated column may be an expression) → **USE AGGREGATE. STOP.**
> 5. Can a **Join** express it? (Joiner, connected/unconnected Lookup, range lookups via a custom condition, anti-joins) → **USE JOIN with `match_case: true`. STOP.**
> 6. Is it row-order dependent? (variable ports with state, running totals, previous-row comparisons, Rank, Sequence Generator) → **MULTI-ROW FORMULA** in the UI. **STOP.** (Headless generation: `sql` window functions until a Multi-Row Formula template is captured; say so in the note.)
> 7. Can **Unique** (Lookup Use First/Last Value, Sorter Distinct), **Combine** (Union), **Pivot** (Normalizer, de-normalizing Aggregator), **Sort**, **Limit**, **Output merge** (Update Strategy) express it? → **USE THE VISUAL OPERATOR. STOP.**
> 8. Informatica-only function or Java transformation? → **inline custom operator** (reusable within the file, e.g. Informatica INITCAP). **STOP.**
>
> Only when all answers are NO may you use `sql`, or as the last resort `python`.

**More operators beat fewer.** One Informatica transformation = at least one Designer operator, named after it (`exp_standardize` for `EXP_STANDARDIZE`). Never consolidate several transformations into one SQL node unless the user asks.

### Operator templates verified headless (Nov 2026, re-verified Dec 2026)

`designer_gen.py` emits these. The run() bodies were **captured from UI-saved Designer files** (2026-11-18) and every one was executed as a serverless job in the test suite (`samples/06_*` 9/9 targets; `samples/07_*`–`09_*` 13 + 11 + 11 targets, Dec 2026, all row-for-row).

| Template @ version | Inputs → output ports | Config | Verified behaviour |
|---|---|---|---|
| `source` 3.0.0 | → `data` | `table_source: {tableName}` or `file_source` | |
| `prepare` 3.0.0 | `data` → `prepared_data` | `actions: [{type: formula, id, enabled: true, target, expression}, …]` (+ cast, fill_null, trim, text_case, regex_replace, extract, parse_date, parse_json, multi_column_formula, rename_columns, replace_value) | actions run in order and see earlier targets: no chaining of Transforms needed |
| `transform` 3.0.0 (Select) | `data` → `transformed_data` | `mode: select` + `edits: [{column, alias?}]` (keeps only those, in order) or `mode: passthrough` + edits (`checked: false` drops) | target port mapping (`tgt_map_*`) |
| `filter` 3.0.0 | `data` → `filtered_data`, `excluded_data` | `condition` (+ optional `condition_model`, the UI builder) | Excluded = false **or NULL** → exactly the Router DEFAULT group. **Wire it explicitly**: `{"node": "<filter>", "output_port": "excluded_data"}`; a plain node id reads `filtered_data` (the matching rows) without any error |
| `join` 4.0.0 | `left`, `right` → `joined_data`, `left_unmatched`, `right_unmatched` | `join_type` (split_join default, inner, left, right, full), `cross_join: true`, **`match_case: true`**, `conditions: [{left_input: 0, right_input: 1, join_keys: [{left, right}], join_conditions: "t1.x <= t0.y"}]`, `columns: [{edits, ordered}, {edits, ordered}]` | custom condition uses `t0`/`t1`; duplicate right names get `right_`; `match_case: false` (default!) compares string keys as `UPPER(TRIM())`. **`join_keys` / `join_conditions` use each input's own column names**: `columns.edits` aliases rename only the output (`t1.<alias>` fails with UNRESOLVED_COLUMN). An **inner** join emits nothing on `left_unmatched`/`right_unmatched`: for anti-joins use `left` + Filter `right_<key> IS NULL` |
| `unique` 1.0.0 | `data` → `unique_data` | `unique_by_all_columns: false`, `columns`, `sort_expressions: [{columnExpr: {expr, type: expr}, sortBy: ASC/DESC}]` | keeps the first row per key in that order (Lookup Use First/Last Value) |
| `aggregate` 2.0.0 | `data` → `aggregated_data` | `group_bys: [{expr, type: expr}]`, `aggregations: [{columnExpr: {expr, type: expr}, fn, alias}]` | `expr` may be an expression (`CASE WHEN … THEN 1 ELSE 0 END`, `MIN_BY(x, k)`) **only with `type: expr`** (without it the body calls `F.col()`: UNRESOLVED_COLUMN; the generator now defaults non-identifiers to `expr`); COUNT_DISTINCT; `MAX(named_struct('k', order, 'v', value))` + Prepare `.v` = "last row" pass-through. `fn: FIRST/LAST` = Spark `first/last` **without an order guarantee**: use `MIN_BY/MAX_BY(x, <sort key>)` |
| `combine` 2.0.0 | `data` (variadic list) → `combined_data` | `operator: UNION`, `quantifier: ALL`, `union_by_name: true` | N inputs in one operator (Union transformation groups) |
| `sort` 1.0.0 | `data` → `sorted_data` | `sort_expressions` | |
| `output` 4.0.0 | `data` → `result` | `output_type: table`, `catalog`, `schema`, `table_name`, `write_mode: overwrite / append / merge`, `merge_keys` | merge = `MERGE … ON t.k <=> s.k` (update all, insert new): Update else Insert. `result` re-reads the written table |
| `sql` 1.0.0 | `data` (list) → `result` | `query` | upstream operators are temp views named by operator id |
| `python` 2.0.0 | `data` (list) → `result` | `code` (assign `result`) | code is inlined in `run()`; `config["is_preview"]` |
| inline custom operator | `data` → `data` | definition (`user-defined-operator-v0.3.0`, `python-run-function`) + `template: inline_udo_<uuid>` | spec key `inline_udos`. `run(config, inputs, spark)` **must return `{"data": df}`**; a bare DataFrame fails downstream with `'Column' object is not callable`. Verified: INFA INITCAP (sample 06), Java IBAN mod-97 (sample 07) |
| `pivot`, `limit`, `ai_function` 1.0.0 | as before | Normalizer: `pivot` `{"mode": "unpivot", "unpivot_columns": [{"expr": "amt_p01"}, …], "key_column_name": "…", "value_column_name": "…"}` | older captures, still verified (sample 07: 12 columns, NULLs kept). All unpivoted columns need **one type**: mixed `DECIMAL(27,2)`/`DECIMAL(28,2)` fails with STACK_COLUMN_DIFF_TYPES, so CAST first |
| `markdown`, `group` | none | `md` / `dimensions` | canvas notes / containers (`parentId` on children) |

**Spec checks in `designer_gen.py` v2.1 (Dec 2026):** a Filter whose `excluded_data` is consumed is pinned to 3.0.0 (it used to fall back to 1.0.0, which has no excluded port: `KeyError '<id>.excluded_data'` at run time); an input that names a port the upstream operator does not have is a build error; an input from a Filter by plain id into a node named `*rej*/*err*/*default*` prints a CHECK line.

**`file_source` (`read_files`) adds `_rescued_data`.** Prepare 3, Join 4 and Combine 2 pass every column through, so the column reaches the Output and the write fails with DELTA_METADATA_MISMATCH. Put a Select (`transform` 3.0.0) after every file source.

**Not captured yet (UI only):** Multi-Row Formula, Geospatial, Guardrails, Enter Data. Build them in the UI, or capture a UI-saved file and add the body to `designer_templates.json` (`v2.bodies["<template>@<version>"]`).

---

## Designer file format

A Designer pipeline is a notebook named `<pipeline>.designer.ipynb`. Each operator is one cell: a triple-quoted **YAML header** (id, template, templateVersion, name, position, description, config, input), the generated `run()` body, and a wiring block that reads upstream results from a shared `ctx` dict (`ctx["<id>.<output_port>"]`). Notes are markdown cells with a `---` YAML block.

```python
"""
id: exp_standardize
template: transform
templateVersion: 1.0.0
name: exp_standardize
position:
  x: 300
  y: 360
description:
  text: "EXP_STANDARDIZE: trim, case and default customer attributes."
  hash: ""
previewMode: "1000"
config:
  expressions:
    - "*"
    - "LOWER(TRIM(email)) AS o_email"
input:
  - node: src_customers
    input_port: data
    output_port: data
"""
# generated run() body + ctx wiring follow
```

**YAML quoting is non-negotiable.** Double-quote any scalar containing `:`, `#`, `{`, `}`, `[`, `]`, `,` or edge whitespace (Informatica descriptions often contain `:` and `$$`). If a header fails to parse, Designer drops the cell silently, and downstream cells fail with `'<id>.<port>' data is missing`.

### Generator (recommended)

`designer_gen.py` + `designer_templates.json` (in this folder) build a valid Designer file from a JSON spec. They handle YAML quoting, canvas layout, the verified run() bodies and the `ctx` wiring:

```bash
python3 designer_gen.py spec.json m_MY_MAPPING.designer.ipynb
databricks workspace import /Users/<me>/migrations/m_MY_MAPPING.designer.ipynb --file m_MY_MAPPING.designer.ipynb --format AUTO
```

The spec is a list of `{"id", "template", "desc", "config", "inputs"}` nodes (optional `"version"`, `"parent"` for a group); see the docstring and sample 06 (`designer/*.spec.json`). Defaults are the current verified versions (Prepare 3, Select 3, Filter 3, Join 4, Aggregate 2, Combine 2, Unique, Sort, Output 4, Python 2). Inline custom operators go in `"inline_udos": {name: {description, properties, code}}` and are used with `{"template": "inline_udo", "udo": name}`. Specs written for the previous generator (Transform `expressions`, Join `left.`/`right.` + `expressions`, Output without `output_type`) still build with their 1.0.0 bodies; the 10 original samples were re-run with it (14/14). The import lands as a `DESIGNER_FILE`, so it opens in the visual editor. It also runs headless as a job `notebook_task`, which is how the samples were tested.

---

## Step 1: Read the export

A PowerCenter export is `POWERMART > REPOSITORY > FOLDER`, containing:

| Element | Meaning | Use |
|---|---|---|
| `SOURCE` / `SOURCEFIELD` | source definitions (DB type, owner, columns, keys) | map to UC tables (Lakehouse Federation or migrated), or flat files to Volumes |
| `TARGET` / `TARGETFIELD` | target definitions | UC output tables; target column names are the output contract |
| `MAPPLET` | reusable sub-mapping with `Input Transformation` / `Output Transformation` | inline its transformations (prefix ids `mplt_`); a mapplet used in ≥ 2 pipelines can become a shared UDO |
| `MAPPING` | `TRANSFORMATION` (definitions), `INSTANCE` (placements, incl. sources/targets/mapplets and *shortcuts*), `CONNECTOR` (port-level wires), `MAPPINGVARIABLE` (`$$` parameters/variables) | the pipeline |
| `TRANSFORMFIELD` | ports: `PORTTYPE` = INPUT, OUTPUT, INPUT/OUTPUT, LOCAL VARIABLE, LOOKUP, RETURN, MASTER; `EXPRESSION`, `EXPRESSIONTYPE` (GENERAL/GROUPBY) | columns and expressions |
| `TABLEATTRIBUTE` | transformation properties (Filter Condition, Join Type, Lookup condition, Sql Query, Source Filter, Update Strategy Expression, Top/Bottom, …) | operator config |
| `GROUP` (Router) | output groups with `EXPRESSION`; `OUTPUT/DEFAULT` = default group | one Filter per group |
| `WORKFLOW` / `SESSION` / `TASKINSTANCE` / `WORKFLOWLINK` | orchestration, session overrides (pre/post SQL, truncate, treat-rows-as, parameter file, commit interval, email) | Lakeflow Jobs (Step 8); **session overrides beat mapping properties** (e.g. a session-level SQL override in `SESSTRANSFORMATIONINST`) |
| `WORKLET` (also nested: a worklet `TASKINSTANCE` of type Worklet inside a worklet) | container of sessions/tasks with its own links and variables | flatten into the job's task graph (Step 8) |
| `SESSION REUSABLE="YES"` at folder level | one session used by several workflows/worklets | one Designer file, one task per using job |
| `SHORTCUT` (`FOLDERNAME`, `REFOBJECTNAME`) and `FOLDER SHARED="SHARED"` | objects that live in a shared folder (mapplets, reusable transformations, sources) | resolve before converting; the export must include the shared folder (`pmrep objectexport -m -s -b -r`), otherwise ask for it |
| Event Wait / Event Raise / Command / Assignment / Decision / Email / Timer tasks | file watches, indicator files, variables, branching | Step 8 table; indicator files written by one workflow and awaited by another = a **cross-workflow dependency** |

Procedure:
0. Inventory the export top-down: folders (shared ones too), shortcuts, workflows → worklets (recursively) → sessions → mappings → mapplets (recursively) → transformations. Write that tree into the readme note of each pipeline, and convert the workflow tree into the job (Step 8) before the mappings.
1. Build the graph from `CONNECTOR` (FROMINSTANCE → TOINSTANCE). Ports matter: one transformation can feed several downstream instances, and a Router or Mapplet has several output groups.
2. Resolve `INSTANCE` → `TRANSFORMATION_NAME` (instance names can differ from transformation names; reusable transformations and shortcuts live elsewhere in the folder or in a shared folder).
3. For every transformation, collect: output ports with expressions, variable ports (in port order), group-by ports, and table attributes.
4. Trace each **target instance** back to its sources. Several target instances of the same table (e.g. insert and update paths) mean one logical target. See Step 7.
5. List `$$` parameters/variables and their defaults, and look for the session's parameter file.
6. Informatica Cloud (IDMC / CDI) exports have the same transformation semantics but **not** the same file format: see the next subsection. Do not look for POWERMART element names in them.
7. Indirect file lists (source file type *Indirect*): read the list file and pass exactly those paths (`read_files` accepts a path list), or a glob that provably selects the same files. Say which in the note.

### IDMC / CDI export (Informatica Intelligent Cloud Services)

Tested in Dec 2026 on a reconstructed export (`samples/09_*`; no real customer CDI export was available, so check a real one against this layout first).

| IDMC / CDI asset | PowerCenter equivalent | Read it as |
|---|---|---|
| `exportMetadata.v2.json` | `REPOSITORY/FOLDER` tree | the asset inventory: check that every referenced mapping, mapplet and taskflow is in the export |
| `Explore/<project>/<folder>/*.DTEMPLATE` → `mapping.json` (`@3.0 mapping`) | `MAPPING` | `transformations[]` = TRANSFORMATION; **`links[]` (`from`/`fromPort`/`to`/`toPort`) = CONNECTOR** (the graph is the links array, not nesting); `ports[].portType` INPUT/OUTPUT/VARIABLE/LOOKUP/RETURN = TRANSFORMFIELD; expressions sit on the port; `parameters[]` = MAPPINGVARIABLE (`IN_OUT` + `persistent: true` = the SETMAXVARIABLE family, Step 6); `dynamicFieldRules` (below) |
| mapplets (`*.MAPPLET`) | MAPPLET | inline with `mplt_` prefix, as Step 2 |
| `*.MTT` mapping task | SESSION + parameter file | `inOutParameters` (persisted values), parameter values, `errorHandling`; `runtimeEnvironment` (Secure Agent) is obsolete on serverless |
| `*.TASKFLOW.xml` | WORKFLOW + WORKLET | steps → Lakeflow Job (Step 8, "IDMC taskflow steps") |
| connections | session connections | UC tables / Lakehouse Federation |
| JSON numbers | NUMBER/decimal ports | **inferred as DOUBLE**: CAST money and rates to DECIMAL before any arithmetic (Step 4.21) |

---

## Step 2: Transformation → operator mapping

| PowerCenter transformation | Designer | Notes |
|---|---|---|
| Source Qualifier (no override) | `source` (table) | one `source` per SQ |
| SQ **Source Filter** | `source` + `filter` | filter directly after the source |
| SQ **Sql Query** override / **User Defined Join** | `source` per table + `join`, or `sql` | the **session** override wins over the mapping override (`SESSTRANSFORMATIONINST` attributes) |
| SQ **Select Distinct** / Sorter **Distinct** | `unique` (all columns) | |
| SQ **Number Of Sorted Ports** | note only | defines arrival order for Sequence Generator / variable ports: carry it into their Order by |
| Flat-file source | `source` with `file_source` on a UC Volume | fixed-width → `read_files` + `SUBSTR` in Prepare |
| Expression | `prepare` | one formula per output port; variable ports: Step 4.4 |
| Filter | `filter` | |
| Router | one `filter` per group (`filtered_data`) + **one filter with `g1 OR g2 OR …` whose `excluded_data` is the DEFAULT group** | rows go to *every* matching group (no if/else chain); Excluded also catches NULL conditions, like DEFAULT. Wire DEFAULT/reject inputs as `{"node": "<flt>", "output_port": "excluded_data"}` (a plain id silently reads the matching rows: in sample 07 the reject table got every row and the decision gate took the wrong branch), and check each DEFAULT target's row count |
| Joiner Normal / Full Outer | `join` inner / full | `match_case: true`. **Full outer:** the keys of the unmatched side are NULL, so COALESCE the key columns from both sides in the next Prepare |
| "Rows without a partner" (anti-join, a Filter on `ISNULL(<detail key>)` after a Master/Detail Outer Joiner, unmatched intercompany lines) | `join` **left** on the same keys and condition, then `filter` `right_<key> IS NULL` | an **inner** join publishes nothing on `left_unmatched`; it is not an anti-join |
| Joiner **Master Outer** | `join` `left` with left = **detail** | keeps all detail rows |
| Joiner **Detail Outer** | `join` `left` with left = **master** | keeps all master rows |
| Lookup (connected) | `transform` (Select the lookup ports, rename to `LKP_*`) + `join` left, `match_case: true` | Select avoids name clashes; right-side `columns.edits` can also drop/rename |
| Lookup **range** condition (`VALID_FROM <= d AND VALID_TO >= d`) | `join` with `join_keys` for the equality part + `join_conditions: "t1.valid_from <= t0.d AND t1.valid_to >= t0.d"` | |
| Lookup policy **Use First / Last Value / Any** | `unique` after the join, keyed on the input row key, `sort_expressions` = lookup cache order (ASC for First, DESC for Last) | cache order = the ORDER BY of the Lookup SQL override, else the condition ports ascending |
| Lookup policy **Report Error** | join + uniqueness check: `SELECT <cond ports> FROM <lkp> GROUP BY ALL HAVING COUNT(*) > 1` must return 0 rows, as a `sql_task` with `assert_true` before the mapping task (or Guardrails Unique in the UI) | Designer raises no error on duplicates |
| Lookup **Return any** (IDMC) | `unique` ordered by a key you state, or assert uniqueness as for Report Error | "any" is arbitrary in Informatica; a stated order is deterministic but not the same thing: say so |
| Lookup **Return all** (IDMC, multiple-match "all") | `join` left, duplicates kept | document the fan-out |
| Lookup (unconnected, `:LKP.x(args)`) | one `join` per **distinct argument expression** (e.g. 4 calls with date, date-1, date-2, date-3 = 4 joins), then COALESCE in Prepare | same lookup table, different keys |
| Lookup SQL override with WHERE / computed ports | `filter` / `prepare` on the lookup source before the join | |
| **Dynamic lookup cache** (insert/update cache, `NewLookupRow`) | `sql` **window replay** of NewLookupRow → `filter` `new_lookup_row <> 0` (the Router) → `unique` keep the **last** row per key (feed order DESC) → `output` merge | the cache changes row by row: the 2nd occurrence of a key in one load compares with the 1st, not with the target. A plain join to the target marks every duplicate NEW/CHANGED and the merge fails with DELTA_MULTIPLE_SOURCE_ROW_MATCHING_TARGET_ROW_IN_MERGE. Recipe in Step 4.20 (sample 08) |
| Aggregator | `aggregate` (+ `prepare` around it) | `SUM(IIF(c,1,0))` → aggregation on the expression `CASE WHEN c THEN 1 ELSE 0 END`; `COUNT(x, cond)` → `SUM(CASE WHEN cond AND x IS NOT NULL THEN 1 ELSE 0 END)`; `ROUND(SUM(x),2)` → SUM then Prepare ROUND |
| Aggregator **pass-through ports** (last row of the group) | `aggregate` `MAX(named_struct('k', <sort key>, 'v', <port>))` + Prepare `<alias>.v` | with Sorted Input the last row = last in sort order; without it, Informatica is arbitrary: say which row you keep |
| Aggregator `FIRST(x)` / `LAST(x)` | `aggregate` with `MIN_BY(x, <sort key>)` / `MAX_BY(x, <sort key>)` (`type: expr`) | the template's `fn: FIRST/LAST` is Spark `first/last`: no order guarantee even after a sort |
| Aggregator `PERCENTILE(x, p)` | `aggregate` `fn: PERCENTILE`, `percentage` | Spark interpolates linearly; the PowerCenter algorithm is not in the export: confirm on one real output before relying on a .5 boundary |
| Rank | **Multi-Row Formula** Rank (UI) + `filter`; headless `sql` `RANK()` for RANKINDEX + a cutoff (Step 4.7) | ties share RANKINDEX; **whether a tie at the cutoff returns more than N rows is OPEN** (Step 4.7): check the last production output before you choose `ROW_NUMBER() <= N` or `RANK() <= N` |
| Sorter | `sort` only when an order-sensitive step follows inside Designer; otherwise its keys become the Order by of the next window step | |
| Sequence Generator | **Multi-Row Formula** Row number, Start at = Current Value (UI); headless `sql` `<cv>-1+ROW_NUMBER() OVER (ORDER BY <arrival order>)` | connect it to the insert path only, like Informatica: every row that reaches NEXTVAL consumes a value |
| Update Strategy DD_INSERT/DD_UPDATE + target "Update else Insert" | `combine` the insert and update paths → `output` `write_mode: merge`, `merge_keys` = target primary key | verified headless |
| Update Strategy DD_DELETE | `output` merge cannot delete: `sql` job task `DELETE`/`MERGE … WHEN MATCHED THEN DELETE`, or final-state rebuild | |
| Update Strategy DD_REJECT / Forward Rejected Rows | `filter` → reject `output` | |
| Union | `combine` 2.0.0, all groups on the one `data` port, `union_by_name: true` | align types in Prepare |
| Normalizer | `pivot` `mode: unpivot` (config in the operator table), or `sql` `STACK()` | Normalizer emits a row for **every** occurrence, also NULL ones; GCID = occurrence number; CAST the occurrence columns to one type first |
| **Any transformation that fans one source out into several targets** (Normalizer, Router, Hierarchy Parser groups, Union branches) | put the SQ Source Filter, `$$` watermark and status filters **upstream of the fan-out**, or repeat them on every branch | a branch without them reloads history (sample 09 baseline: +631 rows) |
| Mapplet (also nested, also via shortcut) | inline it (prefix `mplt_`); a mapplet used in several pipelines → shared UDO | resolve shortcuts to the shared folder first |
| Reusable Expression (`REUSABLE=YES`, shortcut) | inline per mapping, or one shared UDO | |
| SQL transformation | `sql` | |
| Stored Procedure (stateless, returns a value) | UC SQL function (`CREATE OR REPLACE FUNCTION … RETURN …`) created by a job SQL task, called in a `sql`/Prepare expression | re-implement the logic from the procedure body; its connection and call text are not portable (sample 08: 438 + 32 rows match) |
| Stored Procedure with side effects / Pre-Post SQL procedure call | Lakeflow Job SQL task before/after the mapping task | |
| Java / Custom / HTTP | inline custom operator (or `python`) | document side effects; guard them with `config["is_preview"]` |
| XML Parser / Generator | `sql` `from_xml(doc, '<schema>', map('ignoreSurroundingSpaces', 'false'))` + `posexplode` for repeating elements (position = line number); `to_xml` | Spark's XML reader **trims element text by default**, PowerCenter keeps it (sample 08: 9 reject rows differed); an empty `<Lines/>` produces no rows |
| **IDMC Hierarchy Parser** (JSON member → children → grandchildren) | `sql` with `explode`/`posexplode` (or `LATERAL VIEW`), one `sql` per output group | filter **before** the explode; in Spark SQL every JOIN/CROSS JOIN must come **before** the `LATERAL VIEW` clauses (PARSE_SYNTAX_ERROR otherwise) |
| **IDMC Structure Parser** (JSON in a string column) | `prepare` `get_json_object(col, '$.field')` or `from_json` | malformed JSON → NULL, same as the source |
| **IDMC Hierarchy Builder** (flat rows → nested JSON per key) | `sql` `to_json(named_struct(…, 'items', array_sort(collect_list(named_struct(…)))))` `GROUP BY key` | sort the list explicitly |
| **IDMC Web Services Consumer / REST V2** | MANUAL (UC Python UDF or a notebook task calling the API); test with a mock table that has the response columns | state it in the note |
| **IDMC dynamic field rules** (`include all fields of type string`, `rename prefix_*`) | expand at conversion time into an explicit Prepare/Select rename | new source columns are **not** picked up later: say so |
| Transaction Control | MANUAL | Delta writes are atomic per operator |
| Data Masking | `prepare` with `mask()` / `sha2()`, or UC column masks | |

---

## Step 3: Expression language translation

| Informatica | Databricks SQL (Transform) | Watch out |
|---|---|---|
| `INITCAP(s)` | **not** Spark `INITCAP` | Informatica starts a new word after white space **and after any non-alphanumeric character** (`O'NEIL` → `O'Neil`, `MEYER-SCHMIDT` → `Meyer-Schmidt`); Spark only after white space (`O'neil`). Use the inline custom operator from sample 06 (`infa_initcap`) or `concat_ws('', transform(sequence(1, length(s)), i -> CASE WHEN i = 1 OR NOT substr(s, i-1, 1) RLIKE '[\\p{L}\\p{N}]' THEN upper(substr(s, i, 1)) ELSE lower(substr(s, i, 1)) END))` |
| `IIF(c, a, b)` | `CASE WHEN c THEN a ELSE b END` | `IIF(c,a)` without else returns a type-default (0 / '' / NULL); check the port type |
| `DECODE(x, v1, r1, v2, r2, def)` | `CASE x WHEN v1 THEN r1 … ELSE def END` | DECODE matches NULL to NULL; CASE does not, so add `WHEN x IS NULL` if needed |
| `DECODE(TRUE, c1, r1, c2, r2, def)` | `CASE WHEN c1 THEN r1 WHEN c2 THEN r2 ELSE def END` | |
| `ISNULL(x)` | `x IS NULL` | |
| `a \|\| b` | `COALESCE(a,'') \|\| COALESCE(b,'')` | Informatica treats NULL as empty in concatenation (NULL only if both are NULL); Spark returns NULL |
| `CONCAT(a, b)` | same as `\|\|` | |
| `LTRIM(RTRIM(x))` | `TRIM(x)` | `LTRIM(x, 'chars')` → `LTRIM('chars', x)` (argument order flips) |
| `UPPER/LOWER/INITCAP/LENGTH` | same | |
| `SUBSTR(s, start, len)` | `SUBSTRING(s, start, len)` | both 1-based; Informatica start 0 = 1 |
| `INSTR(s, sub)` | `INSTR(s, sub)` / `LOCATE` | occurrence/start args: use `LOCATE(sub, s, start)` |
| `LPAD/RPAD` | same | |
| `REPLACESTR(case, s, old1, old2, …, new)` | nested `REPLACE` | case flag 0 = case-insensitive: `REGEXP_REPLACE(s, '(?i)old', new)` |
| `REPLACECHR(case, s, chars, new)` | `TRANSLATE` / `REGEXP_REPLACE(s, '[chars]', new)` | |
| `REG_EXTRACT(s, pat, n)` / `REG_MATCH` / `REG_REPLACE` | `REGEXP_EXTRACT` / `s RLIKE pat` / `REGEXP_REPLACE` | `REG_MATCH`/`REG_EXTRACT` match the **whole** string, `RLIKE`/`REGEXP_EXTRACT` search anywhere: anchor with `^…$` or add `.*`. `REGEXP_EXTRACT` returns `''` (not NULL) when nothing matches: wrap in `NULLIF(…, '')` |
| `TO_DATE(s, fmt)` | `CAST(TRY_TO_TIMESTAMP(s, fmt*) AS DATE)` (fmt* = translated format codes, below) | serverless runs ANSI mode, so `TO_DATE` raises on bad input: use `TRY_` |
| `IS_DATE(s, fmt)` | `TRY_TO_TIMESTAMP(s, fmt*) IS NOT NULL` | |
| `TO_CHAR(d, fmt)` | `DATE_FORMAT(d, fmt*)` | |
| Format codes | `YYYY→yyyy, YY→yy, MM→MM, MON→MMM, MONTH→MMMM, DD→dd, DY→EEE, HH24→HH, HH/HH12→hh, MI→mm, SS→ss, MS→SSS, AM→a` | `MM` is month in both; `MI` is minutes in Informatica |
| `ADD_TO_DATE(d, 'DD', n)` | `DATE_ADD(d, n)` / `d + INTERVAL n DAY` | 'MM' → `ADD_MONTHS`, 'HH' → `+ INTERVAL n HOUR`. Epoch: `ADD_TO_DATE(TO_DATE('1970-01-01'), 'SS', e)` → `TIMESTAMP_NTZ'1970-01-01 00:00:00' + make_dt_interval(0, 0, 0, e)` (Informatica dates have no time zone; `TIMESTAMP` arithmetic shifts with the session time zone and DST) |
| `DATE_DIFF(d1, d2, 'DD')` | `DATEDIFF(d1, d2)` | 'MM' → `MONTHS_BETWEEN`, 'HH' → `(UNIX_TIMESTAMP(d1)-UNIX_TIMESTAMP(d2))/3600` |
| `TRUNC(d, 'MM')` / `LAST_DAY(d)` | `TRUNC(d, 'MM')` (returns DATE) / `LAST_DAY(d)` | `DATE_TRUNC('MONTH', d)` returns a **TIMESTAMP**: cast it when the port is a date |
| `TRUNC(number, n)` | `SIGN(x) * FLOOR(ABS(x) * 10^n) / 10^n` (e.g. n = 1: `SIGN(x) * FLOOR(ABS(x) * 10) / 10`) | Spark `TRUNC` is **date-only**: `trunc(x, 1)` on a number fails with DATATYPE_MISMATCH |
| `LEAST/GREATEST`, row-wise min/max | `LEAST(a, b)` / `GREATEST(a, b)` | `MIN(a, b)` is an aggregate with one argument in Spark |
| `GET_DATE_PART(d, 'MM')` | `MONTH(d)` / `EXTRACT` | |
| `SYSDATE` / `SESSSTARTTIME` | `CURRENT_TIMESTAMP()` | SESSSTARTTIME is constant per run; so is `current_timestamp()` per query |
| `ROUND(x, n)` | `ROUND(x, n)` | both round half away from zero. Use `DECIMAL` inputs when the source used NUMBER/decimal; **`MEDIAN`/`PERCENTILE`/`AVG` return DOUBLE**: `ROUND(CAST(MEDIAN(x) AS DECIMAL(38,9)), 2)`; for ratios **multiply before dividing** (`a * 100 / b`, not `a / b * 100`): Spark rounds a decimal division to 6+ digits first (Step 4.15) |
| `TO_INTEGER / TO_DECIMAL / TO_FLOAT / TO_CHAR(n)` | `CAST(… AS INT/DECIMAL(p,s)/DOUBLE/STRING)` | `TO_INTEGER` truncates; use `TRY_CAST` for dirty data |
| `MD5(s)` / `CRC32` / `SHA256` | `MD5(s)` / `CRC32` / `SHA2(s, 256)` | hash the *same* NULL-normalized concatenation on both sides |
| `:LKP.lkp_name(args)` | column from a left `join` (Step 2) | |
| `ERROR('msg')` / `ABORT('msg')` | `RAISE_ERROR('msg')` or route to an error table | |
| `$$PARAM`, `$PMxxx` | `env_config` operator (Step 6) | |
| `SETVARIABLE / SETMAXVARIABLE` | MANUAL: state table + job parameter | |

---

## Step 4: Semantics that silently break conversions

1. **Router.** Each row is tested against *every* group and lands in all matching groups. The DEFAULT group gets rows matching none. In the tested sample, 158 of 7,482 lines went to two targets. A CASE/if-else chain loses them.
2. **NULL concatenation.** `'A' || NULL = 'A'` in Informatica, `NULL` in Spark. Wrap each operand in `COALESCE(x,'')`, especially inside hash/MD5 change detection.
3. **Joiner outer types are named from the master's point of view.** *Master Outer* keeps all **detail** rows, *Detail Outer* keeps all **master** rows. Check which source is the master (`PORTTYPE` contains `MASTER`).
4. **Variable ports** are evaluated top to bottom after input ports and before output ports, and they **keep their value across rows**. `v_PREV = CURR` / running totals / "same key as previous row" are row-order dependent. Convert them to `sql` window functions (`LAG`, `SUM OVER`) with an explicit `ORDER BY` (from the Sorter or SQ sorted ports). Stateless variable ports (helpers) are inlined into the output expression. A **counter that resets** (consecutive days out of stock, reset when stock > 0) is gaps-and-islands: `grp = SUM(CASE WHEN on_hand > 0 THEN 1 ELSE 0 END) OVER (PARTITION BY sku, loc ORDER BY d ROWS UNBOUNDED PRECEDING)`, then `ROW_NUMBER() OVER (PARTITION BY sku, loc, grp ORDER BY d) - 1` (verified, sample 08, 6,526 rows incl. missing days). A **sliding time window** per key (redemptions in the last 24 h) is not row-order dependent: self-join with `t1.ts BETWEEN t0.ts - INTERVAL 24 HOURS AND t0.ts`, then aggregate (sample 09).
5. **Aggregator pass-through ports** return the last row of the group (arbitrary without Sorted Input). Group by functionally dependent columns, or say which row you pick.
6. **Lookup multiple matches.** *Use First/Last Value* follows the lookup cache order (lookup ports ascending). Reproduce it with ROW_NUMBER over those ports. *Report Error* means duplicates were a failure, so add a uniqueness check.
7. **Rank ties** share a RANKINDEX and skip the next (SQL `RANK`). **Open question: does a tie at the cutoff return more than N rows?** The Nov skill said "at most N rows per group (the cache holds N rows)"; two Dec 2026 tests (samples 08, 09) assumed "every row with RANK ≤ N", and public sources contradict each other. Do not guess: count the rows per group in the **last production target extract** (or run the session on a tied fixture). More than N in any group → `RANK() <= N`; never more than N → `ROW_NUMBER() <= N` with a deterministic tie-breaker. Use `RANK()` for the index in both cases and say which rule you applied in the note. IDMC Rank: same check.
8. **Sequence Generator** values depend on row order. Use `ROW_NUMBER() OVER (ORDER BY <deterministic key>)`, start from the persisted Current Value (or `MAX(sk)+1` from the target), and tell the user surrogate keys will not be byte-identical to an Informatica rerun.
9. **Decimal precision.** Oracle NUMBER and Informatica decimals are exact. Spark DOUBLE sums drift and flip `ROUND(…, 2)` at `.xx5` boundaries. In testing, 6 of 380 rows were 0.01 off until the inputs were cast to `DECIMAL(p,s)` before `SUM`. Cast money columns to `DECIMAL` whenever the totals are compared to the cent.
10. **Strings and CHAR.** CHAR ports are blank-padded in Oracle, and comparisons behave differently with trailing spaces. `TRIM` before comparing.
11. **Case-sensitive string comparison** (Rank, Sorter, Lookup) defaults differ per session. Spark is case-sensitive.
12. **Filter / Router conditions that evaluate to NULL** drop the row (Filter) or skip the group (Router). `COALESCE(cond, false)` keeps that behaviour explicit in DEFAULT conditions.
13. **Treat source rows as Data driven** + Update Strategy: the target is written row by row. Use Output merge, or model the final target state (Step 7).
14. **INITCAP** word boundaries differ (Step 3). Sample 06: 40 of 500 customer names failed with Spark `INITCAP`.
15. **Decimal division order.** `MARGIN / ACTUAL * 100` in Spark first rounds the quotient to the result scale (often 6 digits) and only then multiplies, so `ROUND(…, 2)` can flip at a boundary (33.96 vs 33.95 in sample 06). Informatica high-precision mode keeps 28 digits. Write `MARGIN * 100 / ACTUAL`.
16. **MEDIAN / PERCENTILE / AVG return DOUBLE.** Midpoints such as 9.255 become 9.25499… and round down (59 of 1,595 rows in sample 06). Cast to `DECIMAL(38,9)` before `ROUND`.
17. **Join `match_case` defaults to false** in Join 4.0.0: string keys are compared as `UPPER(TRIM())`. Informatica Joiner/Lookup comparisons are exact (and CHAR ports are padded), so set `match_case: true` on every converted join and trim explicitly where the source did.
18. **Window frames.** `SUM(x) OVER (PARTITION BY k ORDER BY d)` uses a RANGE frame: rows with the same `d` are summed together. A variable-port running total adds row by row: use `ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW` and a unique tie-breaker in ORDER BY (Multi-Row Formula's Running aggregate already works row by row).
19. **Sequence Generator connected to an Expression** consumes a value for every row that reaches it, even if an IIF ignores NEXTVAL. Check where NEXTVAL is connected (insert path only, or every row) before you write the ROW_NUMBER.
20. **Dynamic lookup cache within one load.** The cache is updated row by row, so a key that arrives several times in one feed is compared with its *previous occurrence*, not with the target. Replay it with a window over target rows (seq 0) + feed rows (feed order), compare each row's hash with `LAG(hash)`:
    ```sql
    WITH st AS (SELECT k, 0 AS seq, 1 AS is_seed, hash_of_tracked_ports AS h FROM target_lkp
                UNION ALL SELECT k, feed_seq, 0, hash_of_tracked_ports FROM feed),
    ev AS (SELECT *, LAG(h) OVER (PARTITION BY k ORDER BY seq) AS prev_h FROM st)
    SELECT f.*, CASE WHEN prev_h IS NULL THEN 1 WHEN prev_h <> h THEN 2 ELSE 0 END AS new_lookup_row
    FROM ev JOIN feed f ON f.feed_seq = ev.seq WHERE ev.is_seed = 0
    ```
    then Filter `new_lookup_row <> 0`, Unique (last per key, feed order DESC), Output merge. Sample 08: 186 INSERT / 1,939 UPDATE / 401 NOCHANGE, identical to the reference.
21. **JSON and other inferred sources are DOUBLE.** `read_files(format => 'json')` infers every number as DOUBLE. CAST money and rates to `DECIMAL(p,s)` **before any arithmetic** (not only before SUM, item 9), or `.x5` products round differently as soon as the target is not DECIMAL.
22. **Every branch carries the source filters** (see the fan-out row in Step 2).

---

## Step 5: Sources and targets

- **Relational sources** (Oracle, SQL Server, DB2, Teradata, …): use the UC table if the data has been migrated, or a **Lakehouse Federation** foreign catalog (`source` with `table_source: {tableName: foreign_cat.schema.table}`). Rewrite SQ overrides in Databricks SQL (`NVL`→`COALESCE`, `SYSDATE`→`CURRENT_TIMESTAMP()`, `ROWNUM`→`ROW_NUMBER()`/`LIMIT`, `(+)` outer joins → ANSI joins, `||` NULL semantics as above).
- **Flat files** on shared drives / FTP: land them in a UC Volume (`/Volumes/<cat>/<sch>/<vol>/...`) and read with `file_source` (`format: csv`, `header`, `delimiter`). Indirect file lists → read the folder with a glob.
- **Targets**: one `output` per target table. *Truncate target table option = YES* → overwrite (the default). Insert-only appends → `append` mode (UI) or model the full state. *Update else Insert* / *Update as Update* → `merge` mode keyed on the target key (UI), or compute the final state headless as below.

## Step 6: Parameters and variables

`$$PARAM` defaults, parameter files and `$PM` built-ins become one `env_config` `python` operator that returns a 1-row DataFrame (this pattern is tested):

```python
LOAD_DATE = "2026-10-31"   # $$LOAD_DATE from dim_customer.par
result = spark.createDataFrame([(LOAD_DATE,)], ["load_date"])
```

Consume it with `CROSS JOIN env_config` in a `sql` operator, or with a `join` (`cross_join: true`) + Prepare. A Filter or Prepare cannot read a job parameter by itself, so a runtime value in a filter needs the cross join or a `sql` node.

**Make it a job parameter, not a literal (verified Dec 2026, samples 07–09).** Read the value from the task's widget, with the parameter-file value as the fallback, and pass it per run with `notebook_task.base_parameters` (or `{{job.parameters.x}}` in a created job; `runs/submit` has no job-level `parameters`):

```python
try:
    LAST_EXTRACT_DATE = dbutils.widgets.get("last_extract_date")   # job / task parameter
except Exception:
    LAST_EXTRACT_DATE = "2026-10-31"                                # $$LAST_EXTRACT_DATE from wf_FIN.par
result = spark.createDataFrame([(LAST_EXTRACT_DATE,)], ["last_extract_date"])
```

The same pattern carries **worklet variables and session-instance parameters** (`$$WKLT_STORE_SCOPE`): one `base_parameters` entry per task. A workflow-level input that many tasks need can also go through a run-control table written by a first `sql_task` (`parameters: {p_as_of: …}`, file-based SQL with `:p_as_of`) and read with a scalar subquery.

**Persistent mapping variables / IDMC in-out parameters** (`SETMAXVARIABLE($$LAST_RUN_TS, …)`, `persistent: true`) need both sides:
- **read**: `env_config` from a watermark table (`process_name`, `last_run_ts`), and filter the source with it, upstream of every branch;
- **write back**: a job `sql_task` after the mapping task (`run_if: ALL_SUCCESS`, after the Decision if there is one) that only moves forward:
  ```sql
  MERGE INTO wm t USING (SELECT 'm_LOAD_EVENTS' AS p, MAX(txn_ts) AS mx FROM stg_events) s ON t.process_name = s.p
  WHEN MATCHED AND s.mx > t.last_run_ts THEN UPDATE SET t.last_run_ts = s.mx
  WHEN NOT MATCHED THEN INSERT (process_name, last_run_ts) VALUES (s.p, s.mx)
  ```
Without the write side the next run reloads the increment, and **a single-run validation cannot see it** (sample 09 baseline: every target matched, the watermark never moved). Test two consecutive runs.

## Step 7: Update Strategy and SCD targets

Designer has no row-level DD_UPDATE, but Output 4.0.0 has **merge**. Tested options:

- **Output merge (default for SCD1 / Update else Insert, verified headless in sample 06):** route inserts and updates exactly as the Router/Update Strategies do, give inserts their new keys (Sequence: Step 2), `combine` both paths, then `output` with `write_mode: merge` and `merge_keys` = the target primary key (generated `MERGE … ON t.k <=> s.k`, update all columns when matched, insert when not). Rows the mapping rejects (no change) never reach the Output. Reset the target to its pre-run state before you compare runs.
- **Final-state rebuild (SCD2, deletes):** compute the complete target table and overwrite it. SCD2 = existing rows with expirations applied + unchanged rows + new versions:
  1. Standardize the incoming rows (mapplet inlined), then hash the tracked attributes.
  2. Look up the current dimension rows (`current_flag = 'Y'`), hashed the same way.
  3. Set `change_flag` = NEW / CHANGED / NOCHANGE.
  4. New versions (`NEW` + `CHANGED`) get keys from the sequence logic, with `valid_from = load date`.
  5. Expire old versions by left-joining the dimension with the CHANGED keys and setting `valid_to = load_date - 1`, `current_flag = 'N'`.
  6. `combine` UNION ALL, then `output` overwrite. See `samples/05_very_complex_dim_customer_scd2`.
  (SCD2 also works as two merges: expire via merge on the surrogate key, append the new versions.)

DD_DELETE → final-state rebuild without those keys, or a separate SQL task (`MERGE … WHEN MATCHED THEN DELETE`). DD_REJECT rows → an `output` to a reject table.

## Step 8: Workflows, worklets and other containers → Lakeflow Jobs

One PowerCenter **workflow** = one Lakeflow Job. Each **session** = one task running the mapping's Designer file (`notebook_task` with the `.designer.ipynb` path). Read the whole folder first: the dependencies live in `WORKFLOWLINK`s, worklets, decisions and indicator files, not in the mappings.

**Task keys allow only letters, digits, `-` and `_`.** A flattened worklet task is `<worklet>__<task>` (double underscore), nested: `wklt_DIMS__wklt_COA__s_m_DIM_ACCOUNT`. A dot is rejected at submit time (`Task key ... contains an invalid character`).

| Informatica container / task | Databricks | Notes |
|---|---|---|
| Folder, **shared folder**, `SHORTCUT` | Shared objects become shared UDOs / UC functions, or are inlined per pipeline | resolve every shortcut (`REFOBJECTNAME`, `FOLDERNAME`) before converting; list them in the note |
| **Mapplet** (nested mapplets too) | inlined operators with a `mplt_<name>_` prefix, optionally inside a `group` named after the mapplet | a mapplet used in ≥ 2 pipelines → shared UDO |
| Reusable transformation | inline per pipeline (identical config) or shared UDO | |
| **Worklet** | flatten into the job: its tasks become job tasks; its links become `depends_on` | task key `<worklet>__<task>` |
| **Nested worklet** | flatten recursively | `<outer>__<inner>__<task>` (3 levels verified, sample 08); `{{tasks.<key>.values.x}}` works with these keys |
| Worklet variables / session-instance parameters | `notebook_task.base_parameters` per task, read with `dbutils.widgets.get` in `env_config` (Step 6) | never a literal in the Designer file |
| **Reusable session** used in several workflows | one Designer file, a task in each job (or a separate job called with a **Run Job** task) | session overrides per instance → task parameters |
| Session overrides (SQL override, Source Filter) | apply them in the conversion: they beat the mapping (verified sample 07: the session `BUDGET_VERSION` filter dropped 18 draft rows the mapping override kept) | |
| Session **Pre/Post SQL** | `sql_task` before/after the mapping task, or obsolete: say which (`TRUNCATE` = overwrite, `DELETE … WHERE 1=0` = nothing, `ANALYZE`/`DBMS_STATS` = predictive optimization) | |
| Session **Treat source rows as: Data driven** + Update Strategy | Output merge, or the final-state rebuild (Step 7): say which replaces it | |
| **Transaction Control** (commit/rollback per group) | MANUAL: one atomic Delta write per Output; if partial commits mattered (restartability), split the load per group with a `for_each_task` | note it, never drop it silently |
| Link condition `$s.PrevTaskStatus = SUCCEEDED` | `depends_on` + `run_if: ALL_SUCCESS` | |
| Link condition `$s.PrevTaskStatus = FAILED` | a failure task with `run_if: AT_LEAST_ONE_FAILED` | **transitive:** a dependency that was skipped because something further up failed (UPSTREAM_FAILED) counts as failed, so the task also fires when its own predecessor never ran. Use **one** failure task per branch (depending on all its links) and say so (sample 08) |
| **Decision** task | `condition_task` on a task value, branches with `depends_on: [{"task_key": "<dec>", "outcome": "true" \| "false"}]` | a condition task holds **one** comparison. Compound decisions (`$s.TgtFailedRows = 0 AND $$ERR_RATIO < 0.02`) → compute the boolean upstream and compare it with `"true"`. Task values come from a **python** task or a `python` operator at the end of the Designer file (`dbutils.jobs.taskValues.set`); a `sql_task` cannot set one. Both branches verified (samples 07–09) |
| Status-only decision (`$s.Status = SUCCEEDED`) | `run_if` | |
| **Assignment** task | task value (`dbutils.jobs.taskValues.set`) from a python task, or a job parameter | persistent workflow variables → a state table |
| **Event Wait** for a file from outside | production: job **file arrival trigger** on the Volume directory (`trigger.file_arrival.url`, set with `jobs create/reset`, not available in `runs/submit`); in one run: a notebook that polls `dbutils.fs.ls(path)` with a timeout | file arrival has no file-name pattern: check the name in the first task |
| **Event Raise / Event Wait inside one workflow** | `depends_on` from the waiting task to the raising task (+ optional `sql_task` `assert_true(EXISTS …)` check) | the indicator file itself is not needed |
| **Cross-workflow dependency** (workflow B waits for A's indicator file) | B: **table update trigger** on A's targets (`trigger.table_update`), or A ends with a **Run Job** task for B | verified with an indicator poll in sample 07 |
| **Command** task (shell: touch, check scripts) | shell does not run as a Lakeflow task: re-implement the check as a `sql_task` (`assert_true`, `read_files(…, format => 'binaryFile')` to count files) or a notebook (`dbutils.fs.put` for a done-file) | mark "replaces shell command <x>" in the task description |
| **Email** task in the middle of a branch | job notifications are **job-level only** (on start/success/failure): use a `sql_task` that inserts an alert row (picked up by a SQL alert) or a notebook / Notifications operator on that branch | keep job `email_notifications.on_failure` for run-level alerts |
| On Success / On Failure E-mail of a session | job / task `email_notifications` | |
| **Timer** task (relative wait) | python notebook `time.sleep(<param>)`; absolute time → job schedule | no timer task exists |
| "Fail parent if this task fails" | default behaviour: a failed task fails the job run | |
| Concurrent execution, Scheduler | job settings: `max_concurrent_runs`, `schedule.quartz_cron_expression` + `timezone_id` | `jobs create`, not `runs/submit` |
| Parameter file | job parameters → `base_parameters` / `env_config` (Step 6) | |
| Commit interval, DTM buffer, partitions, pushdown optimization | not needed (serverless, atomic Delta writes) | |

### IDMC taskflow steps

| Taskflow step | Lakeflow | Verified (sample 09) |
|---|---|---|
| Start / End | nothing | |
| Data Task / mapping task | `notebook_task` on the Designer file | yes |
| Task **On Error: Ignore** | downstream tasks `run_if: ALL_DONE` | yes |
| Task **On Error: Custom error handling** | `sql`/python task `run_if: AT_LEAST_ONE_FAILED` (log, clean up) | not forced |
| **Decision** on a task output (`$mt_x.output.Success_Target_Rows > 0`) | python task publishes the count as a task value → `condition_task` `GREATER_THAN` `{{tasks.<t>.values.<k>}}` `0` → `depends_on` `outcome` | yes (the published count approximates `Success_Target_Rows`: say how you count) |
| **Jump** forward | an outcome branch of the condition task | yes |
| Jump backward (retry loop) | task `max_retries`, or redesign: a DAG has no loops | no |
| **Parallel Paths** | tasks with the same `depends_on` | yes |
| **Wait** (barrier) | `depends_on` on every awaited task | yes |
| **Subtaskflow** | flatten when used once and it needs the parent's parameters; `run_job_task` to its own job when reused or scheduled separately: say which | flattened |
| **Command Task** step | notebook (state the replaced command) | yes |
| **Notification Task** | job `email_notifications`, or an alert row / notebook on the branch | yes |
| Taskflow **input parameter** | job parameter → `base_parameters`, or a run-control table written by the first `sql_task` | yes |
| **File Listener** start | `trigger.file_arrival` on the Volume directory (`jobs create`) | not applied |

**Job spec gotchas (verified Dec 2026):**
- `sql_task` needs a workspace **SQL file** (`"sql_task": {"file": {"path": "<dir>/check.sql"}, "warehouse_id": …}`); inline query text is rejected ("SQL entity could not be found"). Import it as a FILE: keep the `.sql` extension, no `-- Databricks notebook source` header, and check `databricks workspace get-status` shows `FILE` (with a notebook header, `--format AUTO` creates a NOTEBOOK and the task fails with "Unable to fetch SQL file").
- Notebook paths must match what `databricks workspace list` shows (a `.py` imported as a file keeps its extension; a notebook does not).
- `runs/submit` (one-off test runs) has no job `parameters`, `trigger`, `schedule` or `max_concurrent_runs`: test with `base_parameters`, then create the real job with `jobs create`.

Job JSON for the sample 06 workflow (worklets flattened, decision = `run_if`, reusable session = one task, the month-close workflow = a second job with a table update trigger on `fact_sales`):

```json
{"name": "wf_RETAIL_EDW_NIGHTLY",
 "trigger": {"file_arrival": {"url": "/Volumes/<cat>/<sch>/landing/indicators/"}},
 "parameters": [{"name": "load_date", "default": "2026-10-31"}],
 "tasks": [
  {"task_key": "wklt_STAGE_AND_DIMS__s_m_STG_SALES",         "notebook_task": {"notebook_path": "<dir>/m_STG_SALES.designer.ipynb", "base_parameters": {"load_date": "{{job.parameters.load_date}}"}}},
  {"task_key": "wklt_STAGE_AND_DIMS__s_m_DIM_CUSTOMER_SCD1", "notebook_task": {"notebook_path": "<dir>/m_DIM_CUSTOMER_SCD1.designer.ipynb"}},
  {"task_key": "wklt_FACTS__s_m_FACT_SALES", "run_if": "ALL_SUCCESS", "notebook_task": {"notebook_path": "<dir>/m_FACT_SALES.designer.ipynb"},
   "depends_on": [{"task_key": "wklt_STAGE_AND_DIMS__s_m_STG_SALES"}, {"task_key": "wklt_STAGE_AND_DIMS__s_m_DIM_CUSTOMER_SCD1"}]},
  {"task_key": "wklt_MARTS__s_m_AGG_STORE_KPI", "notebook_task": {"notebook_path": "<dir>/m_AGG_STORE_KPI.designer.ipynb"},
   "depends_on": [{"task_key": "wklt_FACTS__s_m_FACT_SALES"}]}],
 "email_notifications": {"on_failure": ["edw-support@retail.example"]}}
```

A Decision with two branches (sample 07, both outcomes verified):

```json
{"task_key": "dec_DQ_GATE", "depends_on": [{"task_key": "wklt_STAGE__asg_GATE"}],
 "condition_task": {"op": "EQUAL_TO", "left": "{{tasks.wklt_STAGE__asg_GATE.values.gate_ok}}", "right": "true"}},
{"task_key": "wklt_FACTS__s_m_FACT_GL", "depends_on": [{"task_key": "dec_DQ_GATE", "outcome": "true"}], "notebook_task": {"notebook_path": "<dir>/m_FIN_FACT_GL_BALANCE.designer.ipynb"}},
{"task_key": "eml_DQ_FAILED", "depends_on": [{"task_key": "dec_DQ_GATE", "outcome": "false"}], "sql_task": {"file": {"path": "<dir>/ctl/eml_dq_failed.sql"}, "warehouse_id": "<wh>"}}
```

## Step 9: Output (always)

Every Informatica target becomes an `output` operator writing a UC Delta table. Map target port names with a final `transform` (`tgt_map_*`), so column names match the target definition exactly. Keep the Informatica name in the operator description.

## Step 10: Validation (required)

1. Get expected output: target table extract from the last Informatica run (same input snapshot), or an independent reference computation.
2. Upload it to a Volume. Compare it **as sets**, in both directions, outside the data flow:

```sql
WITH a AS (SELECT <cols normalized> FROM cat.sch.actual),
     e AS (SELECT <cols normalized> FROM read_files('/Volumes/.../expected.csv', format => 'csv', header => true))
SELECT (SELECT COUNT(*) FROM a)                                   AS actual_rows,
       (SELECT COUNT(*) FROM e)                                   AS expected_rows,
       (SELECT COUNT(*) FROM (SELECT * FROM a EXCEPT ALL SELECT * FROM e)) AS only_in_actual,
       (SELECT COUNT(*) FROM (SELECT * FROM e EXCEPT ALL SELECT * FROM a)) AS only_in_expected
```

   Normalize (rules from the Dec 2026 tests):
   - numerics: `ROUND(CAST(CAST(x AS DOUBLE) AS DECIMAL(38,9)), 2)`. The DECIMAL(38,9) step removes binary float noise (30.0049999999999 vs 30.005), which otherwise shows up as false 0.01 differences at `.xx5`; a real 0.01 difference still fails;
   - timestamps: `DATE_FORMAT(x, 'yyyy-MM-dd HH:mm:ss')`, to the **second** (`CAST(x AS DATE)` hides time-of-day and window-boundary bugs); dates: `CAST(x AS DATE)`;
   - strings: `COALESCE(NULLIF(CAST(x AS STRING), ''), '<null>')` (a CSV extract cannot tell `''` from NULL); compare `''` vs NULL strictly only when the target contract needs it;
   - exclude `_rescued_data`. Expected CSVs with JSON inside a field: write them with a backslash escape, or read with `escape => '"'` (the default escape is backslash: doubled quotes give NULL `from_json`, silently).
3. Report row counts and mismatches per target. Fix and re-run until both differences are 0. For surrogate keys, compare with the documented ordering rule (Step 4.8).
4. Validate each target after a **clean run of its upstream mappings** (a failed upstream mapping makes a correct downstream mapping look wrong: sample 08, 72 rows), re-upload the expected files after every change of the reference, and run **two consecutive runs** for incremental loads (watermark write-back, Step 6).
5. Validate every branch of a Decision (force the FALSE branch with a parameter) and every DEFAULT/reject target's row count.

## Step 11: Layout

x grows with dependency depth (≈ 300 px per step), and parallel branches stack on y (≈ 155 px). Put the `readme` note at the top-left: source mapping name, an Informatica → Designer table, parameters and MANUAL items. `designer_gen.py` lays this out automatically.

---

## Samples (all executed in a workspace and validated row-for-row)

| Sample | Mapping | Patterns | Designer operators | Result |
|---|---|---|---|---|
| `01_simple_customer_clean` | m_LOAD_CUSTOMER_CLEAN | SQ → Expression (INITCAP, IIF/ISNULL default, IS_DATE + 2 date formats, `\|\|`) → Filter | 5 | 315/315 rows match |
| `02_medium_sales_by_customer_month` | m_SALES_BY_CUSTOMER_MONTH | SQ Source Filter, Joiner (master/detail), variable port, TO_CHAR, Aggregator + ROUND | 8 | 1,741/1,741 |
| `03_medium_order_line_router` | m_ORDER_LINE_ROUTER | connected Lookup, IIF/DECODE, **Router with overlapping groups**, 3 targets | 13 | 636 + 2,120 + 4,884 rows match (158 rows in 2 groups) |
| `04_complex_top_products_per_store` | m_TOP_PRODUCTS_PER_STORE | Joiner, Lookup, Aggregator, **Rank (ties)**, **unconnected :LKP**, Sorter + Sequence | 16 | 36/36 |
| `05_very_complex_dim_customer_scd2` | m_DIM_CUSTOMER_SCD2 | **mapplet**, MD5 change detection, Lookup SQL override, Router NEW/CHANGED, shared Sequence, 2 Update Strategies (insert + expire), `$$LOAD_DATE`, session Pre/Post SQL + email | 18 | 464/464 (52 expired, 152 new versions) |
| `06_extreme_wf_retail_edw_nightly` | **workflow** wf_RETAIL_EDW_NIGHTLY + wf_RETAIL_MONTH_CLOSE: 2 folders (shared folder + 4 shortcuts), nested mapplet, reusable Expression, 4 interdependent mappings, 3 worklets (1 nested), reusable session in 2 workflows, Event Wait / Decision / Command / Assignment / Email, parameter file | 3-feed Union, Master Outer, range Lookup + Use Last Value, 4 unconnected `:LKP` fallbacks, overlapping Router + DEFAULT, MD5 SCD1 → Output **merge**, Sequence on the insert path, variable-port running totals, sorted Aggregator with conditional aggregates and last-row ports, Rank top/bottom, Normalizer, Full Outer | 47 + 20 + 14 + 15, one Lakeflow Job | **9/9 targets row-for-row** (baseline with the Nov-2 skill: 6/9; fixed: INITCAP, MEDIAN double, decimal division) |
| `07_wf_fin_gl_month_close` (Dec 2026) | **workflow** wf_FIN_GL_MONTH_CLOSE + wf_FIN_GL_REOPEN: shared folder + shortcuts, nested mapplet (FX triangulation), 5 interdependent mappings, nested worklets, Decision (compound) with TRUE/FALSE branches, Event Wait, Timer, Command, Email, Assignment, cross-workflow indicator, `$$LAST_EXTRACT_DATE` job parameter | fixed-width + indirect files, Normalizer (12 periods), SCD2 with parent-child self-join + MD5 + Sequence + **DD_DELETE**, Lookup Report Error, sorted Aggregator pass-through, running YTD, overlapping Router + DEFAULT, intercompany anti-join, Rank, SQL transformation, **Java → inline operator** | 119 in 5 files, one job | baseline 12/13 → **13/13** (inner Joiner has no unmatched output) |
| `08_wf_scm_inventory_replenishment` (Dec 2026) | **workflow** with 3-level nested worklets, worklet variables, Decision on a task value, `PrevTaskStatus = FAILED` branch, Event Raise/Wait, Timer, Command, Email | **dynamic lookup cache**, range Lookup Use First Value, SQL override WHERE + ORDER BY, Sorted Joiner Detail/Master Outer, self-join, OOS streak (variable ports), conditional aggregates + MEDIAN + PERCENTILE, Rank ties, **XML Parser**, **Stored Procedure → UC function**, DD_REJECT | 52 + sources/outputs in 6 files | baseline 4/11 → **11/11** (dynamic cache, TRUNC(number), XML whitespace, Rank ties) |
| `09_idmc_loyalty` (Dec 2026) | **IDMC CDI** export (mapping JSON, MTT, TASKFLOW.xml): taskflow with parallel paths, Decision on `Success_Target_Rows`, Jump, Wait, Subtaskflow, Command, Notification, On Error Ignore/Custom, input parameter | **Hierarchy Parser**, Structure Parser, Hierarchy Builder, **Data Masking**, shared mapplet, Lookup Return any/all, in-out `$$LastRunTime` + SETMAXVARIABLE write-back, SCD2, points expiry, 24 h fraud window, Rank, Normalizer, dynamic field rules, REST (mocked) | 107 in 7 files, one job | baseline 9/11 → **11/11** (+ watermark now advances) |

`gen_test_samples.py` regenerates the five POWERMART XML files. Each sample folder holds the source `.xml` and the converted `.designer.ipynb`. Samples 06–09 also hold `tools/` (source, data and an independent expected-output generator with Informatica semantics, build, job, validation), the specs, the job JSON, and `LEARNINGS.md` (07–09: every baseline failure with evidence and fix). Data and expected CSVs are regenerated by the tools (seeded), not stored.
