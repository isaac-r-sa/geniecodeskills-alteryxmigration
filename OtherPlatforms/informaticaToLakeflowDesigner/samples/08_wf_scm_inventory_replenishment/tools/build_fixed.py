#!/usr/bin/env python3
"""Convert wf_SCM_INVENTORY_REPLENISHMENT mappings to Designer files, following informatica-to-vdp SKILL.md as written.
Usage: build_designer.py <GEN_DIR (dir with designer_gen.py + designer_templates.json)> <OUT_DIR>
Writes <OUT_DIR>/<mapping>.spec.json + <OUT_DIR>/<mapping>.designer.ipynb (6 mappings, plus the timer notebook)."""
import json, os, subprocess, sys
GEN, OUTD = sys.argv[1], sys.argv[2]
os.makedirs(OUTD, exist_ok=True)
CAT, SCH = "daphnedemos_catalog", "mig_cx_infa_02"
VOL = f"/Volumes/{CAT}/{SCH}/raw/src"
T = lambda t: f"{CAT}.{SCH}.{t}"


def src(i, t, d):
    return {"id": i, "template": "source", "desc": d, "config": {"table_source": {"tableName": T(t)}}}


def file_src(i, path, d):
    return {"id": i, "template": "source", "desc": d, "config": {"file_source": {"path": path, "format": "csv", "header": True, "inferSchema": False}}}


def prep(i, d, actions, inp):
    return {"id": i, "template": "prepare", "desc": d, "inputs": [inp],
            "config": {"actions": [{"type": "formula", "id": f"a_{i}_{k}", "enabled": True, "target": t, "expression": e} for k, (t, e) in enumerate(actions)]}}


def flt(i, d, cond, inp):
    return {"id": i, "template": "filter", "desc": d, "inputs": [inp],
            "config": {"condition": cond, "condition_model": {"operator": "AND", "groups": [{"operator": "OR", "conditions": [{"type": "expression", "expression": cond}]}]}}}


def ex(node):
    return {"node": node, "output_port": "excluded_data"}


def sel(i, d, cols, inp):
    return {"id": i, "template": "transform", "desc": d, "inputs": [inp],
            "config": {"mode": "select", "edits": [{"column": c} if isinstance(c, str) else {"column": c[0], "alias": c[1]} for c in cols]}}


def jn(i, d, jt, keys, l, r, cond="", right_edits=()):
    return {"id": i, "template": "join", "desc": d, "inputs": [l, r],
            "config": {"join_type": jt, "match_case": True, "multi_table": False,
                       "conditions": [{"left_input": 0, "right_input": 1, "join_keys": [{"left": a, "right": b} for a, b in keys], "join_conditions": cond}],
                       "columns": [{"edits": [], "ordered": []}, {"edits": list(right_edits), "ordered": []}]}}


def drop(*cols):
    return [{"column": c, "checked": False} for c in cols]


def agg(i, d, groups, aggs, inp):
    return {"id": i, "template": "aggregate", "desc": d, "inputs": [inp],
            "config": {"group_bys": [{"expr": g, "type": "expr"} for g in groups],
                       "aggregations": [dict({"columnExpr": {"expr": e, "type": "expr"}, "fn": fn, "alias": a}, **({"percentage": p} if p is not None else {})) for e, fn, a, p in aggs]}}


def cmb(i, d, inps):
    return {"id": i, "template": "combine", "desc": d, "inputs": inps, "config": {"operator": "UNION", "quantifier": "ALL", "union_by_name": True, "allow_missing_columns": False}}


def uq(i, d, keys, sort, inp, all_cols=False):
    return {"id": i, "template": "unique", "desc": d, "inputs": [inp],
            "config": {"unique_by_all_columns": all_cols, "columns": keys, "sort_expressions": [{"columnExpr": {"expr": e, "type": "expr"}, "sortBy": s} for e, s in sort]}}


def srt(i, d, sort, inp):
    return {"id": i, "template": "sort", "desc": d, "inputs": [inp],
            "config": {"sort_expressions": [{"columnExpr": {"expr": e, "type": "expr"}, "sortBy": s} for e, s in sort]}}


