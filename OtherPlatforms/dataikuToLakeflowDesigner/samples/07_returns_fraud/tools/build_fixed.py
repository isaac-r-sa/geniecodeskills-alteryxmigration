#!/usr/bin/env python3
"""FIXED conversion of RETURNS_FRAUD: skill conversion + the fixes from baseline/LEARNINGS, using the
Informatica v2 generator (tools/v2/designer_gen.py, unmodified copy) for operators it has captured bodies for.
Writes designer/RETURNS_FRAUD.spec.json and designer/RETURNS_FRAUD.designer.ipynb."""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "v2"))
import designer_gen as G

OUTDIR = os.path.join(HERE, "..", "designer")
FQ = "daphnedemos_catalog.mig_cx_dku_02"
ACC = {"ö": "o", "ä": "a", "ü": "u", "ß": "s", "é": "e", "è": "e", "ê": "e", "ë": "e", "á": "a", "à": "a", "â": "a",
       "í": "i", "ì": "i", "î": "i", "ó": "o", "ò": "o", "ô": "o", "ú": "u", "ù": "u", "û": "u", "ç": "c", "ñ": "n",
       "ø": "o", "æ": "a"}
SRC, DST = "".join(ACC), "".join(ACC.values())
assert len(SRC) == len(DST)


def NORM(x):
    return f"TRIM(REGEXP_REPLACE(REGEXP_REPLACE(TRANSLATE(LOWER({x}), '{SRC}', '{DST}'), '[^a-z0-9 ]', ''), ' +', ' '))"


nodes, udos = [], {}


def add(id_, template, desc="", inputs=None, version=None, config=None, **kw):
    n = {"id": id_, "template": template, "desc": desc, "config": dict(config or kw)}
    if inputs is not None:
        n["inputs"] = inputs
    if version:
        n["version"] = version
    nodes.append(n)
    return n


def src(name):
    add(f"src_{name}", "source", f"DSS dataset {name}", table_source={"tableName": f"{FQ}.src_{name}"})


def tr(id_, inp, exprs, desc=""):
    add(id_, "transform", desc, [inp], version="1.0.0", expressions=exprs)   # verified 1.0.0 body


def flt(id_, inp, cond, desc=""):
    add(id_, "filter", desc, [inp], version="3.0.0", condition=cond)        # pinned: v2 gen downgrades filter w/o condition_model


def sq(id_, inputs, query, desc=""):
    add(id_, "sql", desc, inputs, version="1.0.0", query=query)


def agg(id_, inp, keys, aggs, desc=""):
    """aggregate 2.0.0: keys = [col], aggs = [(fn, expr_or_col, alias, is_expr)]; no aggs = distinct on keys."""
    add(id_, "aggregate", desc, [inp],
        group_bys=[{"expr": k, "type": "column"} for k in keys],
        aggregations=[{"fn": fn, "columnExpr": {"type": "expr" if is_expr else "column", "expr": e}, "alias": a}
                      for fn, e, a, is_expr in aggs])


def join(id_, left, right, jtype, keys, cond, left_cols, right_cols, desc=""):
    """join 4.0.0 (2 inputs). cols = list of (column, alias or None, checked)."""
    def edits(cols):
        return {"edits": [{"column": c, "alias": a, "checked": chk} for c, a, chk in cols]}
    add(id_, "join", desc, [left, right],
        version="4.0.0", join_type=jtype, match_case=True,
        conditions=[{"left_input": 0, "right_input": 1, "join_keys": [{"left": l, "right": r} for l, r in keys],
                     "join_conditions": cond}],
        columns=[edits(left_cols), edits(right_cols)])


def out(id_, inp, table):
    add(id_, "output", f"target {table}", [inp], version="4.0.0", catalog="daphnedemos_catalog", schema="mig_cx_dku_02",
        table_name=table, write_mode="overwrite")


SOURCES = ["stores", "customers_raw", "purchases", "returns_online_raw", "returns_instore", "returns_marketplace_raw",
           "returns_legacy_raw", "watchlist_raw", "reason_codes", "store_regions", "channel_policy"]
