#!/usr/bin/env python3
"""Writes an unzipped Dataiku DSS project export for DEMAND_PLANNING (synthetic grocery demand forecast).
Usage: gen_source.py OUTDIR   -> OUTDIR/DEMAND_PLANNING/{params.json, variables.json, datasets/, recipes/, scenarios/}

The shape follows the DSS export layout used in the skill samples (datasets/<name>.json, recipes/<name>.json plus
payload file .shaker/.join/.grouping/.window/.pivot/.split/.vstack/.topn/.distinct/.sort/.sampling/.sql/.py).
Payload field names follow the DSS export conventions as far as the skill samples show them; anything not
shown in the samples (distinct/sort/sampling payloads, shared dataset, editable dataset, partition
dependency block, teams reporter) is a best-effort DSS-shaped stand-in and is listed in LEARNINGS.md.
"""
import json
import os
import sys

PROJECT = "DEMAND_PLANNING"
CONN = "dwh_snowflake_demand"
SCHEMA = "DEMAND"
ZONES = {
    "Ingest": ["sales_raw", "stores_raw", "promo_calendar", "MASTERDATA.products_curated", "closed_store_days"],
    "Clean": ["sales_clean", "tender_long", "tender_pivot", "stores_clean", "stores_dedup", "distinct_sku_channel"],
    "Features": ["sales_enriched", "sales_open", "sort_open", "weekly_store_sku", "weekly_demand_features",
                 "store_28d", "split_web", "split_store", "split_big", "split_other", "channel_stack",
                 "train_sales", "holdout_sales", "top_skus_per_store", "sample_audit"],
    "Publish": ["baseline_forecast", "store_week_rollup", "promo_lift"],
}