def sql(i, d, q, inps):
    return {"id": i, "template": "sql", "desc": d, "config": {"query": q}, "inputs": inps}


def out(i, d, t, inp, mode="overwrite", keys=None):
    c = {"output_type": "table", "catalog": CAT, "schema": SCH, "table_name": t, "write_mode": mode}
    if keys:
        c["merge_keys"] = keys
    return {"id": i, "template": "output", "desc": d, "config": c, "inputs": [inp]}


def write(name, nodes, readme, deps=None):
    spec = {"name": name, "readme": readme, "nodes": nodes}
    if deps:
        spec["dependencies"] = deps
    sp = os.path.join(OUTD, f"{name}.spec.json")
    json.dump(spec, open(sp, "w"), indent=1)
    subprocess.run([sys.executable, os.path.join(GEN, "designer_gen.py"), sp, os.path.join(OUTD, f"{name}.designer.ipynb")], check=True)


# ============================================================ M1 m_ASN_XML_LOAD
ASN_GLOB = f"{VOL}/asn/*.xml"
FROM_XML = ("Header STRUCT<AsnNo: STRING, SupplierCode: STRING, LocCode: STRING, ShipDate: STRING, ShipTs: STRING, ReceiptTs: STRING>, "
            "Lines STRUCT<Line: ARRAY<STRUCT<Sku: STRING, Qty: STRING, UnitCode: STRING>>>")
m1 = [
    sql("xml_raw", "XML source: one ASN document per file (wholetext)",
        f"SELECT _metadata.file_name AS asn_file_name, value AS xml_doc FROM read_files('{ASN_GLOB}', format => 'text', wholetext => true)", []),
    sql("xml_parse", "XML Parser: from_xml with the Header and Lines schema",
        f"SELECT asn_file_name, from_xml(xml_doc, '{FROM_XML}', map('ignoreSurroundingSpaces', 'false')) AS x FROM xml_raw", ["xml_raw"]),
    sql("xml_lines", "One row per Line (document order = posexplode position)",
        "SELECT x.Header.AsnNo AS asn_no_txt, x.Header.SupplierCode AS supplier_txt, x.Header.LocCode AS loc_txt, "
        "x.Header.ShipDate AS ship_date_txt, x.Header.ShipTs AS ship_ts_txt, x.Header.ReceiptTs AS receipt_ts_txt, "
        "p.pos + 1 AS line_no, p.col.Sku AS sku_raw, p.col.Qty AS qty_raw, p.col.UnitCode AS unit_raw "
        "FROM xml_parse LATERAL VIEW posexplode(x.Lines.Line) p AS pos, col", ["xml_parse"]),
    prep("exp_header_line", "EXP_ASN_HEADER + EXP_ASN_LINE_CHECK: trim, upper, LPAD, three date formats, REPLACECHR, IS_NUMBER, reject reason", [
        ("asn_no", "TRIM(asn_no_txt)"),
        ("supplier_code", "UPPER(TRIM(supplier_txt))"),
        ("loc_code", "LPAD(TRIM(loc_txt), 4, '0')"),
        ("ship_date", "COALESCE(TRY_TO_DATE(TRIM(ship_date_txt), 'yyyy-MM-dd'), TRY_TO_DATE(TRIM(ship_date_txt), 'dd/MM/yyyy'), TRY_TO_DATE(TRIM(ship_date_txt), 'yyyyMMdd'))"),
        ("ship_ts", "TRY_TO_TIMESTAMP(ship_ts_txt, 'yyyy-MM-dd HH:mm:ss')"),
        ("receipt_ts", "TRY_TO_TIMESTAMP(receipt_ts_txt, 'yyyy-MM-dd HH:mm:ss')"),
        ("sku_key", "UPPER(REPLACE(TRIM(sku_raw), '_', '-'))"),
        ("qty_num", "TRY_CAST(TRIM(qty_raw) AS DOUBLE)"),
        ("qty", "CAST(TRY_CAST(TRIM(qty_raw) AS DOUBLE) AS INT)"),
        ("unit_code", "CASE WHEN TRIM(unit_raw) = '' OR unit_raw IS NULL THEN 'EA' ELSE UPPER(TRIM(unit_raw)) END"),
        ("reject_reason", "CASE WHEN ship_date IS NULL THEN 'BAD_SHIP_DATE' WHEN NOT (sku_key RLIKE '^SKU-[0-9]{5}$') THEN 'BAD_SKU' "
                          "WHEN qty_num IS NULL OR qty_num <= 0 OR qty_num <> FLOOR(qty_num) THEN 'BAD_QTY' END"),
    ], "xml_lines"),
    flt("flt_valid_asn", "Update Strategy DD_INSERT / DD_REJECT as a filter; excluded = rejected rows (forwarded)",
        "reject_reason IS NULL", "exp_header_line"),
    sel("sel_stg_asn_line", "TGT STG_ASN_LINE column map", ["asn_no", "line_no", "supplier_code", "loc_code", "ship_date", "ship_ts", "receipt_ts",
                                                           "sku_key", "qty", "unit_code"], "flt_valid_asn"),
    out("tgt_stg_asn_line", "STG_ASN_LINE", "stg_asn_line", "sel_stg_asn_line"),
    sel("sel_asn_reject", "TGT ASN_REJECT column map", [("asn_no", "asn_no"), "line_no", ("sku_raw", "sku_raw"), ("qty_raw", "qty_raw"),
                                                        ("ship_date_txt", "ship_date_raw"), "reject_reason"], ex("flt_valid_asn")),
    out("tgt_asn_reject", "ASN_REJECT (forwarded rejects)", "asn_reject", "sel_asn_reject"),
    {"id": "py_task_value", "template": "python", "desc": "Control task: publish TgtSuccessRows for the Decision (dec_ASN_VOLUME).",
     "inputs": ["tgt_stg_asn_line"], "config": {"code": "n = result.count()\ndbutils.jobs.taskValues.set(key='tgt_success_rows', value=int(n))\nprint('tgt_success_rows', n)"}},
]
write("m_ASN_XML_LOAD", m1, "## m_ASN_XML_LOAD (s_m_ASN_XML_LOAD, wklt_ASN_INGEST)\nSupplier ASN XML -> STG_ASN_LINE, rejects -> ASN_REJECT.")