for s_ in SOURCES:
    src(s_)

# ------------------------------------------------------------------ ingest
tr("stores_prep", "src_stores", [
    "store_id", "TRIM(store_name) AS store_name", "address",
    "CASE WHEN TRIM(city) IS NULL OR TRIM(city) = '' THEN 'UNKNOWN' ELSE TRIM(city) END AS city",
    "postcode", "store_status", "TRY_CAST(NULLIF(TRIM(lat), '') AS DOUBLE) AS lat", "TRY_CAST(NULLIF(TRIM(lon), '') AS DOUBLE) AS lon"],
   "Prepare (prepare@3 would also do this; transform 1.0.0 kept)")
tr("customers_prep", "src_customers_raw", [
    "customer_id", "TRIM(full_name) AS full_name", "TRIM(address) AS address", "LOWER(email) AS email",
    "CASE WHEN UPPER(TRIM(segment)) IS NULL OR UPPER(TRIM(segment)) = '' THEN 'UNKNOWN' ELSE UPPER(TRIM(segment)) END AS segment",
    "UPPER(TRIM(country)) AS country", "REGEXP_EXTRACT(TRIM(full_name), '([^ ]*)$', 1) AS last_name"], "Prepare chain")
agg("customers_dedup", "customers_prep",
    ["customer_id", "full_name", "address", "email", "segment", "country", "last_name"], [],
    "Distinct as aggregate 2.0.0 group-by-all (visual)")
tr("sync_purchases", "src_purchases", [
    "purchase_id", "customer_id", "store_id", "CAST(purchase_ts AS TIMESTAMP) AS purchase_ts",
    "TRY_CAST(NULLIF(amount, '') AS DECIMAL(12,2)) AS amount", "currency"], "Sync casts")
flt("eur_only", "sync_purchases", "currency = 'EUR'", "pre-filter")
join("purchase_store", "eur_only", "stores_prep", "inner", [("store_id", "store_id")], "",
     [("purchase_id", "purchase_id", True), ("customer_id", "customer_id", True), ("store_id", "purchase_store_id", True),
      ("amount", None, False), ("currency", None, False), ("purchase_ts", None, False)],
     [("store_id", None, False), ("store_name", None, False), ("address", None, False), ("city", None, False),
      ("postcode", None, False), ("store_status", None, False), ("lat", "store_lat", True), ("lon", "store_lon", True)],
     "Join INNER (v4)")

# online: JSON, enrich, dummy, ArrayFolder (sql EXPLODE; no verified ArrayFolder template)
tr("on_flat", "src_returns_online_raw", [
    "return_id", "purchase_id", "customer_name", "ship_address AS customer_address",
    "CAST(return_ts AS TIMESTAMP) AS return_ts", "client_ip", "user_agent",
    "TRY_CAST(return_lat AS DOUBLE) AS return_lat", "TRY_CAST(return_lon AS DOUBLE) AS return_lon",
    "from_json(return_payload, 'struct<reason:struct<code:string,detail:string>,reasons:array<string>,"
    "refund:struct<amount:string,restock_fee:string>>') AS pl"], "JSONFlattener")
