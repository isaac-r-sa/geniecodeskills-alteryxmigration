#!/usr/bin/env python3
"""BASELINE conversion of RETURNS_FRAUD following dataikuToLakeflowDesigner/SKILL.md as it is today,
using the skill's own v1 generator (tools/designer_gen_v1.py, unmodified copy).
Writes baseline/RETURNS_FRAUD.spec.json and baseline/RETURNS_FRAUD.designer.ipynb."""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
import designer_gen_v1 as G

FQ = "daphnedemos_catalog.mig_cx_dku_02"
ACC = {"ö": "o", "ä": "a", "ü": "u", "ß": "s", "é": "e", "è": "e", "ê": "e", "ë": "e", "á": "a", "à": "a", "â": "a",
       "í": "i", "ì": "i", "î": "i", "ó": "o", "ò": "o", "ô": "o", "ú": "u", "ù": "u", "û": "u", "ç": "c", "ñ": "n",
       "ø": "o", "æ": "a"}
SRC, DST = "".join(ACC), "".join(ACC.values())
assert len(SRC) == len(DST)


def NORM(x):
    return f"TRIM(REGEXP_REPLACE(REGEXP_REPLACE(TRANSLATE(LOWER({x}), '{SRC}', '{DST}'), '[^a-z0-9 ]', ''), ' +', ' '))"


nodes = []


def add(id_, template, desc="", inputs=None, **config):
    n = {"id": id_, "template": template, "desc": desc, "config": config}
    if inputs is not None:
        n["inputs"] = inputs
    nodes.append(n)


def src(name):
    add(f"src_{name}", "source", f"DSS dataset {name} (synthetic UC copy)", table_source={"tableName": f"{FQ}.src_{name}"})


def tr(id_, inp, exprs, desc=""):
    add(id_, "transform", desc, [inp], expressions=exprs)


def flt(id_, inp, cond, desc=""):
    add(id_, "filter", desc, [inp], condition=cond)


def jn(id_, left, right, jtype, cond, exprs, desc=""):
    add(id_, "join", desc, [{"node": left, "input_port": "left"}, {"node": right, "input_port": "right"}],
        join_type=jtype, join_conditions=cond, expressions=exprs)


def sq(id_, inputs, query, desc=""):
    add(id_, "sql", desc, inputs, query=query)


def cb(id_, a, b, desc=""):
    add(id_, "combine", desc, [{"node": a, "input_port": "data_0"}, {"node": b, "input_port": "data_1"}],
        operator="UNION", quantifier="ALL")


def out(id_, inp, table):
    add(id_, "output", f"target {table}", [inp], catalog="daphnedemos_catalog", schema="mig_cx_dku_02", table_name=table)


def py(id_, inputs, code, desc=""):
    add(id_, "python", desc, inputs, code=code)


SOURCES = ["stores", "customers_raw", "purchases", "returns_online_raw", "returns_instore", "returns_marketplace_raw",
           "returns_legacy_raw", "watchlist_raw", "reason_codes", "store_regions", "channel_policy"]
for s_ in SOURCES:
    src(s_)

# --- stores / customers / purchases
tr("stores_prep", "src_stores", [
    "store_id", "TRIM(store_name) AS store_name", "address",
    "CASE WHEN TRIM(city) IS NULL OR TRIM(city) = '' THEN 'UNKNOWN' ELSE TRIM(city) END AS city",
    "postcode", "store_status", "TRY_CAST(NULLIF(TRIM(lat), '') AS DOUBLE) AS lat", "TRY_CAST(NULLIF(TRIM(lon), '') AS DOUBLE) AS lon"],
   "Prepare: TRIM, FillEmpty city. GeoPointCreator dropped (no downstream use; MANUAL)")