# ============================================================ M2 m_PRODUCT_DYN_CACHE
m2 = [
    file_src("src_product_feed", f"{VOL}/product_feed.csv", "SRC_PRODUCT_FEED (flat file, header)"),
    prep("exp_normalize", "EXP_NORMALIZE: trim/upper keys, default brand, cost ROUND 2, status DECODE, reject reason", [
        ("o_product_key", "UPPER(TRIM(sku_raw))"),
        ("o_product_name", "TRIM(product_name_raw)"),
        ("o_category", "UPPER(TRIM(category_raw))"),
        ("o_brand", "CASE WHEN brand_raw IS NULL OR TRIM(brand_raw) = '' THEN 'UNBRANDED' ELSE UPPER(TRIM(brand_raw)) END"),
        ("o_unit_cost", "ROUND(TRY_CAST(TRIM(unit_cost_raw) AS DECIMAL(12,4)), 2)"),
        ("o_upc", "TRIM(upc_raw)"),
        ("o_status", "CASE UPPER(TRIM(status_raw)) WHEN 'ACTIVE' THEN 'ACTIVE' WHEN 'DISC' THEN 'DISCONTINUED' WHEN 'SUSPENDED' THEN 'SUSPENDED' ELSE 'UNKNOWN' END"),
        ("o_feed_seq", "CAST(feed_seq AS INT)"),
        ("reject_reason", "CASE WHEN NOT (UPPER(TRIM(sku_raw)) RLIKE '^SKU-[0-9]{5}$') THEN 'BAD_SKU' WHEN NOT (TRIM(upc_raw) RLIKE '^[0-9]{12,13}$') THEN 'BAD_UPC' "
                          "WHEN TRY_CAST(TRIM(unit_cost_raw) AS DECIMAL(12,4)) IS NULL OR TRY_CAST(TRIM(unit_cost_raw) AS DECIMAL(12,4)) < 0 THEN 'BAD_COST' END"),
    ], "src_product_feed"),
    flt("flt_valid_product", "Invalid rows -> excluded (DIM_PRODUCT_REJECT)", "reject_reason IS NULL", "exp_normalize"),
    src("src_dim_product_lkp", "dim_product", "LKP_DIM_PRODUCT (lookup on the target table)"),
    sql("sql_dyn_cache", "Dynamic lookup cache replayed in feed order: the cache at row i is the target row (seed, seq 0) or the previous valid row of the same key. NewLookupRow 1 insert, 2 update, 0 no change",
        """WITH seed AS (
  SELECT product_key AS k, 0 AS seq, 1 AS is_seed, CAST(NULL AS INT) AS feed_seq,
         sha2(concat_ws('|', product_name, category, brand, CAST(unit_cost AS DECIMAL(10,2)), upc, status), 256) AS h
  FROM src_dim_product_lkp),
feed AS (
  SELECT o_product_key AS k, o_feed_seq AS seq, 0 AS is_seed, o_feed_seq AS feed_seq,
         sha2(concat_ws('|', o_product_name, o_category, o_brand, CAST(o_unit_cost AS DECIMAL(10,2)), o_upc, o_status), 256) AS h
  FROM flt_valid_product),
st AS (SELECT * FROM seed UNION ALL SELECT * FROM feed),
ev AS (SELECT k, seq, is_seed, feed_seq, h, LAG(h) OVER (PARTITION BY k ORDER BY seq) AS prev_h FROM st)
SELECT f.*, CASE WHEN ev.prev_h IS NULL THEN 1 WHEN ev.prev_h <> ev.h THEN 2 ELSE 0 END AS new_lookup_row
FROM ev JOIN flt_valid_product f ON f.o_feed_seq = ev.feed_seq
WHERE ev.is_seed = 0""", ["flt_valid_product", "src_dim_product_lkp"]),
    flt("rtr_changes", "Router: INSERT / UPDATE groups (new_lookup_row <> 0); NOCHANGE rows are the DEFAULT group (dropped)", "new_lookup_row <> 0", "sql_dyn_cache"),
    uq("uq_last_applied", "One row per key: the last applied (insert/update) feed row, so MERGE sees unique keys", ["o_product_key"],
       [("o_feed_seq", "DESC")], "rtr_changes"),
    sel("sel_dim_product", "TGT DIM_PRODUCT column map (last_feed_seq = feed row)", [("o_product_key", "product_key"), ("o_product_name", "product_name"),
                                                                                    ("o_category", "category"), ("o_brand", "brand"),
                                                                                    ("o_unit_cost", "unit_cost"), ("o_upc", "upc"), ("o_status", "status"),
                                                                                    ("o_feed_seq", "last_feed_seq")], "uq_last_applied"),
    out("tgt_dim_product", "DIM_PRODUCT, Update else Insert", "dim_product", "sel_dim_product", mode="merge", keys=["product_key"]),
    sel("sel_product_reject", "TGT DIM_PRODUCT_REJECT column map", [("o_feed_seq", "feed_seq"), ("sku_raw", "sku_raw"), ("product_name_raw", "product_name_raw"),
                                                                  ("category_raw", "category_raw"), ("brand_raw", "brand_raw"),
                                                                  ("unit_cost_raw", "unit_cost_raw"), ("upc_raw", "upc_raw"), ("status_raw", "status_raw"),
                                                                  "reject_reason"], ex("flt_valid_product")),
]
m2.append(out("tgt_dim_product_reject", "DIM_PRODUCT_REJECT", "dim_product_reject", "sel_product_reject"))
write("m_PRODUCT_DYN_CACHE", m2, "## m_PRODUCT_DYN_CACHE (s_m_PRODUCT_DYN_CACHE)\nProduct feed, dynamic lookup cache, Router, DIM_PRODUCT merge.")