tr("on_enrich", "on_flat", [
    "return_id", "purchase_id", "customer_name", "customer_address", "return_ts", "return_lat", "return_lon",
    "pl.reasons AS pl_reasons", "pl.reason.code AS pl_reason_code",
    "CAST(CAST(pl.refund.amount AS DOUBLE) - CAST(pl.refund.restock_fee AS DOUBLE) AS DECIMAL(12,2)) AS refund_amount",
    "CASE WHEN user_agent LIKE '%Edg/%' THEN 'Edge' WHEN user_agent LIKE '%iPhone%' THEN 'Mobile Safari' "
    "WHEN user_agent LIKE '%Android%' THEN 'Chrome Mobile' WHEN user_agent LIKE '%Chrome%' THEN 'Chrome' "
    "WHEN user_agent LIKE '%Firefox%' THEN 'Firefox' ELSE 'Safari' END AS device_family",
    "CASE WHEN SUBSTRING_INDEX(client_ip, '.', 1) = '85' THEN 'DE' WHEN SUBSTRING_INDEX(client_ip, '.', 1) = '91' THEN 'HU' "
    "WHEN SUBSTRING_INDEX(client_ip, '.', 1) = '176' THEN 'AT' WHEN SUBSTRING_INDEX(client_ip, '.', 1) = '2' THEN 'GB' "
    "WHEN SUBSTRING_INDEX(client_ip, '.', 1) = '46' THEN 'SE' END AS ip_country",
    "ROUND(2 * 6371.0088 * ASIN(SQRT(POW(SIN(RADIANS(return_lat - 50.1109) / 2), 2) + COS(RADIANS(50.1109)) * "
    "COS(RADIANS(return_lat)) * POW(SIN(RADIANS(return_lon - 8.6821) / 2), 2))), 3) AS hub_distance_km",
    "CASE WHEN return_lat IS NOT NULL THEN 'GEO' ELSE 'NO_GEO' END AS geo_class"],
   "UserAgent/GeoIP emulated (MANUAL), GeoDistance, CustomPython rule")
tr("on_dummy", "on_enrich", ["*", "CASE WHEN pl_reason_code = 'R03' THEN 1 ELSE 0 END AS pl_reason_code_R03"], "Unfold")
sq("fold_online", ["on_dummy"],
   "SELECT t.return_id, t.purchase_id, t.customer_name, t.customer_address, t.return_ts, t.refund_amount, "
   "r.reason_code, r.reason_pos + 1 AS reason_item, t.return_lat, t.return_lon, t.device_family, t.ip_country, "
   "t.pl_reason_code_R03, t.hub_distance_km, t.geo_class, 'online' AS return_source "
   "FROM on_dummy t LATERAL VIEW POSEXPLODE(t.pl_reasons) r AS reason_pos, reason_code",
   "ArrayFolder (no verified template) -> sql POSEXPLODE")

tr("sync_instore", "src_returns_instore", [
    "return_id", "purchase_id", "store_id", "customer_name", "customer_address",
    "CAST(return_ts AS TIMESTAMP) AS return_ts", "TRY_CAST(NULLIF(refund_amount, '') AS DECIMAL(12,2)) AS refund_amount",
    "reason_code", "TRY_CAST(NULLIF(return_lat, '') AS DOUBLE) AS return_lat", "TRY_CAST(NULLIF(return_lon, '') AS DOUBLE) AS return_lon",
    "'instore' AS return_source"], "Sync casts + source literal")
tr("mp_prep", "src_returns_marketplace_raw", [
    "return_id", "purchase_id", "buyer_name AS customer_name", "buyer_address AS customer_address",
    "CASE WHEN reason_code IS NULL OR TRIM(reason_code) = '' THEN 'R99' ELSE TRIM(reason_code) END AS reason_code",
    "CAST(return_date AS TIMESTAMP) AS return_ts", "TRY_CAST(NULLIF(refund_amount, '') AS DECIMAL(12,2)) AS refund_amount",
    "'marketplace' AS return_source"], "FillEmpty + renamers + DateParser")
tr("lg_prep", "src_returns_legacy_raw", [
    "ret_no AS return_id", "purchase_id", "store_id", "cust_nm AS customer_name", "cust_addr AS customer_address",
    "TRY_TO_TIMESTAMP(ret_dt, 'dd.MM.yyyy') AS return_ts", "TRY_CAST(NULLIF(amt, '') AS DECIMAL(12,2)) AS refund_amount",
    "rsn AS reason_code", "'legacy' AS return_source"], "DateParser dd.MM.yyyy")
flt("lg_valid", "lg_prep", "return_ts IS NOT NULL", "RemoveRowsOnEmpty")

