#!/usr/bin/env python3
"""Writes the unzipped Dataiku DSS project export for RETURNS_FRAUD (+ FRAUD_REPORTING stub and the
fraud-score plugin source) into ../source/. Shape follows the DSS export layout used by the skill samples:
params.json, variables.json, datasets/*.json, recipes/<id>.json + payload (.shaker .join .grouping .window
.split .vstack .topn .distinct .sort .geo .fuzzy .sql .py .R), scenarios/*.json.
Payload key names are the DSS-style shapes used in the skill samples where known; anything else is marked
in LEARNINGS.md as an unverified guess.
"""
import json, os, shutil

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "source")
PROJ = os.path.join(SRC, "RETURNS_FRAUD")
REP = os.path.join(SRC, "FRAUD_REPORTING")


def w(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        if isinstance(obj, str):
            f.write(obj)
        else:
            json.dump(obj, f, indent=2, ensure_ascii=False)
            f.write("\n")


def cols(*names, t="string"):
    return [{"name": n, "type": t} for n in names]


# ------------------------------------------------------------------ datasets
DATASETS = {}


def src(name, typ, params, columns, fmt=None, tags=("source",)):
    d = {"type": typ, "managed": False, "formatType": fmt, "params": params,
         "schema": {"columns": columns, "userModified": False}, "tags": list(tags)}
    if fmt == "csv":
        d["formatParams"] = {"separator": ",", "quoteChar": "\"", "escapeChar": "\\", "style": "excel",
                             "charset": "utf8", "skipRowsBeforeHeader": 0, "parseHeaderRow": True}
    DATASETS[name] = d


def managed(name, table, columns=None, tags=("managed",)):
    DATASETS[name] = {"type": "PostgreSQL", "managed": True, "formatType": None,
                      "params": {"connection": "fraud_pg", "mode": "table", "schema": "fraud", "table": table},
                      "schema": {"columns": columns or [], "userModified": False}, "tags": list(tags)}


src("stores", "PostgreSQL", {"connection": "postgres_retail_dwh", "mode": "table", "schema": "ref", "table": "stores"},
    cols("store_id", "store_name", "address", "city", "postcode", "store_status") + cols("lat", "lon", t="double"))
src("customers_raw", "Filesystem", {"connection": "fs_landing", "path": "/fraud/landing/customers_raw.csv"},
    cols("customer_id", "full_name", "address", "email", "segment", "country", "tenure_start"), fmt="csv")
src("purchases", "PostgreSQL", {"connection": "postgres_retail_dwh", "mode": "table", "schema": "sales", "table": "purchases"},
    cols("purchase_id", "customer_id", "store_id", "purchase_ts", "amount", "currency"))
src("returns_online_raw", "S3", {"connection": "s3_retail", "path": "/returns/online/", "pattern": ".*\\.csv"},
    cols("return_id", "purchase_id", "customer_name", "ship_address", "return_ts", "client_ip", "user_agent",
         "return_lat", "return_lon", "return_payload"), fmt="csv")
src("returns_instore", "PostgreSQL", {"connection": "postgres_retail_dwh", "mode": "table", "schema": "returns", "table": "instore_returns"},
    cols("return_id", "purchase_id", "store_id", "customer_name", "customer_address", "return_ts", "refund_amount", "reason_code")
    + cols("return_lat", "return_lon", t="double"))
src("returns_marketplace_raw", "UploadedFiles", {"connection": "upload", "filesSelection": "returns_marketplace.csv"},
    cols("return_id", "purchase_id", "buyer_name", "buyer_address", "return_date", "refund_amount", "reason_code"), fmt="csv")
src("returns_legacy_raw", "Filesystem", {"connection": "fs_landing", "path": "/fraud/legacy/returns_2019_2024.csv"},
    cols("ret_no", "purchase_id", "store_id", "cust_nm", "cust_addr", "ret_dt", "amt", "rsn"), fmt="csv")
src("watchlist_raw", "UploadedFiles", {"connection": "upload", "filesSelection": "watchlist.csv"},
    cols("watch_id", "name", "address", "risk_flag"), fmt="csv")
src("reason_codes", "PostgreSQL", {"connection": "postgres_retail_dwh", "mode": "table", "schema": "ref", "table": "reason_codes"},
    cols("code", "description", "category") + cols("effective_from", t="date"))
src("store_regions", "UploadedFiles", {"connection": "upload", "filesSelection": "store_regions.csv"},
    cols("store_id", "region"), fmt="csv")
DATASETS["channel_policy"] = {"type": "Inline", "managed": False, "formatType": None,
                              "params": {"rows": [["online", "30", "Ship-back label issued", "2025-01-01", "2026-12-31"],
                                                  ["instore", "14", "Receipt required", "2025-01-01", "2026-12-31"],
                                                  ["marketplace", "45", "Marketplace policy", "2025-01-01", "2025-09-30"],
                                                  ["archive", "0", "Read-only archive channel (no rows yet)", "2019-01-01", "2019-12-31"]]},
                              "schema": {"columns": cols("channel", "max_days_to_return", "policy_note", "valid_from", "valid_to"),
                                         "userModified": True}, "tags": ["editable"]}

MANAGED = {
    "stores_prep": "stores_prep", "customers_prep": "customers_prep", "customers_dedup": "customers_dedup",
    "purchases_sync": "purchases_sync", "purchase_store": "purchase_store", "returns_online_prep": "returns_online_prep",
    "returns_online_folded": "returns_online_folded", "returns_instore_sync": "returns_instore_sync",
    "returns_marketplace_prep": "returns_marketplace_prep", "returns_legacy_prep": "returns_legacy_prep",
    "returns_stacked_raw": "returns_stacked_raw", "returns_stacked": "returns_stacked", "returns_fuzzy": "returns_fuzzy",
    "returns_geo": "returns_geo", "returns_geo_flags": "returns_geo_flags", "reason_codes_dedup": "reason_codes_dedup",
    "returns_enriched": "returns_enriched", "returns_with_policy": "returns_with_policy",
    "returns_prepared": "returns_prepared", "returns_velocity": "returns_velocity", "returns_sequenced": "returns_sequenced",
    "remote_returns": "remote_returns", "store_returns": "store_returns", "returns_quarantine": "returns_quarantine",
    "returns_scored": "returns_scored", "customer_return_profile": "customer_return_profile",
    "customer_scored": "customer_scored", "top_decile_customers": "top_decile_customers",
    "standard_customers": "standard_customers", "top_fraud_cases": "top_fraud_cases",
    "fraud_low_risk_sample": "fraud_low_risk_sample", "distinct_cases": "distinct_cases", "sorted_cases": "sorted_cases",
    "fraud_cases": "fraud_cases", "fraud_alerts": "fraud_alerts", "store_risk_summary": "store_risk_summary",
    "store_return_kpis": "store_return_kpis", "weekly_return_rate": "weekly_return_rate", "fraud_daily_panel": "fraud_daily_panel",
}
for n, t in MANAGED.items():
    managed(n, t)

# ------------------------------------------------------------------ recipes
RECIPES = []   # (id, type, inputs[list], outputs[list], payload_ext or None, payload, zone, params)


def R(rid, typ, ins, outs, payload=None, ext=None, zone="ingest", params=None):
    RECIPES.append(dict(id=rid, type=typ, ins=ins, outs=outs, payload=payload, ext=ext, zone=zone, params=params or {}))


def step(typ, params=None, disabled=False, **kw):
    d = {"preview": False, "metaType": "PROCESSOR", "disabled": disabled, "type": typ, "params": params or {},
         "alwaysShowComment": False}
    d.update(kw)
    return d


def group(name):
    return {"metaType": "GROUP", "type": "GROUP", "disabled": False, "preview": False, "name": name, "params": {}}


SHAKER_HDR = {"columnsSelection": {"mode": "ALL"}, "explorationSampling": {"selection": {"maxRecords": 10000}},
              "origin": "PREPARE_RECIPE", "maxProcessedMemTableBytes": -1}


def shaker(steps):
    d = dict(SHAKER_HDR)
    d["steps"] = steps
    return d


# R1 stores -> stores_prep
R("prep_stores", "shaker", ["stores"], ["stores_prep"], shaker([
    step("StringTransformer", {"appliesTo": "SINGLE_COLUMN", "columns": ["store_name"], "mode": "TRIM"}),
    step("StringTransformer", {"appliesTo": "SINGLE_COLUMN", "columns": ["city"], "mode": "TRIM"}),
    step("FillEmptyWithValue", {"appliesTo": "SINGLE_COLUMN", "columns": ["city"], "value": "UNKNOWN"}),
    step("FillEmptyWithValue", {"appliesTo": "SINGLE_COLUMN", "columns": ["postcode"], "value": "00000"}, disabled=True),
    step("GeoPointCreator", {"latColumn": "lat", "lonColumn": "lon", "outputColumn": "store_point", "format": "WKT"}),
]), "ingest")

# R2 customers_raw -> customers_prep
R("prep_customers", "shaker", ["customers_raw"], ["customers_prep"], shaker([
    group("Normalise text"),
    step("StringTransformer", {"appliesTo": "PATTERN", "columnsPattern": "^(full_name|address)$", "mode": "TRIM"}),
    step("StringTransformer", {"appliesTo": "SINGLE_COLUMN", "columns": ["segment"], "mode": "TRIM"}),
    step("StringTransformer", {"appliesTo": "SINGLE_COLUMN", "columns": ["segment"], "mode": "TO_UPPER"}),
    step("FillEmptyWithValue", {"appliesTo": "SINGLE_COLUMN", "columns": ["segment"], "value": "UNKNOWN"}),
    step("StringTransformer", {"appliesTo": "SINGLE_COLUMN", "columns": ["email"], "mode": "TO_LOWER"}),
    step("StringTransformer", {"appliesTo": "SINGLE_COLUMN", "columns": ["country"], "mode": "TRIM"}),
    step("StringTransformer", {"appliesTo": "SINGLE_COLUMN", "columns": ["country"], "mode": "TO_UPPER"}),
    group("Derive"),
    step("CreateColumnWithGREL", {"column": "last_name", "expression": "substring(value, lastIndexOf(value, \" \") + 1)"}),
]), "ingest")
DS_SRC_FOR = {}
R("dedupe_customers", "distinct", ["customers_prep"], ["customers_dedup"],
  {"keys": ["customer_id"], "computeCount": False}, "distinct", "ingest")

# R4 purchases -> purchases_sync (schema casts)
R("sync_purchases", "sync", ["purchases"], ["purchases_sync"],
  {"casts": [{"column": "purchase_ts", "type": "timestamp"}, {"column": "amount", "type": "decimal(12,2)"}]}, None, "ingest")

# R5 join purchases x stores (INNER, pre-filter currency)
R("join_purchase_store", "join", ["purchases_sync", "stores_prep"], ["purchase_store"], {
    "virtualInputs": [{"index": 0, "preFilter": {"enabled": True, "formula": "currency == \"EUR\""}}, {"index": 1}],
    "joins": [{"table1": 0, "table2": 1, "type": "INNER", "on": [
        {"column1": {"name": "store_id", "table": 0}, "column2": {"name": "store_id", "table": 1}, "type": "EQ"}]}],
    "selectedColumns": [
        {"name": "purchase_id", "table": 0}, {"name": "customer_id", "table": 0},
        {"name": "store_id", "table": 0, "alias": "purchase_store_id"},
        {"name": "lat", "table": 1, "alias": "store_lat"}, {"name": "lon", "table": 1, "alias": "store_lon"}],
    "computedColumns": []}, "join", "ingest")

# R6 returns_online_raw -> returns_online_prep
R("prep_returns_online", "shaker", ["returns_online_raw"], ["returns_online_prep"], shaker([
    group("Payload"),
    step("JSONFlattener", {"column": "return_payload", "prefix": "pl_", "keepOriginal": False}),
    step("ColumnRenamer", {"renamings": [{"from": "ship_address", "to": "customer_address"}]}),
    group("Enrich"),
    step("UserAgentParser", {"column": "user_agent", "prefix": "device_", "outputs": ["family"], "manualOnly": True}),
    step("GeoIP", {"column": "client_ip", "prefix": "ip_", "outputs": ["country"], "manualOnly": True}),
    step("NumericalCombinator", {"mode": "SUBTRACT", "columns": ["pl_refund_amount", "pl_restock_fee"],
                                 "outputColumn": "refund_amount"}),
    step("GeoDistance", {"latColumn": "return_lat", "lonColumn": "return_lon", "refLat": 50.1109, "refLon": 8.6821,
                         "unit": "KM", "outputColumn": "hub_distance_km"}),
    step("Unfold", {"column": "pl_reason_code", "values": ["R03"], "prefixDummy": "pl_reason_code_"}),
    step("CustomPython", {"code": "row[\"geo_class\"] = \"GEO\" if row.get(\"return_lat\") is not None else \"NO_GEO\"\n"}),
    step("ColumnsSelector", {"mode": "REMOVE", "columns": ["return_payload", "client_ip", "user_agent",
                                                           "pl_refund_amount", "pl_restock_fee", "pl_reason_detail"]}),
]), "ingest")

# R7 ArrayFolder: one row per reason
R("fold_reasons", "shaker", ["returns_online_prep"], ["returns_online_folded"], shaker([
    step("ArrayFolder", {"column": "pl_reasons", "outputColumn": "reason_code", "indexColumn": "reason_item",
                         "indexBase": 1, "dropNulls": False}),
]), "ingest")

R("sync_instore", "sync", ["returns_instore"], ["returns_instore_sync"],
  {"casts": [{"column": "return_ts", "type": "timestamp"}, {"column": "refund_amount", "type": "decimal(12,2)"},
             {"column": "return_lat", "type": "double"}, {"column": "return_lon", "type": "double"}]}, None, "ingest")

R("prep_returns_marketplace", "shaker", ["returns_marketplace_raw"], ["returns_marketplace_prep"], shaker([
    step("FillEmptyWithValue", {"appliesTo": "SINGLE_COLUMN", "columns": ["reason_code"], "value": "R99"}),
    step("ColumnRenamer", {"renamings": [{"from": "buyer_name", "to": "customer_name"},
                                         {"from": "buyer_address", "to": "customer_address"}]}),
    step("DateParser", {"appliesTo": "SINGLE_COLUMN", "columns": ["return_date"], "formats": ["yyyy-MM-dd"]}),
    step("ColumnRenamer", {"renamings": [{"from": "return_date", "to": "return_ts"}]}),
]), "ingest")

R("prep_returns_legacy", "shaker", ["returns_legacy_raw"], ["returns_legacy_prep"], shaker([
    step("ColumnRenamer", {"renamings": [{"from": "ret_no", "to": "return_id"}, {"from": "cust_nm", "to": "customer_name"},
                                         {"from": "cust_addr", "to": "customer_address"}, {"from": "amt", "to": "refund_amount"},
                                         {"from": "rsn", "to": "reason_code"}]}),
    step("DateParser", {"appliesTo": "SINGLE_COLUMN", "columns": ["ret_dt"], "formats": ["dd.MM.yyyy"]}),
    step("ColumnRenamer", {"renamings": [{"from": "ret_dt", "to": "return_ts"}]}),
    step("RemoveRowsOnEmpty", {"appliesTo": "SINGLE_COLUMN", "columns": ["return_ts"]}),
]), "ingest")

# R11 Stack 4 inputs, union of input schemas, origin column
R("stack_returns", "vstack", ["returns_online_folded", "sync_instore_ref", "returns_marketplace_prep", "returns_legacy_prep"],
  ["returns_stacked_raw"], {"mode": "UNION", "selectedColumns": [], "addOriginColumn": True,
                            "originColumnName": "return_source",
                            "originColumnMapping": [{"originDatasetName": "returns_online_folded", "originColumnValue": "online"},
                                                    {"originDatasetName": "returns_instore_sync", "originColumnValue": "instore"},
                                                    {"originDatasetName": "returns_marketplace_prep", "originColumnValue": "marketplace"},
                                                    {"originDatasetName": "returns_legacy_prep", "originColumnValue": "legacy"}],
                            "virtualInputs": [{"index": i, "preFilter": {"enabled": False}} for i in range(4)]}, "vstack", "core")

R("sync_stacked", "sync", ["returns_stacked_raw"], ["returns_stacked"],
  {"casts": [{"column": "return_ts", "type": "timestamp"}, {"column": "refund_amount", "type": "decimal(12,2)"},
             {"column": "reason_item", "type": "int"}, {"column": "return_lat", "type": "double"},
             {"column": "return_lon", "type": "double"}]}, None, "core")

# R13 fuzzy join with watchlist
R("fuzzy_watchlist", "fuzzy_join", ["returns_stacked", "watchlist_raw"], ["returns_fuzzy"], {
    "joinType": "LEFT", "matchSelection": "BEST", "tieBreakColumn": "watch_id",
    "conditions": [
        {"left": "customer_name", "right": "name", "method": "NORMALIZED_LEVENSHTEIN", "threshold": 0.15,
         "normalization": {"stripAccents": True, "stripPunctuation": True, "caseInsensitive": True, "collapseWhitespace": True}},
        {"left": "customer_address", "right": "address", "method": "NORMALIZED_LEVENSHTEIN", "threshold": 0.25,
         "normalization": {"stripAccents": True, "stripPunctuation": True, "caseInsensitive": True, "collapseWhitespace": True}}],
    "selectedColumns": [{"name": "watch_id", "table": 1}, {"name": "risk_flag", "table": 1, "alias": "watch_risk"}]},
  "fuzzy", "core")

R("geo_join_store", "geo_join", ["returns_fuzzy", "purchase_store"], ["returns_geo"], {
    "joinType": "LEFT",
    "keys": [{"left": "purchase_id", "right": "purchase_id"}],
    "geo": {"leftLat": "return_lat", "leftLon": "return_lon", "rightLat": "store_lat", "rightLon": "store_lon",
            "distanceColumn": "store_distance_km", "unit": "KM"},
    "selectedColumns": [{"name": "purchase_store_id", "table": 1}, {"name": "customer_id", "table": 1}]},
  "geo", "core")

R("prep_geo_flags", "shaker", ["returns_geo"], ["returns_geo_flags"], shaker([
    step("CreateColumnWithGREL", {"column": "fuzzy_hit", "expression": "if(isBlank(watch_id), \"N\", \"Y\")"}),
    step("CreateColumnWithGREL", {"column": "within_5km",
                                  "expression": "if(isBlank(store_distance_km) || store_distance_km > 5, \"N\", \"Y\")"}),
    step("RoundProcessor", {"appliesTo": "SINGLE_COLUMN", "columns": ["store_distance_km"], "mode": "ROUND", "places": 3}),
]), "core")

# R16 grouping dedupe reason codes (first/last with ordering column)
R("dedupe_reason_codes", "grouping", ["reason_codes"], ["reason_codes_dedup"], {
    "keys": [{"column": "code"}], "globalCount": True,
    "ordering": {"column": "effective_from"},
    "values": [{"column": "description", "type": "string", "last": True, "first": False, "sum": False, "avg": False,
                "min": False, "max": False, "count": False, "countDistinct": False, "concat": False, "stddev": False},
               {"column": "category", "type": "string", "first": True, "last": False, "sum": False, "avg": False,
                "min": False, "max": False, "count": False, "countDistinct": False, "concat": False, "stddev": False}],
    "customAggregations": [], "preFilter": {"enabled": False}, "postFilter": {"enabled": False}},
  "grouping", "core")

# R17 join 4 inputs chained: INNER, LEFT (CONTAINS), RIGHT
R("join_enrich", "join", ["prep_geo_flags", "reason_codes_dedup", "customers_dedup", "store_regions"],
  ["returns_enriched"], {
    "virtualInputs": [{"index": i} for i in range(4)],
    "joins": [
        {"table1": 0, "table2": 1, "type": "INNER", "on": [
            {"column1": {"name": "reason_code", "table": 0}, "column2": {"name": "code", "table": 1}, "type": "EQ"}]},
        {"table1": 0, "table2": 2, "type": "LEFT", "on": [
            {"column1": {"name": "customer_id", "table": 0}, "column2": {"name": "customer_id", "table": 2}, "type": "EQ"},
            {"column1": {"name": "customer_name", "table": 0}, "column2": {"name": "last_name", "table": 2}, "type": "CONTAINS"}]},
        {"table1": 0, "table2": 3, "type": "RIGHT", "on": [
            {"column1": {"name": "purchase_store_id", "table": 0}, "column2": {"name": "store_id", "table": 3}, "type": "EQ"}]}],
    "selectedColumns": [
        {"name": "return_id", "table": 0}, {"name": "reason_item", "table": 0}, {"name": "return_source", "table": 0},
        {"name": "purchase_id", "table": 0}, {"name": "customer_id", "table": 0}, {"name": "purchase_store_id", "table": 0},
        {"name": "store_id", "table": 0}, {"name": "return_ts", "table": 0}, {"name": "refund_amount", "table": 0},
        {"name": "reason_code", "table": 0}, {"name": "return_lat", "table": 0}, {"name": "return_lon", "table": 0},
        {"name": "store_distance_km", "table": 0}, {"name": "within_5km", "table": 0}, {"name": "watch_id", "table": 0},
        {"name": "fuzzy_hit", "table": 0}, {"name": "device_family", "table": 0}, {"name": "ip_country", "table": 0},
        {"name": "pl_reason_code_R03", "table": 0}, {"name": "hub_distance_km", "table": 0}, {"name": "geo_class", "table": 0},
        {"name": "description_last", "table": 1, "alias": "reason_text"},
        {"name": "segment", "table": 2, "alias": "cust_segment"},
        {"name": "region", "table": 3, "alias": "store_region"}],
    "computedColumns": [],
    "postFilter": {"enabled": True, "formula": "isNotBlank(return_id)"}}, "join", "core")

# R18 FULL join with channel_policy, WITHIN_RANGE on the return day
R("join_policy", "join", ["returns_enriched", "channel_policy"], ["returns_with_policy"], {
    "virtualInputs": [{"index": 0}, {"index": 1}],
    "joins": [{"table1": 0, "table2": 1, "type": "FULL", "on": [
        {"column1": {"name": "return_source", "table": 0}, "column2": {"name": "channel", "table": 1}, "type": "EQ"},
        {"column1": {"name": "return_ts", "table": 0}, "column2": {"name": "valid_from", "table": 1},
         "column3": {"name": "valid_to", "table": 1}, "type": "WITHIN_RANGE"}]}],
    "selectedColumns": [{"name": c, "table": 0} for c in [
        "return_id", "reason_item", "return_source", "purchase_id", "customer_id", "purchase_store_id", "store_id",
        "return_ts", "refund_amount", "reason_code", "reason_text", "cust_segment", "store_region", "store_distance_km",
        "within_5km", "watch_id", "fuzzy_hit", "device_family", "ip_country", "pl_reason_code_R03", "hub_distance_km", "geo_class"]]
        + [{"name": "max_days_to_return", "table": 1, "alias": "policy_max_days"}],
    "computedColumns": [], "postFilter": {"enabled": True, "formula": "isNotBlank(return_id)"}}, "join", "core")

R("prep_scored", "shaker", ["returns_with_policy"], ["returns_prepared"], shaker([
    step("Binner", {"column": "refund_amount", "output": "refund_band", "mode": "BOUNDS", "bounds": [50, 200],
                    "labels": ["LOW", "MID", "HIGH"]}),
    step("CreateColumnWithGREL", {"column": "return_day", "expression": "toDate(return_ts)"}),
    step("CreateColumnWithGREL", {"column": "event_seq",
                                  "expression": "diff(return_ts, asDate(\"1970-01-01\"), \"seconds\") * 100 + if(isBlank(reason_item), 0, reason_item)"}),
]), "core")

# R20/R21 windows
R("window_velocity", "window", ["returns_prepared"], ["returns_velocity"], {
    "windows": [{"prefix": "", "enablePartitioning": True, "partitioningColumns": ["customer_id"],
                 "enableOrdering": True, "orders": [{"column": "return_day", "desc": False}],
                 "rowNumber": False, "rank": True, "rankColumnName": "rank_day", "denseRank": False,
                 "frame": {"type": "RANGE_VALUE", "limitPreceding": 30, "limitFollowing": 0, "unit": "DAYS"}}],
    "values": [{"column": "return_id", "aggregation": "count", "outputName": "returns_30d"},
               {"column": "refund_amount", "aggregation": "sum", "outputName": "refund_30d"}],
    "postFilter": {"enabled": False}}, "window", "core")

R("window_sequence", "window", ["returns_velocity"], ["returns_sequenced"], {
    "windows": [{"prefix": "", "enablePartitioning": True, "partitioningColumns": ["customer_id"],
                 "enableOrdering": True, "orders": [{"column": "event_seq", "desc": False}],
                 "rowNumber": False, "rank": False, "denseRank": False, "frame": {"type": "ROWS_DEFAULT"}}],
    "values": [{"column": "return_day", "aggregation": "lag", "offset": 1, "outputName": "prev_return_day"},
               {"column": "return_day", "aggregation": "lead", "offset": 1, "outputName": "next_return_day"}],
    "postFilter": {"enabled": False}}, "window", "core")

# R22 split by value (multiple values per output, default, missing)
R("split_channel", "split", ["returns_sequenced"], ["remote_returns", "store_returns", "returns_quarantine"], {
    "mode": "VALUES", "column": "return_source",
    "values": [{"value": "online", "outputIndex": 0}, {"value": "marketplace", "outputIndex": 0},
               {"value": "instore", "outputIndex": 1}],
    "defaultOutputIndex": 2, "dropOutputIndex": -1, "missingValueOutputIndex": 2}, "split", "core")

R("stack_channels", "vstack", ["remote_returns", "store_returns"], ["returns_scored"], {
    "mode": "UNION", "selectedColumns": [], "addOriginColumn": True, "originColumnName": "split_branch",
    "originColumnMapping": [{"originDatasetName": "remote_returns", "originColumnValue": "remote"},
                            {"originDatasetName": "store_returns", "originColumnValue": "store"}],
    "virtualInputs": [{"index": 0, "preFilter": {"enabled": False}}, {"index": 1, "preFilter": {"enabled": False}}]},
  "vstack", "scoring")

# R24 group customer (pre-filter, first/last ordered by event_seq, concat distinct, custom SQL agg)
R("customer_profile", "grouping", ["returns_scored"], ["customer_return_profile"], {
    "keys": [{"column": "customer_id"}], "globalCount": True, "ordering": {"column": "event_seq"},
    "values": [
        {"column": "purchase_store_id", "type": "string", "countDistinct": True, "first": True},
        {"column": "reason_code", "type": "string", "last": True, "concat": True,
         "concatSettings": {"separator": "|", "distinct": True, "sorted": True}},
        {"column": "refund_amount", "type": "decimal", "sum": True, "avg": True, "max": True},
        {"column": "store_distance_km", "type": "double", "avg": True}],
    "customAggregations": [{"name": "high_value_returns", "expression": "SUM(CASE WHEN refund_amount >= 300 THEN 1 ELSE 0 END)"}],
    "preFilter": {"enabled": True, "formula": "refund_amount > 0"}, "postFilter": {"enabled": False}},
  "grouping", "scoring")

# R25 plugin recipe
R("plugin_fraud_score", "fraud-score_score", ["customer_return_profile"], ["customer_scored"], None, None, "scoring",
  params={"weightCount": 0.1, "capCount": 10, "weightHighValue": 0.15, "multiStoreMin": 3, "multiStoreBonus": 0.2,
          "farStoreKm": 5, "farStorePenalty": 0.25, "bandHigh": 0.8, "bandMedium": 0.4})

R("split_centile", "split", ["customer_scored"], ["top_decile_customers", "standard_customers"], {
    "mode": "CENTILE", "column": "fraud_score", "centileValue": 90, "aboveOutputIndex": 0, "belowOutputIndex": 1,
    "dropOutputIndex": -1}, "split", "scoring")

R("topn_top_fraud", "topn", ["top_decile_customers"], ["top_fraud_cases"], {
    "firstRows": 40, "lastRows": 0, "keys": [], "orders": [{"column": "fraud_score", "desc": True},
                                                          {"column": "customer_id", "desc": False}],
    "computeRowNumber": True, "rowNumberColumn": "top_rank", "retrievedColumnsMode": "ALL", "preFilter": {"enabled": False}},
  "topn", "scoring")

R("topn_low_risk", "topn", ["standard_customers"], ["fraud_low_risk_sample"], {
    "firstRows": 0, "lastRows": 20, "keys": [], "orders": [{"column": "fraud_score", "desc": True},
                                                          {"column": "customer_id", "desc": False}],
    "computeRowNumber": True, "rowNumberColumn": "top_rank", "retrievedColumnsMode": "ALL", "preFilter": {"enabled": False}},
  "topn", "scoring")

R("distinct_cases", "distinct", ["top_fraud_cases"], ["distinct_cases"], {"keys": ["customer_id"], "computeCount": False},
  "distinct", "scoring")
R("sort_cases", "sort", ["distinct_cases"], ["sorted_cases"], {"orders": [{"column": "customer_id", "desc": False}]},
  "sort", "scoring")
R("sync_fraud_cases", "sync", ["sorted_cases"], ["fraud_cases"],
  {"casts": [{"column": "fraud_score", "type": "decimal(4,2)"}, {"column": "refund_amount_sum", "type": "decimal(12,2)"},
             {"column": "refund_amount_avg", "type": "decimal(12,2)"}, {"column": "refund_amount_max", "type": "decimal(12,2)"},
             {"column": "top_rank", "type": "int"}]}, None, "scoring")

# R32 python recipe with two outputs (dataiku API)
R("python_alerts_summary", "python", ["returns_scored"], ["fraud_alerts", "store_risk_summary"], None, "py", "reporting")
# R33 PySpark
R("pyspark_store_kpis", "pyspark", ["returns_scored"], ["store_return_kpis"], None, "py", "reporting")
# R34 R recipe
R("r_weekly_rate", "r", ["returns_scored"], ["weekly_return_rate"], None, "R", "reporting")
# R35 SQL script (PostgreSQL)
R("sql_panel", "sql_script", ["returns_scored", "stores_prep"], ["fraud_daily_panel"], None, "sql", "reporting")

# ---- references by name used above
REFS = {"sync_instore_ref": "returns_instore_sync"}


def fix_refs():
    for r in RECIPES:
        r["ins"] = [REFS.get(i, i) for i in r["ins"]]


fix_refs()

PAYLOAD_PY = {
    "python_alerts_summary": """# -*- coding: utf-8 -*-
# Two outputs: fraud alerts (big refunds, fuzzy watchlist hit OR outside the 5 km radius) and store risk summary.
import dataiku
import pandas as pd

ret = dataiku.Dataset("returns_scored").get_dataframe()
HI = int(dataiku.get_custom_variables()["hi_value"])

alerts = ret[(ret["refund_amount"] >= HI) & ((ret["fuzzy_hit"] == "Y") | (ret["within_5km"] == "N"))]
alerts = alerts[["return_id", "reason_item", "purchase_id", "customer_id", "refund_amount", "watch_id",
                 "store_distance_km", "within_5km", "fuzzy_hit"]]

summ = (ret.groupby("purchase_store_id")
           .agg(returns_n=("return_id", "nunique"))
           .reset_index()
           .rename(columns={"purchase_store_id": "store_id"}))
alert_n = (alerts.groupby("purchase_store_id")["return_id"].nunique() if "purchase_store_id" in alerts else
           pd.Series(dtype="int64"))
# alerts carry no store id: join it back from the scored rows (first occurrence per return)
store_of = ret.drop_duplicates("return_id").set_index("return_id")["purchase_store_id"]
alert_n = alerts.assign(store_id=alerts["return_id"].map(store_of)).groupby("store_id")["return_id"].nunique()
summ["alerts_n"] = summ["store_id"].map(alert_n).fillna(0).astype(int)

dataiku.Dataset("fraud_alerts").write_with_schema(alerts)
dataiku.Dataset("store_risk_summary").write_with_schema(summ)
""",
    "pyspark_store_kpis": """# PySpark recipe: per purchase store KPIs
import dataiku
from dataiku import spark as dkuspark
from pyspark.sql import functions as F
from pyspark import SparkContext
from pyspark.sql import SQLContext

sc = SparkContext.getOrCreate()
spark = SQLContext(sc).sparkSession
ret = dkuspark.get_dataframe(spark, dataiku.Dataset("returns_scored"))

kpis = (ret.groupBy("purchase_store_id")
           .agg(F.countDistinct("return_id").alias("returns_n"),
                F.sum("refund_amount").cast("decimal(14,2)").alias("refund_total"),
                F.countDistinct(F.when(F.col("within_5km") == "Y", F.col("return_id"))).alias("within_5km_n"))
           .withColumnRenamed("purchase_store_id", "store_id"))

dkuspark.write_with_schema(dataiku.Dataset("store_return_kpis"), kpis)
""",
}

PAYLOAD_R = """# R recipe: weekly distinct returns, weeks start Monday
library(dataiku)
df <- dkuReadDataset("returns_scored", "R")
df$week_start <- as.Date(cut(as.Date(df$return_day), "week"))
out <- aggregate(return_id ~ week_start, data = unique(df[, c("return_id", "week_start")]), FUN = length)
names(out)[2] <- "returns_n"
dkuWriteDataset(out, "weekly_return_rate", "R")
"""

PAYLOAD_SQL = """-- SQL script recipe (PostgreSQL). DSS expands ${...} project variables before execution.
DROP TABLE IF EXISTS tmp_returns_distinct;
CREATE TEMP TABLE tmp_returns_distinct AS
SELECT DISTINCT ON (return_id) return_id, purchase_store_id, return_day::date AS return_date, reason_text
FROM returns_scored
WHERE return_day::date BETWEEN DATE '${analysis_start}' AND DATE '${analysis_end}'
ORDER BY return_id, reason_item;

INSERT INTO fraud_daily_panel (store_id, panel_date, returns_n, damaged_n)
SELECT s.store_id,
       d::date,
       COUNT(r.return_id)                                                AS returns_n,
       COUNT(r.return_id) FILTER (WHERE r.reason_text ILIKE '%damag%')   AS damaged_n
FROM stores_prep s
CROSS JOIN generate_series(DATE '${analysis_start}', DATE '${analysis_end}', INTERVAL '1 day') AS d
LEFT JOIN tmp_returns_distinct r
       ON r.purchase_store_id = s.store_id AND r.return_date = d::date
GROUP BY s.store_id, d::date;
"""


PAYLOAD_EXT = {"shaker": "shaker", "join": "join", "grouping": "grouping", "window": "window", "split": "split",
               "vstack": "vstack", "topn": "topn", "distinct": "distinct", "sort": "sort", "fuzzy_join": "fuzzy",
               "geo_join": "geo", "python": "py", "pyspark": "py", "r": "R", "sql_script": "sql"}
CODE_BODY = {"python_alerts_summary": PAYLOAD_PY["python_alerts_summary"], "pyspark_store_kpis": PAYLOAD_PY["pyspark_store_kpis"]}


def write_recipes():
    for r in RECIPES:
        typ = r["type"]
        rec = {"type": typ, "neverRecomputeExistingPartitions": False,
               "inputs": {"main": {"items": [{"ref": i, "deps": []} for i in r["ins"]]}},
               "outputs": {"main": {"items": [{"ref": o, "deps": []} for o in r["outs"]]}},
               "params": {}, "customMeta": {"kv": {}}, "versionTag": {"versionNumber": 1}}
        p = os.path.join(PROJ, "recipes", r["id"])
        if typ in PAYLOAD_EXT:
            if typ in ("python", "pyspark"):
                body = CODE_BODY[r["id"]]
            elif typ == "r":
                body = PAYLOAD_R
            elif typ == "sql_script":
                body = PAYLOAD_SQL
                rec["params"] = {"connection": "fraud_pg", "engine": "POSTGRESQL"}
            else:
                body = json.dumps(r["payload"], indent=2)
            if typ == "python":
                rec["params"] = {"envSelection": {"envMode": "INHERIT"}}
            w(p + "." + PAYLOAD_EXT[typ], body)
        elif typ == "sync":
            rec["params"] = r["payload"]                     # casts live in the recipe params for Sync
        else:                                                 # plugin recipe
            rec["params"] = r["params"]
        w(p + ".json", rec)


def write_datasets():
    for name, d in DATASETS.items():
        w(os.path.join(PROJ, "datasets", name + ".json"), d)


def write_scenarios():
    nightly = {
        "name": "Nightly fraud refresh",
        "type": "step_based",
        "active": True,
        "triggers": [{"type": "temporal", "params": {"frequency": "Daily", "hour": 2, "minute": 15, "timezone": "Europe/Berlin"}}],
        "params": {"steps": [
            {"name": "build_outputs", "type": "build_flowitem", "params": {
                "builds": [{"type": "DATASET", "itemId": x} for x in ["fraud_cases", "fraud_alerts", "store_return_kpis",
                                                                       "weekly_return_rate", "fraud_daily_panel"]],
                "jobType": "RECURSIVE_FORCED_BUILD"}},
            {"name": "check_fraud_cases", "type": "check_dataset", "params": {"datasetName": "fraud_cases", "checks": [
                {"type": "recordCount", "minValue": 50, "level": "WARNING"},
                {"type": "valueRange", "column": "fraud_score", "maxValue": 10, "level": "ERROR"}]}},
            {"name": "compute_alert_threshold", "type": "python", "params": {"code":
                "import dataiku\n"
                "from dataiku.scenario import Scenario\n"
                "from dataiku import pandasutils as pdu\n"
                "df = dataiku.Dataset('fraud_cases').get_dataframe()\n"
                "thr = float(df['fraud_score'].quantile(0.9, interpolation='higher')) if len(df) else 0.0\n"
                "Scenario().set_scenario_variables(alert_threshold=thr)\n"
                "print('alert_threshold', thr)\n"}},
            {"name": "rebuild_alerts_after_warning", "type": "build_flowitem", "runCondition": {
                "type": "PREVIOUS_STEP_OUTCOME", "outcomes": ["WARNING"]},
             "params": {"builds": [{"type": "DATASET", "itemId": "fraud_alerts"}], "jobType": "NON_RECURSIVE_FORCED_BUILD"}},
            {"name": "weekly_publish_in_reporting", "type": "run_scenario", "runCondition": {
                "type": "PREVIOUS_STEPS_SUCCESS"},
             "params": {"projectKey": "FRAUD_REPORTING", "scenarioId": "WEEKLY_PUBLISH", "waitForCompletion": True}},
        ]},
        "reporters": [{"messaging": {"type": "mail-scenario", "configuration": {
            "recipients": "fraud-ops@retail.example", "subject": "Nightly fraud refresh: ${outcome}"}},
            "phase": "END", "runConditionEnabled": True, "runCondition": "outcome != 'SUCCESS'"}],
        "scenarioVariables": {"alert_threshold": None},
    }
    on_change = {
        "name": "Rebuild scores on new returns",
        "type": "step_based",
        "active": True,
        "triggers": [
            {"type": "dataset_change", "params": {"datasetName": "returns_instore", "minDelayBetweenBuildsSeconds": 900}},
            {"type": "sql_query", "params": {"connection": "postgres_retail_dwh", "query":
                "SELECT COUNT(*) FROM returns.instore_returns WHERE return_ts >= now() - interval '1 hour'",
                "triggerOnNonEmpty": True, "triggerOnValueChange": False}},
        ],
        "params": {"steps": [
            {"name": "rebuild_scores", "type": "build_flowitem", "params": {
                "builds": [{"type": "DATASET", "itemId": "returns_scored"}], "jobType": "RECURSIVE_BUILD"}},
            {"name": "check_scores", "type": "check_dataset", "params": {"datasetName": "returns_scored", "checks": [
                {"type": "recordCount", "minValue": 1000, "level": "WARNING"}]}},
        ]},
        "reporters": [],
    }
    w(os.path.join(PROJ, "scenarios", "NIGHTLY_FRAUD_REFRESH.json"), nightly)
    w(os.path.join(PROJ, "scenarios", "ON_NEW_RETURNS_REBUILD.json"), on_change)


ZONES = {"ingest": "Ingest", "core": "Returns core", "scoring": "Customer scoring", "reporting": "Reporting"}


def write_project():
    zones = []
    for zid, zname in ZONES.items():
        items = [r["id"] for r in RECIPES if r["zone"] == zid]
        zones.append({"id": zid, "name": zname, "items": items})
    w(os.path.join(PROJ, "params.json"), {
        "projectKey": "RETURNS_FRAUD", "name": "Returns and refund-fraud detection",
        "shortDesc": "Synthetic retailer: returns from web, store, marketplace and legacy feeds; fuzzy watchlist, geo radius, scoring.",
        "projectStatus": "Production", "settings": {"flowZones": zones}})
    w(os.path.join(PROJ, "variables.json"), {
        "standard": {"analysis_start": "2025-05-01", "analysis_end": "2025-12-31", "fuzzy_name_threshold": 0.15,
                     "fuzzy_addr_threshold": 0.25, "geo_radius_km": 5, "hi_value": 300, "fraud_top_n": 40},
        "local": {}})
    write_recipes()
    write_datasets()
    write_scenarios()


def write_reporting():
    w(os.path.join(REP, "params.json"), {"projectKey": "FRAUD_REPORTING", "name": "Fraud reporting",
                                         "shortDesc": "Publishes fraud KPIs to the operations dashboard.",
                                         "projectStatus": "Production", "settings": {"flowZones": []}})
    w(os.path.join(REP, "variables.json"), {"standard": {"report_week_offset": 1}, "local": {}})
    w(os.path.join(REP, "datasets", "fraud_cases_published.json"), {
        "type": "PostgreSQL", "managed": True, "formatType": None,
        "params": {"connection": "fraud_pg", "mode": "table", "schema": "reporting", "table": "fraud_cases_published"},
        "schema": {"columns": [], "userModified": False}, "tags": ["managed"]})
    w(os.path.join(REP, "scenarios", "WEEKLY_PUBLISH.json"), {
        "name": "Weekly publish", "type": "step_based", "active": True,
        "triggers": [{"type": "temporal", "params": {"frequency": "Weekly", "weekdays": ["MONDAY"], "hour": 7, "minute": 0,
                                                    "timezone": "Europe/Berlin"}}],
        "params": {"steps": [
            {"name": "publish_counts", "type": "execute_sql", "params": {"connection": "fraud_pg", "query":
                "INSERT INTO reporting.fraud_cases_published SELECT customer_id, fraud_score, risk_band, CURRENT_DATE FROM fraud.fraud_cases"}},
            {"name": "check_published", "type": "check_dataset", "params": {"datasetName": "fraud_cases_published", "checks": [
                {"type": "recordCount", "minValue": 1, "level": "ERROR"}]}}]},
        "reporters": []})


def write_plugin():
    base = os.path.join(SRC, "_plugins", "fraud-score")
    w(os.path.join(base, "plugin.json"), {"id": "fraud-score", "version": "0.3.1", "label": "Fraud score",
                                          "description": "Customer fraud score from return frequency, value and store spread",
                                          "recipes": [{"id": "score", "label": "Fraud score", "kind": "PYTHON",
                                                       "inputRoles": ["input"], "outputRoles": ["output"]}]})
    w(os.path.join(base, "score.py"), """# plugin recipe body (Python). Inputs: customer_return_profile row. Output: same row + fraud_score + risk_band.
def fraud_score(row, p):
    cnt = min(row["count"], p["capCount"]) * p["weightCount"]
    hv = row["high_value_returns"] * p["weightHighValue"]
    multi = p["multiStoreBonus"] if row["purchase_store_id_distinct"] >= p["multiStoreMin"] else 0
    far = p["farStorePenalty"] if (row["store_distance_km_avg"] or 0) > p["farStoreKm"] else 0
    return round(cnt + hv + multi + far, 2)

def risk_band(score, p):
    return "HIGH" if score >= p["bandHigh"] else "MEDIUM" if score >= p["bandMedium"] else "LOW"
""")
    w(os.path.join(base, "README.md"), "Test-only synthetic plugin (not a published DSS plugin). Logic mirrors the recipe params.\n")


def main():
    if os.path.isdir(SRC):
        shutil.rmtree(SRC)
    os.makedirs(PROJ, exist_ok=True)
    write_project()
    write_reporting()
    write_plugin()
    print("recipes", len(RECIPES), "datasets", len(DATASETS))


if __name__ == "__main__":
    main()