# ============================================================ M3 m_ASN_ENRICH
m3 = [
    src("src_stg_asn_line", "stg_asn_line", "SRC stg_asn_line (from m_ASN_XML_LOAD)"),
    src("src_dim_supplier", "dim_supplier", "DIM_SUPPLIER (shortcut to SCM_SHARED)"),
    prep("exp_enrich", "EXP_ENRICH: DATE_DIFF hours, ADD_TO_DATE 'MM'", [
        ("lead_hours", "(unix_timestamp(receipt_ts) - unix_timestamp(ship_ts)) / 3600"),
        ("next_review_dt", "ADD_MONTHS(ship_date, 1)"),
        ("asn_seq", "REGEXP_EXTRACT(asn_no, '^ASN-[0-9]{4}-([0-9]{6})$', 1)"),
    ], "src_stg_asn_line"),
    jn("lkp_supplier_range", "LKP_SUPPLIER_SCD: equality + range condition, all candidate versions", "left",
       [("supplier_code", "supplier_code")], "exp_enrich", "src_dim_supplier",
       cond="t1.valid_from <= t0.ship_date AND t1.valid_to >= t0.ship_date", right_edits=drop("supplier_code")),
    uq("uniq_supplier_first", "Use First Value: first version by VALID_FROM ASC per input row", [("asn_no", ""), ("line_no", "")],
       [("valid_from", "ASC"), ("version_no", "ASC")], "lkp_supplier_range"),
    src("src_loc_master", "loc_master", "LOC_MASTER (lookup source)"),
    flt("flt_loc_active", "SQL override WHERE ACTIVE_FLAG = 'Y'", "active_flag = 'Y'", "src_loc_master"),
    uq("uniq_loc_latest", "SQL override ORDER BY LOC_CODE, EFFECTIVE_FROM DESC, Use First Value", [("loc_code", "")],
       [("effective_from", "DESC")], "flt_loc_active"),
    jn("lkp_location", "LKP_LOCATION (left join, one row per location)", "left",
       [("loc_code", "loc_code")], "uniq_supplier_first", "uniq_loc_latest", right_edits=drop("loc_code")),
    sel("sel_enriched", "TGT ASN_LINE_ENRICHED column map", ["asn_no", "line_no", "supplier_code", ("supplier_name", "supplier_name"),
                                                           ("supplier_tier", "supplier_tier"), "loc_code", "loc_region", "loc_type",
                                                           "ship_date", "sku_key", "qty", "unit_code", "lead_hours", "next_review_dt", "asn_seq"], "lkp_location"),
    out("tgt_asn_line_enriched", "ASN_LINE_ENRICHED", "asn_line_enriched", "sel_enriched"),
]
# uniq key columns need the exact `columns` list; unique template takes column names
for n in m3:
    if n.get("id") == "uniq_supplier_first":
        n["config"]["columns"] = ["asn_no", "line_no"]
        n["config"]["sort_expressions"] = [{"columnExpr": {"expr": "valid_from", "type": "expr"}, "sortBy": "ASC"}, {"columnExpr": {"expr": "version_no", "type": "expr"}, "sortBy": "ASC"}]
    if n.get("id") == "uniq_loc_latest":
        n["config"]["columns"] = ["loc_code"]
        n["config"]["sort_expressions"] = [{"columnExpr": {"expr": "effective_from", "type": "expr"}, "sortBy": "DESC"}]