# Stack 4 inputs in ONE combine 2.0.0 (variadic data port, union_by_name + allow_missing_columns)
add("returns_stacked", "combine", "Stack 4 inputs, union of schemas, missing columns -> NULL",
    [{"node": n, "input_port": "data"} for n in ["fold_online", "sync_instore", "mp_prep", "lg_valid"]],
    version="2.0.0", operator="UNION", quantifier="ALL", union_by_name=True, allow_missing_columns=True)

sq("fuzzy_watchlist", ["returns_stacked", "src_watchlist_raw"],
   "WITH r AS (SELECT *, ROW_NUMBER() OVER (ORDER BY return_source, return_id, reason_item) AS rid, "
   f"{NORM('customer_name')} AS nn, {NORM('customer_address')} AS na FROM returns_stacked), "
   f"w AS (SELECT watch_id, risk_flag, {NORM('name')} AS wn, {NORM('address')} AS wa FROM src_watchlist_raw), "
   "c AS (SELECT r.rid, w.watch_id, w.risk_flag, "
   "LEVENSHTEIN(r.nn, w.wn) / GREATEST(LENGTH(r.nn), LENGTH(w.wn)) AS name_d, "
   "LEVENSHTEIN(r.na, w.wa) / GREATEST(LENGTH(r.na), LENGTH(w.wa)) AS addr_d FROM r CROSS JOIN w), "
   "best AS (SELECT rid, watch_id, risk_flag, ROW_NUMBER() OVER (PARTITION BY rid ORDER BY name_d + addr_d, watch_id) AS rn "
   "FROM c WHERE name_d <= 0.15 AND addr_d <= 0.25) "
   "SELECT r.* EXCEPT (rid, nn, na), b.watch_id, b.risk_flag AS watch_risk "
   "FROM r LEFT JOIN best b ON b.rid = r.rid AND b.rn = 1",
   "Fuzzy join: no visual template -> sql (normalised Levenshtein, best match)")

sq("returns_geo", ["fuzzy_watchlist", "purchase_store"],
   "SELECT * EXCEPT (raw_km), CASE WHEN raw_km IS NULL OR raw_km > 5 THEN 'N' ELSE 'Y' END AS within_5km, "
   "ROUND(raw_km, 3) AS store_distance_km "
   "FROM (SELECT f.*, p.purchase_store_id, p.customer_id, "
   "CASE WHEN f.return_lat IS NULL OR f.return_lon IS NULL OR p.store_lat IS NULL OR p.store_lon IS NULL THEN NULL ELSE "
   "2 * 6371.0088 * ASIN(SQRT(POW(SIN(RADIANS(p.store_lat - f.return_lat) / 2), 2) + COS(RADIANS(f.return_lat)) * "
   "COS(RADIANS(p.store_lat)) * POW(SIN(RADIANS(p.store_lon - f.return_lon) / 2), 2))) END AS raw_km, "
   "CASE WHEN f.watch_id IS NULL THEN 'N' ELSE 'Y' END AS fuzzy_hit "
   "FROM fuzzy_watchlist f LEFT JOIN purchase_store p ON p.purchase_id = f.purchase_id) x",
   "Geo join: no visual template -> sql (haversine)")

# Group with first/last ordered + concat + count: aggregate 2.0.0 expression arguments (visual)
agg("reason_codes_dedup", "src_reason_codes", ["code"], [
    ("-", "MAX_BY(description, effective_from)", "description_last", True),
    ("-", "MIN_BY(category, effective_from)", "category_first", True),
    ("COUNT", "1", "count", True)], "Group first/last ordered via aggregate 2.0.0 expression args")

join("join_reason", "returns_geo", "reason_codes_dedup", "inner", [("reason_code", "code")], "",
     [], [("description_last", "reason_text", True), ("code", None, False), ("category_first", None, False), ("count", None, False)],
     "Join 1/3 INNER (v4) reason lookup (drops unknown RX7)")