def w(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        if isinstance(obj, str):
            f.write(obj)
        else:
            json.dump(obj, f, indent=2)
            f.write("\n")


def managed_ds(name, tags, partitioning=None, comment=""):
    d = {
        "type": "Snowflake", "managed": True, "formatType": None,
        "params": {"connection": CONN, "mode": "table", "schema": SCHEMA, "table": name.upper()},
        "schema": {"columns": [], "userModified": False},
        "tags": tags, "description": comment,
    }
    if partitioning:
        d["partitioning"] = partitioning
    return d


def src_csv(name, path, cols, tags=("source",), comment=""):
    return {
        "type": "Filesystem", "managed": False, "formatType": "csv",
        "formatParams": {"separator": ",", "quoteChar": "\"", "escapeChar": "\\", "parseHeaderRow": True,
                         "skipRowsBeforeHeader": 0, "style": "excel", "charset": "utf8"},
        "params": {"connection": "fs_landing_demand", "path": f"/landing/demand/{name}/", "pattern": f"{name}.*\\.csv"},
        "schema": {"columns": [{"name": c, "type": t} for c, t in cols], "userModified": False},
        "tags": list(tags), "description": comment,
    }


def shared_ds(name, project, src_name):
    return {
        "type": "Shared", "managed": False, "formatType": None,
        "params": {"sourceProjectKey": project, "sourceDatasetName": src_name, "exposedObject": True},
        "schema": {"columns": [
            {"name": "sku_num", "type": "int"}, {"name": "sku_code", "type": "string"},
            {"name": "product_name", "type": "string"}, {"name": "category", "type": "string"},
            {"name": "list_price", "type": "string"}, {"name": "brand", "type": "string"},
            {"name": "supplier_code", "type": "string"}], "userModified": False},
        "tags": ["shared", "masterdata"],
        "description": f"Shared from project {project} (exposed object). Referenced as {project}.{src_name}.",
    }


def editable_ds(name, cols):
    return {
        "type": "Inline", "managed": True, "formatType": None,
        "params": {"editable": True, "editableBy": "PLANNING_TEAM", "rows": f"data/{name}.csv"},
        "schema": {"columns": [{"name": c, "type": t} for c, t in cols], "userModified": True},
        "tags": ["editable", "promo"], "description": "Promo calendar overrides maintained in the DSS editor.",
    }


def day_part():
    return {"dimensions": [{"name": "day", "type": "time", "timeUnit": "DAY"}], "files": []}


def week_part():
    return {"dimensions": [{"name": "week", "type": "time", "timeUnit": "ISOWEEK"}], "files": []}


DATASETS = {
    "sales_raw": src_csv("sales_raw", "", [
        ("order_id", "string"), ("line_no", "int"), ("store_code", "string"), ("sku_raw", "string"),
        ("channel", "string"), ("status", "string"), ("sale_ts", "string"), ("receipt_ts", "string"),
        ("qty", "int"), ("unit_price", "string"), ("discount_amt", "string"), ("promo_code", "string"),
        ("tender_cash", "string"), ("tender_card", "string")], comment="POS line export, one folder per day."),
    "stores_raw": src_csv("stores_raw", "", [
        ("store_code", "string"), ("store_name", "string"), ("region", "string"), ("format", "string"),
        ("open_date", "string"), ("active_flag", "string")]),
    "closed_store_days": src_csv("closed_store_days", "", [("store_code", "string"), ("closed_day", "string")]),
    "promo_calendar": editable_ds("promo_calendar", [
        ("promo_id", "int"), ("sku_num", "int"), ("promo_start", "date"), ("promo_end", "date"),
        ("promo_type", "string"), ("promo_pct", "string")]),
    "MASTERDATA.products_curated": shared_ds("MASTERDATA.products_curated", "MASTERDATA", "products_curated"),
}
for n in ["sales_clean", "tender_long", "tender_pivot", "stores_clean", "stores_dedup", "distinct_sku_channel",
          "sales_enriched", "sales_open", "sort_open", "weekly_store_sku", "split_web", "split_store", "split_big",
          "split_other", "channel_stack", "train_sales", "holdout_sales", "top_skus_per_store", "sample_audit",
          "baseline_forecast", "store_week_rollup", "promo_lift"]:
    DATASETS[n] = managed_ds(n, ["intermediate"] if n in ("tender_long", "stores_clean", "sort_open") else ["output"])
DATASETS["sales_raw"]["partitioning"] = day_part()
DATASETS["sales_clean"] = managed_ds("sales_clean", ["output", "partitioned"], day_part(),
                                     "Clean POS lines, partitioned by day. Consumed by store_28d and distinct_sku_channel.")
DATASETS["sales_clean"]["tags"] = ["output", "partitioned"]
DATASETS["store_28d"] = managed_ds("store_28d", ["output", "partitioned"], day_part(),
                                   "Rolling 28-day store KPIs per calendar day partition.")
DATASETS["weekly_demand_features"] = managed_ds("weekly_demand_features", ["output", "partitioned"], week_part(),
                                                "Weekly demand features per SKU and store, partitioned by ISO week.")
DATASETS["weekly_store_sku"]["tags"] = ["output"]
DATASETS["sales_enriched"]["tags"] = ["output"]
DATASETS["tender_long"]["tags"] = ["intermediate"]
DATASETS["sales_open"]["tags"] = ["output"]
DATASETS["promo_lift"]["tags"] = ["output", "publish"]
DATASETS["baseline_forecast"]["tags"] = ["output", "publish"]
DATASETS["store_week_rollup"]["tags"] = ["output", "publish"]


def item(ref):
    return {"ref": ref, "deps": []}


def rec(name, rtype, inputs, outputs, params=None, payload_ext=None, partitioning=None, deps=None):
    r = {
        "type": rtype, "neverRecomputeExistingPartitions": False,
        "inputs": {"main": {"items": [item(i) for i in inputs]}},
        "outputs": {"main": {"items": [item(o) for o in outputs]}},
        "params": params or {}, "customMeta": {"kv": {}}, "versionTag": {"versionNumber": 1},
    }
    if partitioning:
        r["partitioning"] = partitioning
    if deps:
        r["partitionDependencies"] = deps
    return r, payload_ext


def step(stype, params, name=None, disabled=False):
    s = {"preview": False, "metaType": "PROCESSOR", "disabled": disabled, "type": stype, "params": params,
         "alwaysShowComment": False}
    if name:
        s["name"] = name
    return s


def group(name, steps, disabled=False):
    return {"metaType": "GROUP", "name": name, "disabled": disabled, "steps": steps, "preview": False}


def shaker(steps):
    return {"columnsSelection": {"mode": "ALL"}, "explorationSampling": {"selection": {"maxRecords": 10000}},
            "origin": "PREPARE_RECIPE", "steps": steps}


def col(c, appl="SINGLE_COLUMN"):
    return {"appliesTo": appl, "columns": [c]}


STORE_CODE_STEPS = group("normalize_keys", [
    step("StringTransformer", {**col("store_code"), "mode": "TRIM"}),
    step("StringTransformer", {**col("store_code"), "mode": "TO_UPPER"}),
    step("StringTransformer", {**col("sku_raw"), "mode": "TRIM"}),
    step("StringTransformer", {**col("channel"), "mode": "TRIM"}),
    step("StringTransformer", {**col("status"), "mode": "TRIM"}),
    step("StringTransformer", {**col("sku_raw"), "mode": "TO_LOWER"}, disabled=True),        # disabled: would break the sku join
    step("FillEmptyWithValue", {**col("promo_code"), "value": "UNASSIGNED"}, disabled=True),  # disabled: NONE is the rule
])

CHANNEL_PAIRS = [
    ("web", "WEB"), ("online", "WEB"), ("app", "WEB"), ("mobile", "WEB"), ("store", "STORE"), ("kiosk", "STORE"),
    ("pos", "STORE"), ("drive", "DRIVE"), ("delivery", "DELIVERY"), ("b2b", "B2B"), ("catering", "B2B"), ("call", "CALL"),
]

CLEAN_SALES = shaker([
    STORE_CODE_STEPS,
    step("FilterOnValue", {"appliesTo": "SINGLE_COLUMN", "columns": ["status"], "mode": "KEEP_ROW",
                           "matchingMode": "SUBSTRING", "values": ["complet"], "normalizationMode": "LOWERCASE"}),
    step("FilterOnValue", {"appliesTo": "SINGLE_COLUMN", "columns": ["sku_raw"], "mode": "KEEP_ROW",
                           "matchingMode": "PATTERN", "values": ["\\s*sku-\\d{5}\\s*"], "normalizationMode": "LOWERCASE"}),
    step("RegexpExtractor", {**col("sku_raw"), "regex": "(\\d{5})", "outputColumn": "sku_digits", "group": 1}),
    step("CreateColumnWithGREL", {"expression": "toNumber(sku_digits)", "column": "sku_num"}),
    step("FindReplace", {"appliesTo": "SINGLE_COLUMN", "columns": ["channel"], "output": "channel",
                         "matching": "FULL_STRING", "normalization": "LOWERCASE",
                         "mapping": [{"from": a, "to": b} for a, b in CHANNEL_PAIRS], "stopAfterFirstMatch": True}),
    step("FillEmptyWithValue", {**col("channel"), "value": "UNKNOWN"}),
    step("ColumnSplitter", {"column": "store_code", "separator": "-", "outputColumns": ["region_code", "store_num"]}),
    step("CreateColumnWithGREL", {"expression": "if(isBlank(discount_amt), 0, 1)", "column": "has_disc"}),
    step("FillEmptyWithValue", {**col("qty"), "value": "0"}),
    step("FillEmptyWithValue", {**col("discount_amt"), "value": "0"}),
    step("DateParser", {**col("sale_ts"), "formats": ["yyyy-MM-dd HH:mm:ss", "dd.MM.yyyy HH:mm", "yyyy-MM-dd'T'HH:mm:ssXXX"],
                        "timezone": "Europe/Berlin", "keepOriginal": False}),
    step("RemoveRowsOnEmpty", {**col("sale_ts")}),
    step("DateParser", {**col("receipt_ts"), "formats": ["yyyy-MM-dd HH:mm:ss"], "timezone": "Europe/Berlin",
                        "keepOriginal": False}),
    step("DateDifference", {"column1": "receipt_ts", "column2": "sale_ts", "unit": "DAYS", "outputColumn": "days_to_receipt"}),
    step("CreateColumnWithGREL", {"expression": "toDate(sale_ts)", "column": "day"}),
    step("CreateColumnWithGREL", {"expression": "datePart(day, 'dayofweek')", "column": "dow_iso"}),
    step("CreateColumnWithGREL", {"expression": "inc(day, -(datePart(day, 'dayofweek') - 1), \"days\")", "column": "week_start"}),
    step("CreateColumnWithGREL", {"expression": "if(dow_iso >= 6, 1, 0)", "column": "is_weekend"}),
    step("CreateColumnWithGREL", {"expression": "substring(sku_raw, 0, 3)", "column": "sku_prefix"}),
    step("CreateColumnWithGREL", {"expression": "round((qty * unit_price - discount_amt) * 100) / 100", "column": "net_amount"}),
    step("FillEmptyWithValue", {**col("promo_code"), "value": "NONE"}),
    step("Unfold", {"column": "channel", "prefix": "ch_", "values": ["WEB", "STORE", "DRIVE", "DELIVERY", "B2B", "CALL", "pickup", "UNKNOWN"]}),
    step("ColumnsSelector", {"mode": "REMOVE", "columns": ["status", "sku_raw", "sku_digits"]}),
])

CLEAN_STORES = shaker([
    step("StringTransformer", {**col("store_code"), "mode": "TRIM"}),
    step("StringTransformer", {**col("store_code"), "mode": "TO_UPPER"}),
    step("StringTransformer", {**col("active_flag"), "mode": "TRIM"}),
    step("StringTransformer", {**col("active_flag"), "mode": "TO_UPPER"}),
    step("FillEmptyWithValue", {**col("active_flag"), "value": "N"}),
])

FOLD = shaker([
    step("FoldMultipleColumns", {"columns": ["tender_cash", "tender_card"], "keyColumnName": "tender_type",
                                 "valueColumnName": "tender_amount"}),
    step("ColumnsSelector", {"mode": "KEEP", "columns": ["order_id", "line_no", "store_code", "day", "tender_type", "tender_amount"]}),
])

PIVOT_TENDER = {
    "explicitIdentifiers": ["store_code", "day"],
    "keyColumns": ["tender_type"],
    "valueColumns": [{"column": "tender_amount", "type": "double", "sum": True, "avg": False, "min": False,
                      "max": False, "count": False}],
    "computeCount": True,
    "explicitValues": ["tender_cash", "tender_card"],
    "otherColumnsAggregation": "NONE",
}

DISTINCT_STORES = {"keys": ["store_code", "store_name", "region", "format", "open_date", "active_flag"],
                   "computeCount": True, "countColumnName": "count", "preFilter": {"enabled": False}}
DISTINCT_SKU_CHANNEL = {"keys": ["sku_num", "channel"], "computeCount": True, "countColumnName": "count",
                        "preFilter": {"enabled": False}}

JOIN_ENRICH = {
    "virtualInputs": [
        {"index": 0, "preFilter": {"enabled": True, "expression": "qty != 0"}},
        {"index": 1, "preFilter": {"enabled": True, "expression": "active_flag == 'Y'"}},
        {"index": 2}, {"index": 3},
    ],
    "joins": [
        {"table1": 0, "table2": 1, "type": "LEFT", "maxMatches": 1,
         "on": [{"column1": {"name": "store_code", "table": 0}, "column2": {"name": "store_code", "table": 1}, "type": "EQ"}]},
        {"table1": 0, "table2": 2, "type": "LEFT", "maxMatches": 1,
         "on": [{"column1": {"name": "sku_num", "table": 0}, "column2": {"name": "sku_num", "table": 2}, "type": "EQ"}]},
        {"table1": 0, "table2": 3, "type": "LEFT", "maxMatches": 1,
         "on": [
             {"column1": {"name": "sku_num", "table": 0}, "column2": {"name": "sku_num", "table": 3}, "type": "EQ"},
             {"column1": {"name": "day", "table": 0}, "column2": {"name": "promo_start", "table": 3}, "type": "GTE"},
             {"column1": {"name": "day", "table": 0}, "column2": {"name": "promo_end", "table": 3}, "type": "LTE"}]},
    ],
    "selectedColumns": (
        [{"name": c, "table": 0} for c in ["order_id", "line_no", "store_code", "region_code", "store_num", "sku_num",
                                           "channel", "sale_ts", "receipt_ts", "days_to_receipt", "day", "qty",
                                           "unit_price", "discount_amt", "has_disc", "net_amount", "promo_code",
                                           "dow_iso", "week_start", "is_weekend", "sku_prefix", "tender_cash", "tender_card",
                                           "ch_WEB", "ch_STORE", "ch_DRIVE", "ch_DELIVERY", "ch_B2B", "ch_CALL", "ch_pickup", "ch_UNKNOWN"]]
        + [{"name": "store_name", "table": 1}, {"name": "format", "table": 1},
           {"name": "product_name", "table": 2}, {"name": "category", "table": 2}, {"name": "list_price", "table": 2},
           {"name": "brand", "table": 2},
           {"name": "promo_id", "table": 3}, {"name": "promo_type", "table": 3}, {"name": "promo_pct", "table": 3}]),
    "computedColumns": [
        {"name": "price_gap", "expression": "unit_price - list_price", "type": "double"},
        {"name": "promo_flag", "expression": "if(isNull(promo_id), 0, 1)", "type": "int"},
    ],
    "postFilter": {"enabled": False},
}
JOIN_OPEN = {
    "virtualInputs": [{"index": 0}, {"index": 1}],
    "joins": [{"table1": 0, "table2": 1, "type": "LEFT_ANTI", "maxMatches": 1,
               "on": [{"column1": {"name": "store_code", "table": 0}, "column2": {"name": "store_code", "table": 1}, "type": "EQ"},
                      {"column1": {"name": "day", "table": 0}, "column2": {"name": "closed_day", "table": 1}, "type": "EQ"}]}],
    "selectedColumns": [{"name": "*", "table": 0}],
    "computedColumns": [], "postFilter": {"enabled": False},
}
SORT_OPEN = {"orders": [{"column": "sale_ts", "desc": False}, {"column": "order_id", "desc": False},
                        {"column": "line_no", "desc": False}], "preFilter": {"enabled": False}}

GROUP_WEEK = {
    "keys": [{"column": "sku_num"}, {"column": "store_code"}, {"column": "week_start"}],
    "globalCount": True, "countColumnName": "count",
    "values": [
        {"column": "net_amount", "type": "double", "sum": True, "avg": True, "min": False, "max": False,
         "count": False, "countDistinct": False, "first": False, "last": False, "concat": False, "stddev": True},
        {"column": "qty", "type": "int", "sum": True, "avg": False, "min": True, "max": True, "count": False,
         "countDistinct": False, "first": False, "last": False, "concat": False, "stddev": False},
        {"column": "unit_price", "type": "double", "sum": False, "avg": False, "min": False, "max": False,
         "count": False, "countDistinct": False, "first": True, "last": False, "concat": False, "stddev": False},
        {"column": "channel", "type": "string", "sum": False, "avg": False, "min": False, "max": False,
         "count": False, "countDistinct": False, "first": False, "last": True, "concat": False, "stddev": False},
        {"column": "order_id", "type": "string", "sum": False, "avg": False, "min": False, "max": False,
         "count": False, "countDistinct": True, "first": False, "last": False, "concat": False, "stddev": False},
        {"column": "promo_code", "type": "string", "sum": False, "avg": False, "min": False, "max": False,
         "count": False, "countDistinct": False, "first": False, "last": False, "concat": True, "stddev": False,
         "concatSeparator": "|"},
    ],
    "preFilter": {"enabled": False},
    "postFilter": {"enabled": True, "expression": "net_amount_sum > 0"},
    "computedColumns": [
        {"name": "has_promo", "expression": "if(promo_code_concat == 'NONE', 0, 1)", "type": "int"},
        {"name": "net_per_unit", "expression": "if(qty_sum == 0, 0, net_amount_sum / qty_sum)", "type": "double"},
    ],
}

WINDOW_WEEKLY = {
    "windows": [
        {"prefix": "", "enablePartitioning": True, "partitioningColumns": ["sku_num", "store_code"],
         "enableOrdering": True, "orders": [{"column": "week_start", "desc": False}],
         "rowNumber": False, "rank": False, "denseRank": False,
         "values": [
             {"column": "net_amount_sum", "fn": "lag", "offset": 1},
             {"column": "net_amount_sum", "fn": "lag", "offset": 2},
             {"column": "net_amount_sum", "fn": "lag", "offset": 52},
             {"column": "net_amount_sum", "fn": "lead", "offset": 1},
             {"column": "qty_sum", "fn": "sum", "frame": "UNBOUNDED_PRECEDING_CURRENT"},
             {"column": "week_start", "fn": "lagDiff", "offset": 1, "unit": "DAYS"},
         ]},
        {"prefix": "r4_", "enablePartitioning": True, "partitioningColumns": ["sku_num", "store_code"],
         "enableOrdering": True, "orders": [{"column": "week_start", "desc": False}],
         "frame": {"limitPreceding": 3, "limitFollowing": 0},
         "values": [{"column": "net_amount_sum", "fn": "avg"}]},
        {"prefix": "", "enablePartitioning": True, "partitioningColumns": ["store_code", "week_start"],
         "enableOrdering": True, "orders": [{"column": "net_amount_sum", "desc": True}],
         "rowNumber": False, "rank": True, "denseRank": True, "values": []},
    ],
    "postFilter": {"enabled": False},
}

PIVOT_NOTE = "pivot"
SPLIT_CHANNEL = {
    "mode": "FILTER",
    "rules": [
        {"expression": "channel == 'WEB'", "outputIndex": 0},
        {"expression": "channel == 'STORE' || channel == 'DRIVE'", "outputIndex": 1},
        {"expression": "net_amount >= 40", "outputIndex": 2},
    ],
    "defaultOutputIndex": 3, "dropOutputIndex": -1, "missingValueOutputIndex": 3,
}
SPLIT_HOLDOUT = {"mode": "RANDOM", "seed": "${rng_seed}", "percentages": [{"outputIndex": 0, "share": "${1 - holdout_fraction}"},
                                                                            {"outputIndex": 1, "share": "${holdout_fraction}"}],
                 "defaultOutputIndex": 0, "dropOutputIndex": -1}
VSTACK = {
    "mode": "CUSTOM",
    "columnsSelection": ["order_id", "line_no", "store_code", "sku_num", "day", "channel", "net_amount"],
    "addOriginColumn": True, "originColumnName": "source_split",
    "originColumnMapping": {"split_web": "WEB_SPLIT", "split_store": "STORE_SPLIT"},
    "inputOrder": ["split_web", "split_store"],
}
TOPN = {"firstRows": 3, "lastRows": 0, "keys": [{"column": "store_code"}, {"column": "week_start"}],
        "orders": [{"column": "net_amount_sum", "desc": True}, {"column": "sku_num", "desc": False}],
        "computeRowNumber": True, "rowNumberColumn": "top_rank", "retrievedColumnsMode": "ALL",
        "preFilter": {"enabled": False}}
SAMPLING = {"samplingMethod": "RANDOM_FIXED_RATIO", "ratio": "${sample_fraction}", "seed": "${rng_seed}"}

PARTITION_DEP_28 = {"mode": "RELATIVE_TO_TARGET", "dimension": "day",
                    "function": "Time range: last 28 days", "rangeFrom": -27, "rangeTo": 0, "unit": "DAY"}

# ------------------------------------------------------------------ recipes
RECIPES = []


def R(name, rtype, inputs, outputs, params=None, payload=None, ext=None, partitioning=None, deps=None):
    r, _ = rec(name, rtype, inputs, outputs, params, payload, partitioning, deps)
    RECIPES.append((name, r, payload, ext))


R("clean_sales", "shaker", ["sales_raw"], ["sales_clean"], payload=CLEAN_SALES, ext="shaker", partitioning=day_part())
R("fold_tenders", "shaker", ["sales_clean"], ["tender_long"], payload=FOLD, ext="shaker")
R("tender_pivot", "pivot", ["tender_long"], ["tender_pivot"], payload=PIVOT_TENDER, ext="pivot")
R("clean_stores", "shaker", ["stores_raw"], ["stores_clean"], payload=CLEAN_STORES, ext="shaker")
R("dedupe_stores", "distinct", ["stores_clean"], ["stores_dedup"], payload=DISTINCT_STORES, ext="distinct")
R("distinct_sku_channel", "distinct", ["sales_clean"], ["distinct_sku_channel"], payload=DISTINCT_SKU_CHANNEL, ext="distinct")
R("join_enrich", "join", ["sales_clean", "stores_dedup", "MASTERDATA.products_curated", "promo_calendar"],
  ["sales_enriched"], payload=JOIN_ENRICH, ext="join")
R("join_open", "join", ["sales_enriched", "closed_store_days"], ["sales_open"], payload=JOIN_OPEN, ext="join")
R("sort_open", "sort", ["sales_open"], ["sort_open"], payload=SORT_OPEN, ext="sort")
R("group_week", "grouping", ["sort_open"], ["weekly_store_sku"], payload=GROUP_WEEK, ext="grouping")
R("window_weekly", "window", ["weekly_store_sku"], ["weekly_demand_features"], payload=WINDOW_WEEKLY, ext="window",
  partitioning=week_part())
R("store_28d", "sql_query", ["sales_clean"], ["store_28d"], ext="sql", partitioning=day_part(), deps=PARTITION_DEP_28,
  payload="""-- SQL recipe (Snowflake dialect). Partition dependency: Time range last 28 days, relative to target partition.
-- DSS expands ${...} from project variables before execution.
WITH cal AS (
  SELECT DATEADD(day, seq4(), DATE '${min_order_date}') AS day
  FROM TABLE(GENERATOR(ROWCOUNT => DATEDIFF(day, DATE '${min_order_date}', DATE '${analysis_end}') + 1))
),
stores AS (SELECT DISTINCT store_code FROM DEMAND.SALES_CLEAN)
SELECT s.store_code,
       c.day,
       COALESCE(SUM(x.net_amount), 0)              AS net_28d,
       COUNT(DISTINCT x.order_id)                  AS orders_28d,
       COUNT(DISTINCT x.sku_num)                   AS skus_28d
FROM stores s
CROSS JOIN cal c
LEFT JOIN DEMAND.SALES_CLEAN x
       ON x.store_code = s.store_code
      AND x.day BETWEEN DATEADD(day, -27, c.day) AND c.day
GROUP BY s.store_code, c.day
""")
R("split_channel", "split", ["sales_open"], ["split_web", "split_store", "split_big", "split_other"],
  payload=SPLIT_CHANNEL, ext="split")
R("stack_channel", "vstack", ["split_web", "split_store"], ["channel_stack"], payload=VSTACK, ext="vstack")
R("split_holdout", "split", ["sales_open"], ["train_sales", "holdout_sales"], payload=SPLIT_HOLDOUT, ext="split")
R("topn_store_week", "topn", ["weekly_store_sku"], ["top_skus_per_store"], payload=TOPN, ext="topn")
R("sample_audit", "sampling", ["weekly_store_sku"], ["sample_audit"], payload=SAMPLING, ext="sampling")
R("baseline_forecast", "python", ["weekly_store_sku"], ["baseline_forecast"], ext="py",
  payload='''# DSS Python recipe (pandas). Exponential smoothing baseline per store and SKU.
import dataiku
import pandas as pd

alpha = float(dataiku.get_custom_variables()["ewm_alpha"])
df = dataiku.Dataset("weekly_store_sku").get_dataframe()
df = df.sort_values(["store_code", "sku_num", "week_start"])
g = df.groupby(["store_code", "sku_num"])["net_amount_sum"]
df["net_lag1"] = g.shift(1)
df["roll4_prev"] = g.transform(lambda s: s.rolling(4, min_periods=1).mean().shift(1))
df["forecast_ewm"] = g.transform(lambda s: s.ewm(alpha=alpha, adjust=False).mean().shift(1))
df["abs_err"] = (df["net_amount_sum"] - df["forecast_ewm"]).abs()
out = df[["sku_num", "store_code", "week_start", "net_amount_sum", "net_lag1", "roll4_prev", "forecast_ewm", "abs_err"]]
dataiku.Dataset("baseline_forecast").write_with_schema(out)
''')
R("store_week_rollup", "pyspark", ["weekly_store_sku"], ["store_week_rollup"], ext="py",
  payload='''# DSS PySpark recipe. Store x week rollup.
import dataiku
import pyspark.sql.functions as F
from dataiku import spark as dkuspark
from pyspark import SparkContext
from pyspark.sql import SQLContext

sc = SparkContext.getOrCreate()
sqlc = SQLContext(sc)
df = dkuspark.get_dataframe(sqlc, dataiku.Dataset("weekly_store_sku"))
out = (df.groupBy("store_code", "week_start")
         .agg(F.sum("net_amount_sum").alias("net_total"),
              F.countDistinct("sku_num").alias("skus"),
              F.avg("net_amount_sum").alias("avg_net_per_sku"),
              F.max("has_promo").alias("any_promo")))
dkuspark.write_with_schema(dataiku.Dataset("store_week_rollup"), out)
''')
R("promo_lift", "sql_query", ["sales_enriched"], ["promo_lift"], ext="sql",
  payload="""-- SQL recipe (Snowflake dialect): best store per SKU and week, with the promo flag.
-- ${snapshot_label} is a standard project variable.
WITH wk AS (
  SELECT sku_num,
         store_code,
         week_start,
         SUM(net_amount)::number(12,2)  AS net_week,
         MAX(promo_flag)                AS promo_any
  FROM DEMAND.SALES_ENRICHED
  GROUP BY sku_num, store_code, week_start
)
SELECT sku_num,
       week_start,
       store_code,
       net_week,
       IFF(promo_any = 1, 'PROMO', 'REGULAR')          AS price_mode,
       DATEADD(day, 6, week_start)                     AS week_end,
       '${snapshot_label}'                             AS snapshot_label
FROM wk
QUALIFY ROW_NUMBER() OVER (PARTITION BY sku_num, week_start ORDER BY net_week DESC, store_code) = 1
""")

# ------------------------------------------------------------------ project level
PARAMS = {
    "projectKey": PROJECT, "name": "Demand Planning", "shortDesc": "Weekly demand-forecast feature preparation (synthetic grocery retailer).",
    "projectStatus": "Production", "owner": "demand-planning",
    "settings": {"flowZones": [{"id": z.lower(), "name": z, "items": ["DS:" + d for d in ds]} for z, ds in ZONES.items()]},
    "importedProjects": [{"projectKey": "MASTERDATA", "exposedObjects": ["products_curated"]}],
}
VARIABLES = {
    "standard": {"snapshot_label": "FY27", "min_order_date": "2025-01-01", "analysis_end": "2026-11-30",
                 "ewm_alpha": "0.3", "top_n": 3, "rng_seed": 20261208},
    "local": {"holdout_fraction": "0.2", "sample_fraction": "0.05",
              "teams_webhook": "https://example.webhook.office.com/webhookb2/placeholder"},
}
SCENARIOS = {
    "WEEKLY_DEMAND_REFRESH": {
        "name": "Weekly demand refresh", "type": "step_based", "active": True,
        "triggers": [{"type": "temporal", "params": {"frequency": "Weekly", "weekdays": [1], "hour": 5, "minute": 0,
                                                     "timezone": "Europe/Berlin"}}],
        "scenarioVariables": {"current_week": "2026-W49"},
        "params": {"steps": [
            {"type": "set_project_variables", "name": "Read last built week",
             "params": {"source": "SQL", "connection": CONN, "query": f"SELECT MAX(week) AS last_built_week FROM {SCHEMA}.WEEKLY_DEMAND_FEATURES",
                        "variables": [{"variable": "last_built_week", "column": "LAST_BUILT_WEEK"}]}},
            {"type": "build_flowitem", "name": "Build weekly features for current week",
             "params": {"builds": [{"type": "DATASET", "itemId": "weekly_demand_features", "partitions": "${current_week}"}],
                        "jobType": "RECURSIVE_FORCED_BUILD"}},
            {"type": "run_checks", "name": "Check weekly features", "failOnError": True,
             "params": {"dataset": "weekly_demand_features",
                        "metrics": [{"type": "recordCount"}, {"type": "columnMinMax", "column": "net_amount_sum"}],
                        "checks": [{"type": "recordCount", "minValue": 1000},
                                   {"type": "columnRange", "column": "net_amount_sum", "minValue": 0, "maxValue": 5000},
                                   {"type": "python", "name": "no_duplicate_sku_store_week",
                                    "code": "rows = dataset.get_dataframe()\\ndup = rows.duplicated(['sku_num','store_code','week_start']).sum()\\nassert dup == 0, f'{dup} duplicate keys'"}]}},
            {"type": "build_flowitem", "name": "Publish baseline, rollup and promo lift",
             "runConditionEnabled": True, "runCondition": "previous_step.outcome == 'SUCCESS'",
             "params": {"builds": [{"type": "DATASET", "itemId": x} for x in ["baseline_forecast", "store_week_rollup", "promo_lift"]],
                        "jobType": "RECURSIVE_BUILD"}},
            {"type": "exec_sql", "name": "Quarantine on check failure",
             "runConditionEnabled": True, "runCondition": "previous_step.outcome == 'FAILED'",
             "params": {"connection": CONN, "query": f"INSERT INTO {SCHEMA}.SCENARIO_AUDIT SELECT CURRENT_TIMESTAMP(), 'WEEKLY_DEMAND_REFRESH', 'QUARANTINED'"}},
        ]},
        "reporters": [
            {"messaging": {"type": "mail-scenario", "configuration": {"recipients": "demand-planning@retail.example",
                                                                       "subject": "Weekly demand refresh FAILED"}},
             "phase": "END", "runConditionEnabled": True, "runCondition": "outcome != 'SUCCESS'"},
            {"messaging": {"type": "teams-scenario", "configuration": {"webhookUrl": "${teams_webhook}"}},
             "phase": "END", "runConditionEnabled": True, "runCondition": "outcome != 'SUCCESS'"},
        ],
    },
    "ON_SALES_RAW_CHANGE": {
        "name": "Rebuild channel and store KPIs on new POS data", "type": "step_based", "active": True,
        "triggers": [{"type": "dataset_change", "params": {"dataset": "sales_raw", "minimumDelayMinutes": 30}}],
        "params": {"steps": [
            {"type": "check_dataset", "name": "New POS rows present",
             "params": {"checks": [{"type": "recordCount", "minValue": 1}]}},
            {"type": "build_flowitem", "name": "Rebuild channel stack",
             "params": {"builds": [{"type": "DATASET", "itemId": "channel_stack"}], "jobType": "RECURSIVE_BUILD"}},
        ]},
        "reporters": [{"messaging": {"type": "mail-scenario", "configuration": {"recipients": "demand-planning@retail.example",
                                                                               "subject": "POS-triggered rebuild failed"}},
                       "phase": "END", "runConditionEnabled": True, "runCondition": "outcome != 'SUCCESS'"}],
    },
}


def main(out):
    root = os.path.join(out, PROJECT)
    w(os.path.join(root, "params.json"), PARAMS)
    w(os.path.join(root, "variables.json"), VARIABLES)
    for n, d in DATASETS.items():
        w(os.path.join(root, "datasets", n.replace(".", "_") + ".json"), d)
    for name, r, payload, ext in RECIPES:
        w(os.path.join(root, "recipes", f"compute_{name}.json"), r)
        if payload is not None:
            body = payload if isinstance(payload, str) else json.dumps(payload, indent=2) + "\n"
            w(os.path.join(root, "recipes", f"compute_{name}.{ext}"), body)
    for sid, s in SCENARIOS.items():
        w(os.path.join(root, "scenarios", f"{sid}.json"), s)
    print(f"wrote {len(DATASETS)} datasets, {len(RECIPES)} recipes, {len(SCENARIOS)} scenarios to {root}")


if __name__ == "__main__":
    main(sys.argv[1])