write("m_ASN_ENRICH", m3, "## m_ASN_ENRICH (s_m_ASN_ENRICH, wklt_SUPPLIER_LOOKUP)\nSupplier SCD2 range lookup + location SQL override.")

# ============================================================ M4 m_INV_SNAPSHOT_DELTA_DOS
M4_WIN = "snapshot_date BETWEEN DATE '2026-11-24' AND DATE '2026-12-07'"
m4 = [
    src("src_inv_snapshot", "inv_snapshot_stage", "SRC INV_SNAPSHOT_STAGE (one source, three pipelines)"),
    uq("srt_distinct", "Sorter Distinct (all ports)", [], [], "src_inv_snapshot", all_cols=True),
    flt("flt_session_window", "Session SQL override window (14 days)", M4_WIN, "srt_distinct"),
    flt("flt_yesterday", "Pipeline A: yesterday (master)", "snapshot_date = DATE '2026-12-06'", "flt_session_window"),
    flt("flt_today", "Pipeline B: today (detail)", "snapshot_date = DATE '2026-12-07'", "flt_session_window"),
    sel("sel_yesterday", "Pipeline A ports: yest_qty", [("sku_key", "sku_key"), ("loc_code", "loc_code"), ("on_hand_qty", "yest_qty")], "flt_yesterday"),
    sel("sel_today", "Pipeline B ports: today_qty", [("sku_key", "sku_key"), ("loc_code", "loc_code"), ("on_hand_qty", "today_qty")], "flt_today"),
    srt("srt_yesterday", "Sorted input master", [("sku_key", "ASC"), ("loc_code", "ASC")], "sel_yesterday"),
    srt("srt_today", "Sorted input detail", [("sku_key", "ASC"), ("loc_code", "ASC")], "sel_today"),
    jn("jnr_today_vs_yesterday", "JNR Sorted Input, Detail Outer (master = yesterday): keeps every master row", "left",
       [("sku_key", "sku_key"), ("loc_code", "loc_code")], "srt_yesterday", "srt_today", right_edits=drop("sku_key", "loc_code")),
    src("src_dim_product", "dim_product", "SRC DIM_PRODUCT (master for the outer join)"),
    jn("jnr_product_master_outer", "JNR Master Outer (master = DIM_PRODUCT): keeps every detail row", "left",
       [("sku_key", "product_key")], "jnr_today_vs_yesterday", "src_dim_product", right_edits=drop("product_key", "category", "brand", "unit_cost", "upc", "status", "last_feed_seq")),
    prep("exp_delta", "EXP_DELTA", [
        ("delta_qty", "COALESCE(today_qty, 0) - yest_qty"),
        ("missing_today_flag", "CASE WHEN today_qty IS NULL THEN 'Y' ELSE 'N' END"),
    ], "jnr_product_master_outer"),
    sel("sel_delta", "TGT INV_DELTA_DAILY", ["sku_key", "loc_code", "product_name", "yest_qty", "today_qty", "delta_qty", "missing_today_flag"], "exp_delta"),
    out("tgt_inv_delta_daily", "INV_DELTA_DAILY", "inv_delta_daily", "sel_delta"),
    srt("srt_history", "Pipeline C: full history sorted for the variable ports", [("sku_key", "ASC"), ("loc_code", "ASC"), ("snapshot_date", "ASC")], "srt_distinct"),
    sql("exp_dos_variables", "EXP_DOS_VARIABLES as window functions (previous snapshot per SKU+location; OOS streak resets when stock > 0)",
        """WITH base AS (
  SELECT sku_key, loc_code, snapshot_date, on_hand_qty,
         LAG(on_hand_qty) OVER (PARTITION BY sku_key, loc_code ORDER BY snapshot_date) AS prev_qty,
         SUM(CASE WHEN on_hand_qty > 0 THEN 1 ELSE 0 END) OVER (PARTITION BY sku_key, loc_code ORDER BY snapshot_date
                                                             ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS grp
  FROM srt_history),
calc AS (
  SELECT *, CASE WHEN prev_qty IS NOT NULL AND prev_qty > on_hand_qty THEN prev_qty - on_hand_qty ELSE 0 END AS consumed_qty,
         ROW_NUMBER() OVER (PARTITION BY sku_key, loc_code, grp ORDER BY snapshot_date) AS rn
  FROM base)
SELECT sku_key, loc_code, snapshot_date, on_hand_qty, consumed_qty,
       CASE WHEN consumed_qty > 0 THEN ROUND(CAST(on_hand_qty AS DECIMAL(18,4)) / consumed_qty, 2) END AS days_of_supply,
       CASE WHEN on_hand_qty <= 0 THEN rn - CASE WHEN grp = 0 THEN 0 ELSE 1 END ELSE 0 END AS oos_streak
FROM calc""", ["srt_history"]),
    sel("sel_dos", "TGT INV_DOS_OOS", ["sku_key", "loc_code", "snapshot_date", "on_hand_qty", "consumed_qty", "days_of_supply", "oos_streak"], "exp_dos_variables"),
    out("tgt_inv_dos_oos", "INV_DOS_OOS", "inv_dos_oos", "sel_dos"),
]
write("m_INV_SNAPSHOT_DELTA_DOS", m4, "## m_INV_SNAPSHOT_DELTA_DOS (s_m_INV_SNAPSHOT_DELTA_DOS, wklt_INV_REPLEN)\nSelf-join today vs yesterday, master outer, variable ports.")