join("join_cust", "join_reason", "customers_dedup", "left", [("customer_id", "customer_id")],
     "instr(lower(t0.customer_name), lower(t1.last_name)) > 0", [],
     [("segment", "cust_segment", True), ("customer_id", None, False), ("full_name", None, False), ("address", None, False),
      ("email", None, False), ("country", None, False), ("last_name", None, False)],
     "Join 2/3 LEFT (v4) customer, CONTAINS as join_conditions")
join("join_region", "join_cust", "src_store_regions", "right", [("purchase_store_id", "store_id")], "", [],
     [("region", "store_region", True), ("store_id", None, False)],
     "Join 3/3 RIGHT (v4) store regions")
flt("enrich_pf", "join_region", "return_id IS NOT NULL", "postFilter")

join("join_policy", "enrich_pf", "src_channel_policy", "full", [("return_source", "channel")],
     "CAST(t0.return_ts AS DATE) BETWEEN CAST(t1.valid_from AS DATE) AND CAST(t1.valid_to AS DATE)", [],
     [("max_days_to_return", "policy_max_days", True), ("channel", None, False), ("policy_note", None, False),
      ("valid_from", None, False), ("valid_to", None, False)],
     "FULL (v4) channel policy; WITHIN_RANGE as join_conditions")
flt("policy_pf", "join_policy", "return_id IS NOT NULL", "postFilter")

tr("prep_scored", "policy_pf", [
    "*",
    "CASE WHEN refund_amount < 50 THEN 'LOW' WHEN refund_amount < 200 THEN 'MID' WHEN refund_amount >= 200 THEN 'HIGH' END AS refund_band",
    "CAST(return_ts AS DATE) AS return_day",
    "UNIX_TIMESTAMP(return_ts) * 100 + COALESCE(reason_item, 0) AS event_seq"], "Binner + GREL-equivalents")

sq("win_velocity", ["prep_scored"],
   "SELECT *, COUNT(*) OVER w AS returns_30d, SUM(refund_amount) OVER w AS refund_30d, "
   "RANK() OVER (PARTITION BY customer_id ORDER BY return_day) AS rank_day FROM prep_scored "
   "WINDOW w AS (PARTITION BY customer_id ORDER BY return_day RANGE BETWEEN INTERVAL 30 DAYS PRECEDING AND CURRENT ROW)",
   "Window value-range frame (no visual Window template)")
sq("win_sequence", ["win_velocity"],
   "SELECT *, LAG(return_day, 1) OVER (PARTITION BY customer_id ORDER BY event_seq) AS prev_return_day, "
   "LEAD(return_day, 1) OVER (PARTITION BY customer_id ORDER BY event_seq) AS next_return_day FROM win_velocity",
   "Window lag/lead")

# Split VALUES via filter 3.0.0 excluded_data port (visual chain, no duplicated predicates)
flt("split_remote", "win_sequence", "return_source IN ('online', 'marketplace')", "Split output 0 (filtered_data)")
flt("split_store", {"node": "split_remote", "output_port": "excluded_data"}, "return_source = 'instore'",
    "Split output 1: fed by excluded_data of split_remote")
add("returns_quarantine_f", "transform", "Split default + missing = excluded_data of the last filter",
    [{"node": "split_store", "output_port": "excluded_data"}], version="1.0.0", expressions=["*"])
tr("remote_tag", "split_remote", ["*", "'remote' AS split_branch"], "origin column")
tr("store_tag", "split_store", ["*", "'store' AS split_branch"], "origin column")
add("returns_scored", "combine", "Stack split branches 0+1 (UNION ALL)", [
    {"node": "remote_tag", "input_port": "data"}, {"node": "store_tag", "input_port": "data"}],
    version="2.0.0", operator="UNION", quantifier="ALL", union_by_name=True, allow_missing_columns=False)