tr("customers_prep", "src_customers_raw", [
    "customer_id", "TRIM(full_name) AS full_name", "TRIM(address) AS address", "LOWER(email) AS email",
    "CASE WHEN UPPER(TRIM(segment)) IS NULL OR UPPER(TRIM(segment)) = '' THEN 'UNKNOWN' ELSE UPPER(TRIM(segment)) END AS segment",
    "UPPER(TRIM(country)) AS country", "REGEXP_EXTRACT(TRIM(full_name), '([^ ]*)$', 1) AS last_name"],
   "Prepare: mass TRIM (PATTERN), case, FillEmpty, GREL last token")
sq("customers_dedup", ["customers_prep"],
   "SELECT DISTINCT customer_id, full_name, address, email, segment, country, last_name FROM customers_prep",
   "Distinct on customer_id (dirty duplicates are identical after clean)")
tr("sync_purchases", "src_purchases", [
    "purchase_id", "customer_id", "store_id", "CAST(purchase_ts AS TIMESTAMP) AS purchase_ts",
    "TRY_CAST(NULLIF(amount, '') AS DECIMAL(12,2)) AS amount", "currency"], "Sync casts")
flt("eur_only", "sync_purchases", "currency = 'EUR'", "Join pre-filter currency = EUR")
jn("purchase_store", "eur_only", "stores_prep", "inner", "left.store_id = right.store_id", [
    "left.purchase_id AS purchase_id", "left.customer_id AS customer_id", "left.store_id AS purchase_store_id",
    "right.lat AS store_lat", "right.lon AS store_lon"], "Join INNER purchases x stores")

# --- online channel
tr("on_flat", "src_returns_online_raw", [
    "return_id", "purchase_id", "customer_name", "ship_address AS customer_address",
    "CAST(return_ts AS TIMESTAMP) AS return_ts", "client_ip", "user_agent",
    "TRY_CAST(return_lat AS DOUBLE) AS return_lat", "TRY_CAST(return_lon AS DOUBLE) AS return_lon",
    "from_json(return_payload, 'struct<reason:struct<code:string,detail:string>,reasons:array<string>,"
    "refund:struct<amount:string,restock_fee:string>>') AS pl"], "JSONFlattener (from_json struct)")
tr("on_enrich", "on_flat", [
    "return_id", "purchase_id", "customer_name", "customer_address", "return_ts", "return_lat", "return_lon",
    "pl.reasons AS pl_reasons", "pl.reason.code AS pl_reason_code",
    "CAST(pl.refund.amount AS DOUBLE) - CAST(pl.refund.restock_fee AS DOUBLE) AS refund_amount",
    "CASE WHEN user_agent LIKE '%Edg/%' THEN 'Edge' WHEN user_agent LIKE '%iPhone%' THEN 'Mobile Safari' "
    "WHEN user_agent LIKE '%Android%' THEN 'Chrome Mobile' WHEN user_agent LIKE '%Chrome%' THEN 'Chrome' "
    "WHEN user_agent LIKE '%Firefox%' THEN 'Firefox' ELSE 'Safari' END AS device_family",
    "CASE WHEN SUBSTRING_INDEX(client_ip, '.', 1) = '85' THEN 'DE' WHEN SUBSTRING_INDEX(client_ip, '.', 1) = '91' THEN 'HU' "
    "WHEN SUBSTRING_INDEX(client_ip, '.', 1) = '176' THEN 'AT' WHEN SUBSTRING_INDEX(client_ip, '.', 1) = '2' THEN 'GB' "
    "WHEN SUBSTRING_INDEX(client_ip, '.', 1) = '46' THEN 'SE' END AS ip_country",
    "ROUND(2 * 6371.0088 * ASIN(SQRT(POW(SIN(RADIANS(return_lat - 50.1109) / 2), 2) + COS(RADIANS(50.1109)) * "
    "COS(RADIANS(return_lat)) * POW(SIN(RADIANS(return_lon - 8.6821) / 2), 2))), 3) AS hub_distance_km",
    "CASE WHEN return_lat IS NOT NULL THEN 'GEO' ELSE 'NO_GEO' END AS geo_class"],
   "NumericalCombinator, UserAgentParser+GeoIP (emulated: MANUAL), GeoDistance (haversine), CustomPython row rule -> CASE")