# ============================================================ M5 m_STORE_REPLEN_KPI
m5 = [
    src("src_inv_dos_oos", "inv_dos_oos", "SRC INV_DOS_OOS (from m_INV_SNAPSHOT_DELTA_DOS)"),
    flt("flt_today_scope", "Filter: today's snapshot, $$STORE_SCOPE = 'ALL'", "snapshot_date = DATE '2026-12-07'", "src_inv_dos_oos"),
    srt("srt_loc_sku", "Sorter (location, SKU) for the sorted aggregator and the ranks", [("loc_code", "ASC"), ("sku_key", "ASC")], "flt_today_scope"),
    agg("agg_store_kpi", "AGG_STORE_KPI: conditional aggregates, MEDIAN, PERCENTILE, FIRST/LAST", ["loc_code"], [
        ("sku_key", "COUNT", "n_skus", None),
        ("CASE WHEN on_hand_qty <= 0 THEN 1 ELSE 0 END", "SUM", "oos_skus", None),
        ("CASE WHEN oos_streak > 2 THEN sku_key END", "COUNT", "oos_skus_gt2", None),
        ("days_of_supply", "MEDIAN", "median_dos", None),
        ("days_of_supply", "PERCENTILE", "p90_dos", 0.9),
        ("sku_key", "FIRST", "first_sku", None),
        ("sku_key", "LAST", "last_sku", None),
        ("oos_streak", "MAX", "max_oos_streak", None),
    ], "srt_loc_sku"),
    prep("exp_kpi_round", "ROUND of MEDIAN/PERCENTILE through DECIMAL(38,9)", [
        ("median_dos", "ROUND(CAST(median_dos AS DECIMAL(38,9)), 2)"),
        ("p90_dos", "ROUND(CAST(p90_dos AS DECIMAL(38,9)), 2)"),
    ], "agg_store_kpi"),
    sel("sel_kpi", "TGT STORE_REPLEN_KPI", [("loc_code", "loc_code"), "n_skus", "oos_skus", ("oos_skus_gt2", "oos_skus_gt2"), "median_dos", "p90_dos",
                                          "first_sku", "last_sku", "max_oos_streak"], "exp_kpi_round"),
    out("tgt_store_replen_kpi", "STORE_REPLEN_KPI", "store_replen_kpi", "sel_kpi"),
    sql("rnk_top_oos_streak", "RNK Top 3 by OOS streak per location (headless: RANK index, ROW_NUMBER <= 3 cutoff)",
        """SELECT loc_code, 'TOP_OOS_STREAK' AS rank_kind, rk AS rank_index, sku_key, oos_streak, days_of_supply
FROM (SELECT loc_code, sku_key, oos_streak, days_of_supply,
             RANK() OVER (PARTITION BY loc_code ORDER BY oos_streak DESC) AS rk
      FROM srt_loc_sku WHERE oos_streak > 0)
WHERE rk <= 3""", ["srt_loc_sku"]),
    sql("rnk_bottom_dos", "RNK Bottom 2 by days of supply per location (non-null only)",
        """SELECT loc_code, 'BOTTOM_DOS' AS rank_kind, rk AS rank_index, sku_key, oos_streak, days_of_supply
FROM (SELECT loc_code, sku_key, oos_streak, days_of_supply,
             RANK() OVER (PARTITION BY loc_code ORDER BY days_of_supply ASC) AS rk
      FROM srt_loc_sku WHERE days_of_supply IS NOT NULL)
WHERE rk <= 2""", ["srt_loc_sku"]),
    cmb("unn_ranks", "UNN_RANKS (Union)", ["rnk_top_oos_streak", "rnk_bottom_dos"]),
    out("tgt_store_sku_rank", "STORE_SKU_RANK", "store_sku_rank", "unn_ranks"),
]
write("m_STORE_REPLEN_KPI", m5, "## m_STORE_REPLEN_KPI (s_m_STORE_REPLEN_KPI, wklt_KPI_RANK)\nAggregator, ranks, union.")