# Group customer_profile: pre-filter (filter 3) + aggregate 2.0.0 expression arguments
flt("profile_prefilter", "returns_scored", "refund_amount > 0", "Group pre-filter formula")
agg("customer_return_profile", "profile_prefilter", ["customer_id"], [
    ("COUNT", "1", "count", True),
    ("SUM", "refund_amount", "refund_amount_sum", False),
    ("AVG", "refund_amount", "refund_amount_avg", False),
    ("MAX", "refund_amount", "refund_amount_max", False),
    ("COUNT_DISTINCT", "purchase_store_id", "purchase_store_id_distinct", False),
    ("-", "ARRAY_JOIN(SORT_ARRAY(COLLECT_SET(reason_code)), '|')", "reason_code_concat", True),
    ("-", "MIN_BY(purchase_store_id, event_seq)", "purchase_store_id_first", True),
    ("-", "MAX_BY(reason_code, event_seq)", "reason_code_last", True),
    ("-", "SUM(CASE WHEN refund_amount >= 300 THEN 1 ELSE 0 END)", "high_value_returns", True),
    ("-", "AVG(CAST(store_distance_km AS DECIMAL(12,3)))", "store_distance_km_avg", True)],
    "Group as ONE aggregate 2.0.0 (expression args; exact decimal avg)")

# Plugin recipe -> inline UDO (python-run-function); logic = plugin's fraud_score/risk_band
PLUGIN_CODE = '''def run(config, inputs, spark):
    from pyspark.sql import functions as F
    df = inputs["data"]
    cnt = F.least(F.col("count"), F.lit(int(config["cap_count"]))) * F.lit(float(config["weight_count"]))
    hv = F.col("high_value_returns") * F.lit(float(config["weight_high_value"]))
    multi = F.when(F.col("purchase_store_id_distinct") >= int(config["multi_store_min"]), F.lit(float(config["multi_store_bonus"]))).otherwise(F.lit(0.0))
    far = F.when(F.col("store_distance_km_avg") > float(config["far_store_km"]), F.lit(float(config["far_store_penalty"]))).otherwise(F.lit(0.0))
    score = F.round(cnt + hv + multi + far, 2)
    out = df.withColumn("fraud_score", score)
    band = (F.when(F.col("fraud_score") >= float(config["band_high"]), F.lit("HIGH"))
             .when(F.col("fraud_score") >= float(config["band_medium"]), F.lit("MEDIUM")).otherwise(F.lit("LOW")))
    return {"data": out.withColumn("risk_band", band)}
'''
udos["fraud_score_plugin"] = {
    "description": "Fraud score plugin (fraud-score 0.3.1): return frequency, high-value returns, store spread, far-store penalty",
    "code": PLUGIN_CODE,
    "properties": {k: {"type": "number", "title": k, "default": v} for k, v in {
        "weight_count": 0.1, "cap_count": 10, "weight_high_value": 0.15, "multi_store_min": 3,
        "multi_store_bonus": 0.2, "far_store_km": 5, "far_store_penalty": 0.25, "band_high": 0.8, "band_medium": 0.4}.items()}}
cs = add("customer_scored", "inline_udo", "Plugin recipe fraud-score -> inline UDO", ["customer_return_profile"],
         config={"weight_count": 0.1, "cap_count": 10, "weight_high_value": 0.15, "multi_store_min": 3,
                 "multi_store_bonus": 0.2, "far_store_km": 5, "far_store_penalty": 0.25, "band_high": 0.8, "band_medium": 0.4})
cs["udo"] = "fraud_score_plugin"
# centile split (nearest rank) -> sql threshold + filter 3.0.0
sq("centile_flag", ["customer_scored"],
   "SELECT c.*, CASE WHEN c.fraud_score >= t.thr THEN 1 ELSE 0 END AS is_top_decile FROM customer_scored c "
   "CROSS JOIN (SELECT element_at(sort_array(collect_list(fraud_score)), CAST(CEIL(0.9 * COUNT(*)) AS INT)) AS thr "
   "FROM customer_scored) t", "CENTILE: no visual template -> sql nearest-rank threshold")
flt("top_decile_customers", "centile_flag", "is_top_decile = 1", "Split CENTILE output 0 (filtered_data)")
add("standard_customers", "transform", "Split CENTILE output 1 = excluded_data", [{"node": "top_decile_customers", "output_port": "excluded_data"}],
    version="1.0.0", expressions=["*"])