tr("on_dummy", "on_enrich", ["*", "CASE WHEN pl_reason_code = 'R03' THEN 1 ELSE 0 END AS pl_reason_code_R03"],
   "Unfold dummy column -> CASE")
sq("fold_online", ["on_dummy"],
   "SELECT t.return_id, t.purchase_id, t.customer_name, t.customer_address, t.return_ts, t.refund_amount, "
   "r.reason_code, r.reason_pos + 1 AS reason_item, t.return_lat, t.return_lon, t.device_family, t.ip_country, "
   "t.pl_reason_code_R03, t.hub_distance_km, t.geo_class, 'online' AS return_source "
   "FROM on_dummy t LATERAL VIEW POSEXPLODE(t.pl_reasons) r AS reason_pos, reason_code",
   "ArrayFolder -> sql LATERAL VIEW POSEXPLODE (per skill table)")

# --- instore / marketplace / legacy
tr("sync_instore", "src_returns_instore", [
    "return_id", "purchase_id", "store_id", "customer_name", "customer_address",
    "CAST(return_ts AS TIMESTAMP) AS return_ts", "TRY_CAST(NULLIF(refund_amount, '') AS DECIMAL(12,2)) AS refund_amount",
    "reason_code", "TRY_CAST(NULLIF(return_lat, '') AS DOUBLE) AS return_lat",
    "TRY_CAST(NULLIF(return_lon, '') AS DOUBLE) AS return_lon"], "Sync casts")
tr("mp_prep", "src_returns_marketplace_raw", [
    "return_id", "purchase_id", "buyer_name AS customer_name", "buyer_address AS customer_address",
    "CASE WHEN reason_code IS NULL OR TRIM(reason_code) = '' THEN 'R99' ELSE TRIM(reason_code) END AS reason_code",
    "CAST(return_date AS TIMESTAMP) AS return_ts", "TRY_CAST(NULLIF(refund_amount, '') AS DECIMAL(12,2)) AS refund_amount"],
   "FillEmpty reason R99, renamers, DateParser (cast)")
tr("lg_prep", "src_returns_legacy_raw", [
    "ret_no AS return_id", "purchase_id", "store_id", "cust_nm AS customer_name", "cust_addr AS customer_address",
    "TRY_TO_TIMESTAMP(ret_dt, 'dd.MM.yyyy') AS return_ts", "TRY_CAST(NULLIF(amt, '') AS DECIMAL(12,2)) AS refund_amount",
    "rsn AS reason_code"], "DateParser dd.MM.yyyy, renamers")
flt("lg_valid", "lg_prep", "return_ts IS NOT NULL", "RemoveRowsOnEmpty return_ts")

CANON = [("return_id", "STRING"), ("return_source", "STRING"), ("purchase_id", "STRING"), ("customer_name", "STRING"),
         ("customer_address", "STRING"), ("return_ts", "TIMESTAMP"), ("refund_amount", "DECIMAL(12,2)"),
         ("reason_code", "STRING"), ("reason_item", "INT"), ("store_id", "STRING"), ("return_lat", "DOUBLE"),
         ("return_lon", "DOUBLE"), ("device_family", "STRING"), ("ip_country", "STRING"), ("pl_reason_code_R03", "INT"),
         ("hub_distance_km", "DOUBLE"), ("geo_class", "STRING")]


def align(id_, inp, present, literal_source):
    exprs = []
    for c, t in CANON:
        if c == "return_source":
            exprs.append(f"'{literal_source}' AS return_source")
        elif c in present:
            exprs.append(f"CAST({c} AS {t}) AS {c}")
        else:
            exprs.append(f"CAST(NULL AS {t}) AS {c}")
    tr(id_, inp, exprs, f"Align to union of schemas: missing columns -> NULL ({literal_source})")


align("al_online", "fold_online", {c for c, _ in CANON} - {"store_id"}, "online")
align("al_instore", "sync_instore", {"return_id", "purchase_id", "store_id", "customer_name", "customer_address", "return_ts",
                                     "refund_amount", "reason_code", "return_lat", "return_lon"}, "instore")