# ============================================================ M6 m_REORDER_POINT_SP
m6 = [
    src("src_inv_dos_oos_rop", "inv_dos_oos", "SRC INV_DOS_OOS (today)"),
    flt("flt_today_rop", "Filter today's snapshot", "snapshot_date = DATE '2026-12-07'", "src_inv_dos_oos_rop"),
    src("src_lead_time", "lead_time_master", "LEAD_TIME_MASTER (connected lookup)"),
    jn("lkp_lead_time", "LKP_LEAD_TIME: connected lookup on SKU", "left", [("sku_key", "sku_key")], "flt_today_rop", "src_lead_time", right_edits=drop("sku_key")),
    sql("sp_calc_reorder_point", "Stored Procedure SP_CALC_REORDER_POINT -> SQL function (CEIL(daily * (lead + safety)))",
        f"SELECT *, {T('fn_reorder_point')}(consumed_qty, lead_days, safety_days) AS reorder_point FROM lkp_lead_time", ["lkp_lead_time"]),
    prep("exp_reorder", "TRUNC on numbers and dates, ADD_TO_DATE 'MM'", [
        ("dos_1dp", "SIGN(days_of_supply) * FLOOR(ABS(days_of_supply) * 10) / 10"),
        ("month_start", "TRUNC(snapshot_date, 'MM')"),
        ("next_review_dt", "ADD_MONTHS(snapshot_date, 1)"),
        ("daily_demand", "consumed_qty"),
    ], "sp_calc_reorder_point"),
    flt("upd_reorder", "Update Strategy DD_REJECT when no lead time (excluded = rejected rows)", "lead_days IS NOT NULL", "exp_reorder"),
    sel("sel_rop", "TGT REORDER_POINT", ["sku_key", "loc_code", "snapshot_date", "daily_demand", "lead_days", "safety_days", "reorder_point",
                                       "dos_1dp", "month_start", "next_review_dt"], "upd_reorder"),
    out("tgt_reorder_point", "REORDER_POINT", "reorder_point", "sel_rop"),
    sel("sel_rop_reject", "TGT REORDER_POINT_REJECT", ["sku_key", "loc_code", "snapshot_date", "reject_reason"], ex("upd_reorder")),
    out("tgt_reorder_point_reject", "REORDER_POINT_REJECT", "reorder_point_reject", "sel_rop_reject"),
]
# the reject reason column is not produced by upd_reorder: add it to exp_reorder
for n in m6:
    if n["id"] == "exp_reorder":
        n["config"]["actions"].append({"type": "formula", "id": "a_exp_reorder_reason", "enabled": True, "target": "reject_reason",
                                       "expression": "CASE WHEN lead_days IS NULL THEN 'NO_LEAD_TIME' END"})
write("m_REORDER_POINT_SP", m6, "## m_REORDER_POINT_SP (s_m_REORDER_POINT_SP, reusable, wklt_REPLEN_CALC)\nReorder point via stored-procedure replacement; reject rows without lead time.")

# ============================================================ timer (Designer-free: plain python notebook is used in the job)
print("built", OUTD)