sq("topn_top_fraud", ["top_decile_customers"],
   "SELECT * EXCEPT (is_top_decile, rn), rn AS top_rank FROM (SELECT *, ROW_NUMBER() OVER "
   "(ORDER BY fraud_score DESC, customer_id ASC) AS rn FROM top_decile_customers) x WHERE rn <= 40",
   "Top N firstRows 40 -> sql ROW_NUMBER (no verified Top N template)")
sq("topn_low_risk", ["standard_customers"],
   "SELECT * EXCEPT (rn, n, is_top_decile), rn - (n - 20) AS top_rank FROM (SELECT *, ROW_NUMBER() OVER "
   "(ORDER BY fraud_score DESC, customer_id ASC) AS rn, COUNT(*) OVER () AS n FROM standard_customers) x WHERE rn > n - 20",
   "Top N lastRows 20 -> sql window")

agg("distinct_cases", "topn_top_fraud",
    ["customer_id", "count", "refund_amount_sum", "refund_amount_avg", "refund_amount_max", "purchase_store_id_distinct",
     "reason_code_concat", "purchase_store_id_first", "reason_code_last", "high_value_returns", "store_distance_km_avg",
     "fraud_score", "risk_band", "top_rank"], [], "Distinct as aggregate group-by-all")
tr("sync_fraud_cases", "distinct_cases", [
    "customer_id", "`count`", "CAST(refund_amount_sum AS DECIMAL(12,2)) AS refund_amount_sum",
    "CAST(refund_amount_avg AS DECIMAL(12,2)) AS refund_amount_avg", "CAST(refund_amount_max AS DECIMAL(12,2)) AS refund_amount_max",
    "purchase_store_id_distinct", "reason_code_concat", "purchase_store_id_first", "reason_code_last", "high_value_returns",
    "CAST(store_distance_km_avg AS DECIMAL(12,6)) AS store_distance_km_avg", "CAST(fraud_score AS DECIMAL(4,2)) AS fraud_score",
    "risk_band", "CAST(top_rank AS INT) AS top_rank"], "Sync casts (Sort dropped: Delta unordered, no semantic)")

# ------------------------------------------------------------------ reporting
flt("alerts_f", "returns_scored", "refund_amount >= 300 AND (fuzzy_hit = 'Y' OR within_5km = 'N')", "Python 2-output: visual filter")
tr("fraud_alerts_sel", "alerts_f", ["return_id", "reason_item", "purchase_id", "customer_id", "refund_amount", "watch_id",
                                    "store_distance_km", "within_5km", "fuzzy_hit"], "column selection")
sq("store_risk_summary", ["returns_scored"],
   "SELECT purchase_store_id AS store_id, COUNT(DISTINCT return_id) AS returns_n, "
   "COUNT(DISTINCT CASE WHEN refund_amount >= 300 AND (fuzzy_hit = 'Y' OR within_5km = 'N') THEN return_id END) AS alerts_n "
   "FROM returns_scored GROUP BY purchase_store_id", "Python 2-output: visual sql")
add("store_return_kpis", "python", "PySpark recipe -> python (v1 body)", [ "returns_scored"], version="1.0.0", code=(
    "from pyspark.sql import functions as F\n"
    "df = data[0]\n"
    "result = (df.groupBy('purchase_store_id')\n"
    "           .agg(F.countDistinct('return_id').alias('returns_n'),\n"
    "                F.sum('refund_amount').cast('decimal(14,2)').alias('refund_total'),\n"
    "                F.countDistinct(F.when(F.col('within_5km') == 'Y', F.col('return_id'))).alias('within_5km_n'))\n"
    "           .withColumnRenamed('purchase_store_id', 'store_id'))"))
tr("weekly_prep", "returns_scored", ["return_id", "CAST(DATE_TRUNC('week', return_day) AS DATE) AS week_start"],
   "R recipe: week start (Monday)")