align("al_marketplace", "mp_prep", {"return_id", "purchase_id", "customer_name", "customer_address", "return_ts",
                                    "refund_amount", "reason_code"}, "marketplace")
align("al_legacy", "lg_valid", {"return_id", "purchase_id", "store_id", "customer_name", "customer_address", "return_ts",
                                "refund_amount", "reason_code"}, "legacy")
cb("u_1", "al_online", "al_instore", "Stack input 1+2 (combine = by position, aligned)")
cb("u_2", "u_1", "al_marketplace", "Stack +3")
cb("returns_stacked", "u_2", "al_legacy", "Stack +4 (4 inputs as a chain of 3 combines)")

# --- fuzzy watchlist (sql)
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
   "Fuzzy join -> sql LEVENSHTEIN (normalised, best match, tie watch_id)")

# --- geo join (sql) + flags + round
sq("returns_geo", ["fuzzy_watchlist", "purchase_store"],
   "SELECT * EXCEPT (raw_km) , CASE WHEN raw_km IS NULL OR raw_km > 5 THEN 'N' ELSE 'Y' END AS within_5km, "
   "ROUND(raw_km, 3) AS store_distance_km "
   "FROM (SELECT f.*, p.purchase_store_id, p.customer_id, "
   "CASE WHEN f.return_lat IS NULL OR f.return_lon IS NULL OR p.store_lat IS NULL OR p.store_lon IS NULL THEN NULL ELSE "
   "2 * 6371.0088 * ASIN(SQRT(POW(SIN(RADIANS(p.store_lat - f.return_lat) / 2), 2) + COS(RADIANS(f.return_lat)) * "
   "COS(RADIANS(p.store_lat)) * POW(SIN(RADIANS(p.store_lon - f.return_lon) / 2), 2))) END AS raw_km, "
   "CASE WHEN f.watch_id IS NULL THEN 'N' ELSE 'Y' END AS fuzzy_hit "
   "FROM fuzzy_watchlist f LEFT JOIN purchase_store p ON p.purchase_id = f.purchase_id) x",
   "Geo join (LEFT on purchase, haversine, radius flag from raw distance) + flags + round")

# --- reason dedupe (group first/last) + join chain
sq("reason_codes_dedup", ["src_reason_codes"],
   "SELECT code, MAX_BY(description, effective_from) AS description_last, MIN_BY(category, effective_from) AS category_first, "
   "COUNT(*) AS count FROM src_reason_codes GROUP BY code",
   "Group with last/first ordered by effective_from -> sql MAX_BY/MIN_BY")
jn("join_reason", "returns_geo", "reason_codes_dedup", "inner", "left.reason_code = right.code",
   ["left.*", "right.description_last AS reason_text"], "Join 1/3: INNER reason (drops unknown RX7)")
jn("join_cust", "join_reason", "customers_dedup", "left",
   "left.customer_id = right.customer_id AND INSTR(LOWER(left.customer_name), LOWER(right.last_name)) > 0",
   ["left.*", "right.segment AS cust_segment"], "Join 2/3: LEFT customer, CONTAINS -> INSTR")
jn("join_region", "join_cust", "src_store_regions", "right", "left.purchase_store_id = right.store_id",
   ["left.*", "right.region AS store_region"], "Join 3/3: RIGHT store_regions")
flt("enrich_pf", "join_region", "return_id IS NOT NULL", "postFilter return_id not null")

jn("join_policy", "enrich_pf", "src_channel_policy", "full",
   "left.return_source = right.channel AND CAST(left.return_ts AS DATE) BETWEEN CAST(right.valid_from AS DATE) AND CAST(right.valid_to AS DATE)",
   ["left.*", "CAST(right.max_days_to_return AS INT) AS policy_max_days"], "Join FULL channel policy WITHIN_RANGE -> BETWEEN")
flt("policy_pf", "join_policy", "return_id IS NOT NULL", "postFilter")