agg("weekly_return_rate", "weekly_prep", ["week_start"], [("COUNT_DISTINCT", "return_id", "returns_n", False)],
    "R recipe -> visual aggregate 2.0.0")
add("env_config", "python", "Project variables -> env_config", None, version="1.0.0", code=(
    "result = spark.createDataFrame([('2025-05-01', '2025-12-31')], ['analysis_start', 'analysis_end'])"))
sq("tmp_returns_distinct", ["returns_scored"],
   "SELECT return_id, purchase_store_id, return_day, reason_text FROM ("
   "SELECT r.*, ROW_NUMBER() OVER (PARTITION BY return_id ORDER BY reason_item ASC NULLS LAST) AS rn FROM returns_scored r) t "
   "WHERE rn = 1", "SQL script: DISTINCT ON -> ROW_NUMBER")
sq("fraud_daily_panel", ["stores_prep", "tmp_returns_distinct", "env_config"],
   "SELECT g.store_id, g.d AS panel_date, COUNT(DISTINCT r.return_id) AS returns_n, "
   "COUNT(DISTINCT CASE WHEN r.reason_text ILIKE '%damag%' THEN r.return_id END) AS damaged_n "
   "FROM (SELECT s.store_id, d FROM stores_prep s CROSS JOIN env_config e "
   "LATERAL VIEW EXPLODE(SEQUENCE(CAST(e.analysis_start AS DATE), CAST(e.analysis_end AS DATE), INTERVAL 1 DAY)) x AS d) g "
   "LEFT JOIN tmp_returns_distinct r ON r.purchase_store_id = g.store_id AND r.return_day = g.d "
   "GROUP BY g.store_id, g.d", "generate_series -> SEQUENCE + EXPLODE")

# fraud_low_risk_sample: output of the lastRows Top N
out("out_returns_scored", "returns_scored", "returns_scored")
out("out_returns_quarantine", "returns_quarantine_f", "returns_quarantine")
out("out_customer_return_profile", "customer_return_profile", "customer_return_profile")
out("out_customer_scored", "customer_scored", "customer_scored")
out("out_fraud_cases", "sync_fraud_cases", "fraud_cases")
out("out_fraud_low_risk_sample", "topn_low_risk", "fraud_low_risk_sample")
out("out_fraud_alerts", "fraud_alerts_sel", "fraud_alerts")
out("out_store_risk_summary", "store_risk_summary", "store_risk_summary")
out("out_store_return_kpis", "store_return_kpis", "store_return_kpis")
out("out_weekly_return_rate", "weekly_return_rate", "weekly_return_rate")
out("out_fraud_daily_panel", "fraud_daily_panel", "fraud_daily_panel")

README = """# RETURNS_FRAUD (FIXED)
Converted with the skill + fixes from LEARNINGS.md. Operators from the Informatica v2 generator:
combine 2.0.0 (4-input stack, union_by_name), aggregate 2.0.0 (group-by-all distinct, Group with expression
arguments, reason dedupe, weekly rate), join 4.0.0 (3 joins incl. WITHIN_RANGE/CONTAINS as join conditions,
FULL policy join), filter 3.0.0 (split chains via excluded_data), output 4.0.0, inline_udo (plugin fraud-score).
sql 1.0.0 stays for: fuzzy join, geo join, window, CENTILE threshold, Top N, SQL script panel, online ArrayFolder.
python 1.0.0 (PySpark recipe, env_config). Scenarios / jobs: see designer/job_*.json.
"""
spec = {"name": "RETURNS_FRAUD", "readme": README, "nodes": nodes, "inline_udos": udos}
os.makedirs(OUTDIR, exist_ok=True)
json.dump(spec, open(os.path.join(OUTDIR, "RETURNS_FRAUD.spec.json"), "w"), indent=1, ensure_ascii=False)
nb = G.build(spec)
json.dump(nb, open(os.path.join(OUTDIR, "RETURNS_FRAUD.designer.ipynb"), "w"), indent=1, ensure_ascii=False)
print("fixed nodes:", len(nodes), "udos:", list(udos))