tr("prep_scored", "policy_pf", [
    "*",
    "CASE WHEN refund_amount < 50 THEN 'LOW' WHEN refund_amount < 200 THEN 'MID' WHEN refund_amount >= 200 THEN 'HIGH' END AS refund_band",
    "CAST(return_ts AS DATE) AS return_day",
    "UNIX_TIMESTAMP(return_ts) * 100 + COALESCE(reason_item, 0) AS event_seq"], "Binner, GREL date/event ordering")

# --- windows (sql)
sq("win_velocity", ["prep_scored"],
   "SELECT *, COUNT(*) OVER w AS returns_30d, SUM(refund_amount) OVER w AS refund_30d, "
   "RANK() OVER (PARTITION BY customer_id ORDER BY return_day) AS rank_day FROM prep_scored "
   "WINDOW w AS (PARTITION BY customer_id ORDER BY return_day RANGE BETWEEN INTERVAL 30 DAYS PRECEDING AND CURRENT ROW)",
   "Window value-range frame 30 days (attempt: RANGE INTERVAL) + rank")
sq("win_sequence", ["win_velocity"],
   "SELECT *, LAG(return_day, 1) OVER (PARTITION BY customer_id ORDER BY event_seq) AS prev_return_day, "
   "LEAD(return_day, 1) OVER (PARTITION BY customer_id ORDER BY event_seq) AS next_return_day FROM win_velocity",
   "Window lag/lead")

# --- split and stack
flt("split_remote", "win_sequence", "return_source IN ('online', 'marketplace')", "Split VALUES -> output 0")
flt("split_store", "win_sequence", "return_source = 'instore'", "Split VALUES -> output 1")
flt("returns_quarantine_f", "win_sequence",
    "NOT (COALESCE(return_source, '') IN ('online', 'marketplace', 'instore'))", "Split default + missing -> output 2")
tr("remote_tag", "split_remote", ["*", "'remote' AS split_branch"], "origin column")
tr("store_tag", "split_store", ["*", "'store' AS split_branch"], "origin column")
cb("returns_scored", "remote_tag", "store_tag", "Stack split branches 0+1")

# --- customer profile (sql group)
sq("customer_return_profile", ["returns_scored"],
   "SELECT customer_id, COUNT(*) AS count, SUM(refund_amount) AS refund_amount_sum, AVG(refund_amount) AS refund_amount_avg, "
   "MAX(refund_amount) AS refund_amount_max, COUNT(DISTINCT purchase_store_id) AS purchase_store_id_distinct, "
   "ARRAY_JOIN(SORT_ARRAY(COLLECT_SET(reason_code)), '|') AS reason_code_concat, "
   "MIN_BY(purchase_store_id, event_seq) AS purchase_store_id_first, MAX_BY(reason_code, event_seq) AS reason_code_last, "
   "SUM(CASE WHEN refund_amount >= 300 THEN 1 ELSE 0 END) AS high_value_returns, AVG(store_distance_km) AS store_distance_km_avg "
   "FROM returns_scored WHERE refund_amount > 0 GROUP BY customer_id",
   "Group: pre-filter, first/last ordered, concat distinct sorted, custom SQL agg -> sql")

# --- alerts (python 2-output rewritten visually) and summary
flt("alerts_f", "returns_scored", "refund_amount >= 300 AND (fuzzy_hit = 'Y' OR within_5km = 'N')", "pandas alerts -> filter")
tr("fraud_alerts_sel", "alerts_f", ["return_id", "reason_item", "purchase_id", "customer_id", "refund_amount", "watch_id",
                                    "store_distance_km", "within_5km", "fuzzy_hit"], "column selection")
sq("store_risk_summary", ["returns_scored"],
   "SELECT purchase_store_id AS store_id, COUNT(DISTINCT return_id) AS returns_n, "
   "COUNT(DISTINCT CASE WHEN refund_amount >= 300 AND (fuzzy_hit = 'Y' OR within_5km = 'N') THEN return_id END) AS alerts_n "
   "FROM returns_scored GROUP BY purchase_store_id", "pandas summary -> sql")

# --- pyspark -> python
py("store_return_kpis", ["returns_scored"],
   "from pyspark.sql import functions as F\n"
   "df = data[0]\n"
   "result = (df.groupBy('purchase_store_id')\n"
   "           .agg(F.countDistinct('return_id').alias('returns_n'),\n"
   "                F.sum('refund_amount').cast('decimal(14,2)').alias('refund_total'),\n"
   "                F.countDistinct(F.when(F.col('within_5km') == 'Y', F.col('return_id'))).alias('within_5km_n'))\n"
   "           .withColumnRenamed('purchase_store_id', 'store_id'))",
   "PySpark recipe -> python (already Spark)")

# --- SQL script (PostgreSQL) -> sql operators
add("env_config", "python", "Project variables -> env_config (1-row DataFrame)", None,
    code="result = spark.createDataFrame([('2025-05-01', '2025-12-31')], ['analysis_start', 'analysis_end'])")
sq("tmp_returns_distinct", ["returns_scored"],
   "SELECT return_id, purchase_store_id, return_day, reason_text FROM ("
   "SELECT r.*, ROW_NUMBER() OVER (PARTITION BY return_id ORDER BY reason_item ASC NULLS LAST) AS rn FROM returns_scored r) t "
   "WHERE rn = 1",
   "SQL script: CREATE TEMP TABLE ... DISTINCT ON -> ROW_NUMBER")
sq("fraud_daily_panel", ["stores_prep", "tmp_returns_distinct", "env_config"],
   "SELECT g.store_id, g.d AS panel_date, COUNT(DISTINCT r.return_id) AS returns_n, "
   "COUNT(DISTINCT CASE WHEN r.reason_text ILIKE '%damag%' THEN r.return_id END) AS damaged_n "
   "FROM (SELECT s.store_id, d FROM stores_prep s CROSS JOIN env_config e "
   "LATERAL VIEW EXPLODE(SEQUENCE(CAST(e.analysis_start AS DATE), CAST(e.analysis_end AS DATE), INTERVAL 1 DAY)) x AS d) g "
   "LEFT JOIN tmp_returns_distinct r ON r.purchase_store_id = g.store_id AND r.return_day = g.d "
   "GROUP BY g.store_id, g.d",
   "generate_series -> SEQUENCE + EXPLODE, FILTER -> COUNT(DISTINCT CASE), ILIKE kept")

# --- targets
out("out_returns_scored", "returns_scored", "returns_scored")
out("out_returns_quarantine", "returns_quarantine_f", "returns_quarantine")
out("out_customer_return_profile", "customer_return_profile", "customer_return_profile")
out("out_fraud_alerts", "fraud_alerts_sel", "fraud_alerts")
out("out_store_risk_summary", "store_risk_summary", "store_risk_summary")
out("out_store_return_kpis", "store_return_kpis", "store_return_kpis")
out("out_fraud_daily_panel", "fraud_daily_panel", "fraud_daily_panel")

README = """# RETURNS_FRAUD (BASELINE, skill as it is today)
Converted with dataikuToLakeflowDesigner/SKILL.md + the v1 designer_gen.py, no fixes.
NOT produced (MANUAL per skill): plugin recipe fraud-score (customer_scored, fraud_cases, fraud_low_risk_sample),
split CENTILE (depends on the plugin), R recipe weekly_return_rate, GeoPointCreator (store_point), scenarios.
Emulated by hand: UserAgentParser, GeoIP (CASE on UA / first octet).
"""
spec = {"name": "RETURNS_FRAUD", "readme": README, "nodes": nodes}
json.dump(spec, open(os.path.join(HERE, "RETURNS_FRAUD.spec.json"), "w"), indent=1)
nb = G.build(spec)
json.dump(nb, open(os.path.join(HERE, "RETURNS_FRAUD.designer.ipynb"), "w"), indent=1, ensure_ascii=False)
print("baseline nodes:", len(nodes))
