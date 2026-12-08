#!/usr/bin/env python3
"""v2 conversion of wf_RETAIL_EDW_NIGHTLY with the updated operator set (Prepare 3, Filter 3 included/excluded,
Join 4 with match_case + column edits, Unique with order-by, Aggregate 2 with expression arguments, Combine 2 by name,
Select 3, Output 4 merge, inline custom operator) and the three semantic fixes found by the baseline run
(Informatica INITCAP, MEDIAN double rounding, decimal division order)."""
import json, os, sys
H = os.path.dirname(os.path.abspath(__file__))
GEN = sys.argv[1] if len(sys.argv) > 1 else os.path.abspath(os.path.join(H, "..", "..", ".."))
OUTD = os.path.join(H, "..", "designer"); os.makedirs(OUTD, exist_ok=True)
CAT, SCH = "daphnedemos_catalog", "migration_skill_x"


def src(i, t, d): return {"id": i, "template": "source", "desc": d, "config": {"table_source": {"tableName": f"{CAT}.{SCH}.{t}"}}}
def prep(i, d, actions, inp):
    return {"id": i, "template": "prepare", "desc": d, "inputs": [inp],
            "config": {"actions": [{"type": "formula", "id": f"a_{i}_{k}", "enabled": True, "target": t, "expression": e} for k, (t, e) in enumerate(actions)]}}
def flt(i, d, cond, inp):
    return {"id": i, "template": "filter", "desc": d, "inputs": [inp],
            "config": {"condition": cond, "condition_model": {"operator": "AND", "groups": [{"operator": "OR", "conditions": [{"type": "expression", "expression": cond}]}]}}}
def sel(i, d, cols, inp):
    return {"id": i, "template": "transform", "desc": d, "inputs": [inp],
            "config": {"mode": "select", "edits": [{"column": c} if isinstance(c, str) else {"column": c[0], "alias": c[1]} for c in cols]}}
def jn(i, d, jt, keys, l, r, cond="", right_edits=(), left_edits=()):
    return {"id": i, "template": "join", "desc": d, "inputs": [l, r],
            "config": {"join_type": jt, "match_case": True, "multi_table": False,
                       "conditions": [{"left_input": 0, "right_input": 1, "join_keys": [{"left": a, "right": b} for a, b in keys], "join_conditions": cond}],
                       "columns": [{"edits": list(left_edits), "ordered": []}, {"edits": list(right_edits), "ordered": []}]}}
def drop(*cols): return [{"column": c, "checked": False} for c in cols]
def alias(c, a): return {"column": c, "alias": a}
def cross(i, d, l, r):
    return {"id": i, "template": "join", "desc": d, "inputs": [l, r], "config": {"join_type": "inner", "cross_join": True, "match_case": True, "multi_table": False,
                                                                                 "conditions": [], "columns": [{"edits": [], "ordered": []}, {"edits": [], "ordered": []}]}}
def agg(i, d, groups, aggs, inp):
    return {"id": i, "template": "aggregate", "desc": d, "inputs": [inp],
            "config": {"group_bys": [{"expr": g, "type": "expr"} for g in groups],
                       "aggregations": [{"columnExpr": {"expr": e, "type": "expr"}, "fn": fn, "alias": a} for e, fn, a in aggs]}}
def cmb(i, d, inps): return {"id": i, "template": "combine", "desc": d, "inputs": inps, "config": {"operator": "UNION", "quantifier": "ALL", "union_by_name": True, "allow_missing_columns": False}}
def uq(i, d, keys, sort, inp):
    return {"id": i, "template": "unique", "desc": d, "inputs": [inp],
            "config": {"unique_by_all_columns": False, "columns": keys, "sort_expressions": [{"columnExpr": {"expr": e, "type": "expr"}, "sortBy": s} for e, s in sort]}}
def sql(i, d, q, inps): return {"id": i, "template": "sql", "desc": d, "config": {"query": q}, "inputs": inps}
def out(i, d, t, inp, mode="overwrite", keys=None):
    c = {"output_type": "table", "catalog": CAT, "schema": SCH, "table_name": t, "write_mode": mode}
    if keys: c["merge_keys"] = keys
    return {"id": i, "template": "output", "desc": d, "config": c, "inputs": [inp]}
def env():
    return {"id": "env_config", "template": "python", "desc": "Parameter file wf_RETAIL_EDW_NIGHTLY.par: $$LOAD_DATE, $$HIGH_VALUE_EUR (job parameters in production)",
            "config": {"code": 'result = spark.createDataFrame([("2025-12-31", 150)], "load_date string, high_value_eur int")'}, "inputs": []}


# ======================================================================================= m_STG_SALES
ORD = ["CHANNEL", "ORDER_NO", "CUSTOMER_ID", "ORDER_TS", "CURRENCY", "PROMO", "STORE_ID"]
m1 = [env(),
      src("sq_orders_web", "src_orders_web", "SQ_ORDERS_WEB"),
      flt("sq_orders_web_filter", "Source Filter: ORDER_STATUS <> 'CANCELLED'", "order_status <> 'CANCELLED'", "sq_orders_web"),
      prep("exp_web", "EXP_WEB: IS_DATE/TO_DATE in two formats, REG_MATCH/REG_EXTRACT promo", [
          ("CHANNEL", "'WEB'"), ("ORDER_NO", "web_order_id"), ("CUSTOMER_ID", "customer_no"),
          ("ORDER_TS", "CAST(COALESCE(TRY_TO_TIMESTAMP(order_ts_txt, 'yyyy-MM-dd HH:mm:ss'), TRY_TO_TIMESTAMP(order_ts_txt, 'dd/MM/yyyy HH:mm')) AS TIMESTAMP_NTZ)"),
          ("CURRENCY", "UPPER(TRIM(currency))"),
          ("PROMO", "CASE WHEN promo_code RLIKE '(?i)^promo-.*' THEN UPPER(REGEXP_EXTRACT(promo_code, '(?i)^promo-([a-z0-9]+).*', 1)) END"),
          ("STORE_ID", "CAST(NULL AS DECIMAL(10,0))")], "sq_orders_web_filter"),
      sel("exp_web_ports", "EXP_WEB output ports", ORD, "exp_web"),
      src("sq_orders_store", "src_orders_store", "SQ_ORDERS_STORE"),
      flt("sq_orders_store_filter", "Source Filter: RECEIPT_STATUS = 'POSTED'", "receipt_status = 'POSTED'", "sq_orders_store"),
      prep("exp_store", "EXP_STORE", [("CHANNEL", "'STORE'"), ("ORDER_NO", "receipt_no"), ("CUSTOMER_ID", "CAST(CAST(TRIM(customer_ref) AS INT) AS DECIMAL(10,0))"),
                                      ("ORDER_TS", "CAST(sale_date AS TIMESTAMP_NTZ)"), ("CURRENCY", "currency"), ("PROMO", "CAST(NULL AS STRING)"), ("STORE_ID", "store_id")], "sq_orders_store_filter"),
      sel("exp_store_ports", "EXP_STORE output ports", ORD, "exp_store"),
      src("sq_orders_app", "src_orders_app", "SQ_ORDERS_APP"),
      flt("sq_orders_app_filter", "Source Filter: IS_TEST = 'N'", "is_test = 'N'", "sq_orders_app"),
      prep("exp_app", "EXP_APP: ADD_TO_DATE(1970-01-01, 'SS', EPOCH_S) on TIMESTAMP_NTZ (no session time zone)", [
          ("CHANNEL", "'APP'"), ("ORDER_NO", "app_order_id"), ("CUSTOMER_ID", "cust"),
          ("ORDER_TS", "TIMESTAMP_NTZ'1970-01-01 00:00:00' + make_dt_interval(0, 0, 0, CAST(epoch_s AS INT))"),
          ("CURRENCY", "ccy"), ("PROMO", "CAST(NULL AS STRING)"), ("STORE_ID", "CAST(NULL AS DECIMAL(10,0))")], "sq_orders_app_filter"),
      sel("exp_app_ports", "EXP_APP output ports", ORD, "exp_app"),
      cmb("un_orders", "UN_ORDERS: Union transformation, 3 input groups", ["exp_web_ports", "exp_store_ports", "exp_app_ports"]),
      src("sq_order_lines", "src_order_lines", "SQ_ORDER_LINES"),
      flt("sq_order_lines_override", "SQL override from the SESSION (wins over the mapping): QTY > 0", "qty > 0", "sq_order_lines"),
      jn("jnr_order_lines", "JNR_ORDER_LINES Master Outer: master = orders, all detail lines kept", "left", [("channel_cd", "CHANNEL"), ("order_no", "ORDER_NO")],
         "sq_order_lines_override", "un_orders", right_edits=drop("CHANNEL") + [alias("ORDER_NO", "HDR_ORDER_NO")]),
      prep("exp_line_calc", "MPLT_STD_CODE (currency, default EUR) + EXP_LINE_CALC; actions run in order", [
          ("o_CURRENCY", "CASE WHEN CURRENCY IS NULL OR TRIM(CURRENCY) = '' THEN 'EUR' ELSE UPPER(TRIM(CURRENCY)) END"),
          ("o_ORDER_DATE", "CAST(ORDER_TS AS DATE)"), ("o_ORDER_KEY", "channel_cd || '-' || LPAD(CAST(order_no AS STRING), 8, '0')"),
          ("o_NET_AMOUNT", "ROUND(qty * unit_price * (1 - disc_pct), 2)"), ("o_HDR_MISSING", "CASE WHEN HDR_ORDER_NO IS NULL THEN 1 ELSE 0 END")], "jnr_order_lines"),
      src("lkp_product_src", "src_product_versions", "LKP_PRODUCT_VERSION lookup source"),
      sel("lkp_product_ports", "LKP_PRODUCT_VERSION lookup/return ports", [("product_id", "LKP_PRODUCT_ID"), ("version_no", "VERSION_NO"), ("product_name", "PRODUCT_NAME"),
                                                                          ("category", "CATEGORY"), ("std_cost", "STD_COST"), ("valid_from", "LKP_VALID_FROM"), ("valid_to", "LKP_VALID_TO")], "lkp_product_src"),
      jn("lkp_product_version", "LKP_PRODUCT_VERSION: PRODUCT_ID = IN_PRODUCT_ID AND VALID_FROM <= date AND VALID_TO >= date", "left", [("product_id", "LKP_PRODUCT_ID")],
         "exp_line_calc", "lkp_product_ports", cond="t1.LKP_VALID_FROM <= t0.o_ORDER_DATE AND t1.LKP_VALID_TO >= t0.o_ORDER_DATE", right_edits=drop("LKP_PRODUCT_ID")),
      uq("lkp_product_last_value", "Use Last Value: last row in the override's ORDER BY PRODUCT_ID, VALID_FROM, VERSION_NO", ["channel_cd", "order_no", "line_no"],
         [("LKP_VALID_FROM", "DESC"), ("VERSION_NO", "DESC")], "lkp_product_version"),
      prep("exp_fx_keys", "argument dates of the 4 :LKP.LKP_FX calls", [("fx_d0", "o_ORDER_DATE"), ("fx_d1", "DATE_ADD(o_ORDER_DATE, -1)"), ("fx_d2", "DATE_ADD(o_ORDER_DATE, -2)"),
                                                                        ("fx_d3", "DATE_ADD(o_ORDER_DATE, -3)")], "lkp_product_last_value"),
      src("lkp_fx_src", "src_fx_rates", "LKP_FX lookup source"),
      ]
prev = "exp_fx_keys"
for k in range(4):
    m1.append(jn(f"lkp_fx_d{k}", f":LKP.LKP_FX(o_CURRENCY, date - {k} days), unconnected lookup call {k + 1}", "left", [("o_CURRENCY", "from_ccy"), (f"fx_d{k}", "rate_date")],
                 prev, "lkp_fx_src", right_edits=drop("from_ccy", "rate_date") + [alias("rate_to_eur", f"fx_rate_d{k}")]))
    prev = f"lkp_fx_d{k}"
ERRS = [("NO_HEADER", "o_HDR_MISSING = 1"), ("NO_PRODUCT", "VERSION_NO IS NULL"), ("BAD_PRICE", "unit_price IS NULL"),
        ("DATE_FX", "o_HDR_MISSING = 0 AND (o_ORDER_DATE IS NULL OR o_FX_RATE IS NULL)")]
m1 += [cross("jn_env", "parameters", prev, "env_config"),
       prep("exp_fx", "EXP_FX (variable ports v_FX0..v_FX3 folded into one COALESCE)", [
           ("o_FX_RATE", "CASE WHEN o_CURRENCY = 'EUR' THEN 1 ELSE COALESCE(fx_rate_d0, fx_rate_d1, fx_rate_d2, fx_rate_d3) END"),
           ("o_LOAD_DATE", "CAST(load_date AS DATE)"), ("o_AMOUNT_EUR", "ROUND(o_NET_AMOUNT * o_FX_RATE, 2)"),
           ("o_MARGIN_EUR", "ROUND(o_AMOUNT_EUR - qty * STD_COST, 2)"), ("o_HIGH_VALUE", "CASE WHEN o_AMOUNT_EUR >= high_value_eur THEN 'Y' ELSE 'N' END")], "jn_env")]
for k, c in ERRS:
    m1 += [flt(f"rtr_dq_{k.lower()}", f"RTR_DQ group ERR_{k}", c, "exp_fx"),
           prep(f"exp_err_{k.lower()}", f"EXP_ERR_{k}", [("ERROR_CODE", f"'{k}'")], f"rtr_dq_{k.lower()}"),
           sel(f"err_ports_{k.lower()}", f"ERR_SALES_LINE{ERRS.index((k, c)) + 1} target ports", ["ERROR_CODE", ("channel_cd", "CHANNEL"), ("order_no", "ORDER_NO"), ("line_no", "LINE_NO"),
                                                                                                  ("product_id", "PRODUCT_ID"), ("o_LOAD_DATE", "LOAD_DATE")], f"exp_err_{k.lower()}")]
m1 += [cmb("err_union", "4 instances of ERR_SALES_LINE", [f"err_ports_{k.lower()}" for k, _ in ERRS]),
       out("out_err_sales_line", "ERR_SALES_LINE (Pre SQL TRUNCATE = overwrite)", "err_sales_line", "err_union"),
       flt("rtr_dq_any", "RTR_DQ: rows matching NO group -> Excluded = DEFAULT group (NULL conditions count as not matching)", " OR ".join(f"({c})" for _, c in ERRS), "exp_fx"),
       sel("tgt_map_stg", "STG_SALES_LINE target ports", [("o_ORDER_KEY", "ORDER_KEY"), ("channel_cd", "CHANNEL"), ("order_no", "ORDER_NO"), ("line_no", "LINE_NO"), "CUSTOMER_ID", "STORE_ID",
                                                          ("o_ORDER_DATE", "ORDER_DATE"), ("product_id", "PRODUCT_ID"), ("VERSION_NO", "PRODUCT_VERSION"), "PRODUCT_NAME", "CATEGORY", ("qty", "QTY"),
                                                          ("o_NET_AMOUNT", "NET_AMOUNT"), ("o_CURRENCY", "CURRENCY"), ("o_FX_RATE", "FX_RATE"), ("o_AMOUNT_EUR", "AMOUNT_EUR"),
                                                          ("o_MARGIN_EUR", "MARGIN_EUR"), ("o_HIGH_VALUE", "HIGH_VALUE_FLAG"), "PROMO", ("o_LOAD_DATE", "LOAD_DATE")],
           {"node": "rtr_dq_any", "output_port": "excluded_data"}),
       out("out_stg_sales_line", "STG_SALES_LINE", "stg_sales_line", "tgt_map_stg")]

# ======================================================================================= m_DIM_CUSTOMER_SCD1
INITCAP_CODE = '''def run(config, inputs, spark):
    """Informatica INITCAP: upper-case the first letter of every word; words are delimited by white space
    AND by any non-alphanumeric character (O'NEIL -> O'Neil, van-der berg -> Van-Der Berg). Spark initcap only
    splits on white space."""
    from pyspark.sql import functions as F
    df = inputs["data"]
    for c in [x.strip() for x in config["columns"].split(",") if x.strip()]:
        s = F.col(c)
        df = df.withColumn(c, F.expr(
            f"CASE WHEN `{c}` IS NULL THEN NULL ELSE concat_ws('', transform(sequence(1, length(`{c}`)), i -> "
            f"CASE WHEN i = 1 OR NOT substr(`{c}`, i - 1, 1) RLIKE '[\\\\\\\\p{{L}}\\\\\\\\p{{N}}]' THEN upper(substr(`{c}`, i, 1)) "
            f"ELSE lower(substr(`{c}`, i, 1)) END)) END"))
    return {"data": df}
'''
DIMC = ["customer_sk", "customer_id", "email", "segment", "country", "last_update_dt", "etl_batch_id"]
m2 = [env(),
      src("sq_customers", "src_customers", "SQ_CUSTOMERS (Number Of Sorted Ports = 1 -> arrival order CUST_ID)"),
      prep("mplt_std_customer_trim", "MPLT_STD_CUSTOMER: trim names before INITCAP", [("first_nm_t", "TRIM(first_nm)"), ("last_nm_t", "TRIM(last_nm)")], "sq_customers"),
      {"id": "mplt_initcap", "template": "inline_udo", "udo": "infa_initcap", "desc": "Informatica INITCAP semantics (inline custom operator, reusable)",
       "config": {"columns": "first_nm_t, last_nm_t"}, "inputs": ["mplt_std_customer_trim"]},
      prep("mplt_std_customer", "MPLT_STD_CUSTOMER (+ nested MPLT_STD_CODE for the segment)", [
          ("o_CUSTOMER_ID", "cust_id"), ("o_FULL_NAME", "COALESCE(first_nm_t, '') || ' ' || COALESCE(last_nm_t, '')"), ("o_EMAIL", "LOWER(TRIM(email_addr))"),
          ("o_COUNTRY", "CASE UPPER(TRIM(country_txt)) WHEN 'DE' THEN 'DE' WHEN 'GERMANY' THEN 'DE' WHEN 'AT' THEN 'AT' WHEN 'AUSTRIA' THEN 'AT' WHEN 'CH' THEN 'CH' "
                        "WHEN 'SCHWEIZ' THEN 'CH' WHEN 'NL' THEN 'NL' ELSE 'XX' END"),
          ("o_SEGMENT", "CASE WHEN segment_cd IS NULL OR TRIM(segment_cd) = '' THEN 'UNKNOWN' ELSE UPPER(TRIM(segment_cd)) END"),
          ("o_PHONE", "CASE WHEN phone IS NULL THEN NULL ELSE '+49 ' || REGEXP_REPLACE(REPLACE(REPLACE(phone, '+49', ''), '0049-', ''), '[^0-9]', '') END"),
          ("o_CREATED_DT", "TRY_TO_DATE(created_yyyymmdd, 'yyyyMMdd')")], {"node": "mplt_initcap", "output_port": "data"}),
      sel("tgt_map_profile", "CUSTOMER_PROFILE ports", [("o_CUSTOMER_ID", "CUSTOMER_ID"), ("o_FULL_NAME", "FULL_NAME"), ("o_PHONE", "PHONE"), ("o_CREATED_DT", "CREATED_DT")], "mplt_std_customer"),
      out("out_customer_profile", "CUSTOMER_PROFILE (truncate + insert)", "customer_profile", "tgt_map_profile"),
      src("lkp_dim_customer_src", "dim_customer", "LKP_DIM_CUSTOMER: lookup on the target table"),
      jn("lkp_dim_customer", "LKP_DIM_CUSTOMER", "left", [("o_CUSTOMER_ID", "customer_id")], "mplt_std_customer", "lkp_dim_customer_src",
         right_edits=drop("customer_id", "last_update_dt", "etl_batch_id") + [alias("customer_sk", "LKP_CUSTOMER_SK"), alias("email", "LKP_EMAIL"), alias("segment", "LKP_SEGMENT"), alias("country", "LKP_COUNTRY")]),
      prep("exp_hash", "EXP_HASH: MD5 change detection, NULL-as-empty concatenation", [
          ("v_NEW_HASH", "MD5(COALESCE(o_EMAIL, '') || '|' || COALESCE(o_SEGMENT, '') || '|' || COALESCE(o_COUNTRY, ''))"),
          ("v_OLD_HASH", "MD5(COALESCE(LKP_EMAIL, '') || '|' || COALESCE(LKP_SEGMENT, '') || '|' || COALESCE(LKP_COUNTRY, ''))"),
          ("o_ACTION", "CASE WHEN LKP_CUSTOMER_SK IS NULL THEN 'I' WHEN v_NEW_HASH <> v_OLD_HASH THEN 'U' ELSE 'N' END")], "lkp_dim_customer"),
      cross("jn_env", "parameters", "exp_hash", "env_config"),
      flt("rtr_action_insert", "RTR_ACTION group INSERT", "o_ACTION = 'I'", "jn_env"),
      sql("seq_customer_sk", "SEQ_CUSTOMER_SK (insert path only, persisted Current Value 1421, arrival order CUST_ID)",
          "SELECT *, CAST(1421 - 1 + ROW_NUMBER() OVER (ORDER BY o_CUSTOMER_ID) AS DECIMAL(10,0)) AS NEXTVAL FROM rtr_action_insert", ["rtr_action_insert"]),
      prep("exp_ins", "EXP_INS -> UPD_INSERT (DD_INSERT)", [("customer_sk", "NEXTVAL"), ("last_update_dt", "CAST(load_date AS DATE)"),
                                                           ("etl_batch_id", "'NIGHTLY_' || DATE_FORMAT(CAST(load_date AS DATE), 'yyyyMMdd')")], "seq_customer_sk"),
      flt("rtr_action_update", "RTR_ACTION group UPDATE", "o_ACTION = 'U'", "jn_env"),
      prep("exp_upd", "EXP_UPD -> UPD_UPDATE (DD_UPDATE)", [("customer_sk", "LKP_CUSTOMER_SK"), ("last_update_dt", "CAST(load_date AS DATE)"),
                                                           ("etl_batch_id", "'NIGHTLY_' || DATE_FORMAT(CAST(load_date AS DATE), 'yyyyMMdd')")], "rtr_action_update"),
      sel("ins_ports", "DIM_CUSTOMER_INS ports", ["customer_sk", ("o_CUSTOMER_ID", "customer_id"), ("o_EMAIL", "email"), ("o_SEGMENT", "segment"), ("o_COUNTRY", "country"), "last_update_dt", "etl_batch_id"], "exp_ins"),
      sel("upd_ports", "DIM_CUSTOMER_UPD ports", ["customer_sk", ("o_CUSTOMER_ID", "customer_id"), ("o_EMAIL", "email"), ("o_SEGMENT", "segment"), ("o_COUNTRY", "country"), "last_update_dt", "etl_batch_id"], "exp_upd"),
      cmb("dim_changes", "inserts + updates", ["ins_ports", "upd_ports"]),
      out("out_dim_customer", "DIM_CUSTOMER: Update else Insert -> Output MERGE on the primary key CUSTOMER_SK", "dim_customer", "dim_changes", "merge", ["customer_sk"])]

# ======================================================================================= m_FACT_SALES
m3 = [src("sq_stg_sales_line", "stg_sales_line", "SQ_STG_SALES_LINE (written by m_STG_SALES)"),
      src("lkp_dim_customer_src", "dim_customer", "LKP_DIM_CUSTOMER (written by m_DIM_CUSTOMER_SCD1)"),
      jn("lkp_dim_customer", "LKP_DIM_CUSTOMER", "left", [("CUSTOMER_ID", "customer_id")], "sq_stg_sales_line", "lkp_dim_customer_src",
         right_edits=drop("customer_id", "email", "country", "last_update_dt", "etl_batch_id") + [alias("customer_sk", "LKP_CUSTOMER_SK"), alias("segment", "LKP_SEGMENT")]),
      sql("exp_running", "SRT_CUST_DATE + EXP_RUNNING variable ports + SEQ_FACT_SK (Multi-Row Formula in the UI: running SUM, dense rank, row number)",
          "SELECT *, SUM(AMOUNT_EUR) OVER (PARTITION BY CUSTOMER_ID ORDER BY ORDER_DATE, ORDER_KEY, LINE_NO ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS o_CUM_SPEND_EUR, "
          "DENSE_RANK() OVER (PARTITION BY CUSTOMER_ID ORDER BY ORDER_DATE, ORDER_KEY) AS o_CUST_ORDER_SEQ, "
          "5000001 - 1 + ROW_NUMBER() OVER (ORDER BY CUSTOMER_ID, ORDER_DATE, ORDER_KEY, LINE_NO) AS o_FACT_SK FROM lkp_dim_customer", ["lkp_dim_customer"]),
      prep("exp_running_out", "EXP_RUNNING output ports", [("o_CUSTOMER_SK", "COALESCE(LKP_CUSTOMER_SK, -1)"), ("o_SEGMENT", "COALESCE(LKP_SEGMENT, 'UNKNOWN')"),
                                                           ("o_LOYALTY_TIER", "CASE WHEN o_CUM_SPEND_EUR >= 1500 THEN 'GOLD' WHEN o_CUM_SPEND_EUR >= 500 THEN 'SILVER' ELSE 'BRONZE' END"),
                                                           ("o_MONTH_KEY", "DATE_FORMAT(ORDER_DATE, 'yyyy-MM')"), ("ETL_BATCH_ID", "'NIGHTLY_20251231'")], "exp_running"),
      sel("tgt_map_fact", "FACT_SALES ports", [("o_FACT_SK", "FACT_SK"), "ORDER_KEY", "LINE_NO", ("o_CUSTOMER_SK", "CUSTOMER_SK"), "CUSTOMER_ID", "ORDER_DATE", "CHANNEL", "STORE_ID", "PRODUCT_ID",
                                               "CATEGORY", "QTY", "AMOUNT_EUR", "MARGIN_EUR", ("o_CUM_SPEND_EUR", "CUM_SPEND_EUR"), ("o_CUST_ORDER_SEQ", "CUST_ORDER_SEQ"),
                                               ("o_LOYALTY_TIER", "LOYALTY_TIER"), "ETL_BATCH_ID"], "exp_running_out"),
      out("out_fact_sales", "FACT_SALES", "fact_sales", "tgt_map_fact"),
      agg("agg_cust_month", "AGG_CUST_MONTH (sorted input): conditional aggregates as expression arguments, last-row pass-through via MAX(named_struct(order, value))",
          ["o_CUSTOMER_SK", "CUSTOMER_ID", "o_MONTH_KEY"],
          [("AMOUNT_EUR", "SUM", "REVENUE_EUR"), ("o_CUST_ORDER_SEQ", "MAX", "seq_max"), ("o_CUST_ORDER_SEQ", "MIN", "seq_min"),
           ("CASE WHEN CHANNEL = 'WEB' AND LINE_NO IS NOT NULL THEN 1 ELSE 0 END", "SUM", "LINES_WEB"), ("CASE WHEN HIGH_VALUE_FLAG = 'Y' THEN 1 ELSE 0 END", "SUM", "HIGH_VALUE_LINES"),
           ("AMOUNT_EUR", "MEDIAN", "median_dbl"), ("named_struct('k', o_FACT_SK, 'v', o_LOYALTY_TIER)", "MAX", "last_tier"), ("named_struct('k', o_FACT_SK, 'v', o_SEGMENT)", "MAX", "last_segment")],
          "exp_running_out"),
      prep("agg_cust_month_out", "AGG_CUST_MONTH output ports; MEDIAN returns DOUBLE: cast to DECIMAL before ROUND", [
          ("ORDERS", "seq_max - seq_min + 1"), ("MEDIAN_LINE_EUR", "ROUND(CAST(median_dbl AS DECIMAL(38,9)), 2)"), ("TIER_AT_MONTH_END", "last_tier.v"), ("SEGMENT", "last_segment.v")], "agg_cust_month"),
      sel("tgt_map_acm", "AGG_CUSTOMER_MONTH ports", [("o_CUSTOMER_SK", "CUSTOMER_SK"), "CUSTOMER_ID", ("o_MONTH_KEY", "MONTH_KEY"), "REVENUE_EUR", "ORDERS", "LINES_WEB", "HIGH_VALUE_LINES",
                                                      "MEDIAN_LINE_EUR", "TIER_AT_MONTH_END", "SEGMENT"], "agg_cust_month_out"),
      out("out_agg_customer_month", "AGG_CUSTOMER_MONTH", "agg_customer_month", "tgt_map_acm"),
      agg("agg_prod_month", "AGG_PROD_MONTH", ["CATEGORY", "PRODUCT_ID", "o_MONTH_KEY"], [("AMOUNT_EUR", "SUM", "REVENUE_EUR"), ("QTY", "SUM", "QTY_SUM")], "exp_running_out"),
      sql("rnk_top3", "RNK_TOP3: Rank top 3 (RANKINDEX = RANK; Multi-Row Formula 'Rank' + Filter in the UI)",
          "SELECT CATEGORY, o_MONTH_KEY AS MONTH_KEY, PRODUCT_ID, REVENUE_EUR, QTY_SUM AS QTY, RANK_NO FROM (SELECT *, RANK() OVER (PARTITION BY CATEGORY, o_MONTH_KEY ORDER BY REVENUE_EUR DESC) AS RANK_NO, "
          "ROW_NUMBER() OVER (PARTITION BY CATEGORY, o_MONTH_KEY ORDER BY REVENUE_EUR DESC, PRODUCT_ID) AS rn FROM agg_prod_month) WHERE rn <= 3", ["agg_prod_month"]),
      out("out_top_products_month", "TOP_PRODUCTS_MONTH", "top_products_month", "rnk_top3")]

# ======================================================================================= m_AGG_STORE_KPI
m4 = [src("sq_fact_sales", "fact_sales", "SQ_FACT_SALES (written by m_FACT_SALES)"),
      flt("sq_fact_sales_filter", "Source Filter CHANNEL = 'STORE'", "CHANNEL = 'STORE'", "sq_fact_sales"),
      prep("exp_qtr", "EXP_QTR: GET_DATE_PART(..,'YYYY'), TO_CHAR(..,'Q')", [("o_YEAR", "YEAR(ORDER_DATE)"), ("o_QUARTER", "QUARTER(ORDER_DATE)")], "sq_fact_sales_filter"),
      agg("agg_store_q", "AGG_STORE_Q", ["STORE_ID", "o_YEAR", "o_QUARTER"], [("AMOUNT_EUR", "SUM", "ACTUAL"), ("MARGIN_EUR", "SUM", "MARGIN"), ("1", "COUNT", "LINES")], "exp_qtr"),
      src("sq_store_targets", "src_store_targets", "SQ_STORE_TARGETS"),
      sql("nrm_targets", "NRM_TARGETS: Normalizer OCCURS 4 (keeps NULL occurrences), GCID = occurrence number",
          "SELECT store_id AS STORE_ID1, fiscal_year AS FISCAL_YEAR, GCID_TGT_Q, TGT_Q FROM sq_store_targets LATERAL VIEW STACK(4, 1, tgt_q1, 2, tgt_q2, 3, tgt_q3, 4, tgt_q4) s AS GCID_TGT_Q, TGT_Q",
          ["sq_store_targets"]),
      jn("jnr_tgt_act", "JNR_TGT_ACT Full Outer", "full", [("STORE_ID", "STORE_ID1"), ("o_YEAR", "FISCAL_YEAR"), ("o_QUARTER", "GCID_TGT_Q")], "agg_store_q", "nrm_targets"),
      prep("exp_kpi", "EXP_KPI: multiply before dividing (decimal division rounds its intermediate result)", [
          ("o_STORE_ID", "COALESCE(STORE_ID, STORE_ID1)"), ("o_YEAR_OUT", "COALESCE(o_YEAR, FISCAL_YEAR)"), ("o_QUARTER_OUT", "COALESCE(o_QUARTER, GCID_TGT_Q)"),
          ("o_ACTUAL", "COALESCE(ACTUAL, 0)"), ("o_LINES", "COALESCE(LINES, 0)"), ("o_TARGET", "TGT_Q"),
          ("o_ATTAIN_RAW", "CASE WHEN TGT_Q IS NULL OR TGT_Q = 0 THEN NULL ELSE o_ACTUAL * 100 / TGT_Q END"),
          ("o_ATTAIN_PCT", "ROUND(o_ATTAIN_RAW, 1)"), ("o_MARGIN_PCT", "CASE WHEN o_ACTUAL = 0 THEN 0 ELSE ROUND(MARGIN * 100 / o_ACTUAL, 2) END"),
          ("o_KPI_STATUS", "CASE WHEN o_ATTAIN_RAW IS NULL THEN 'NO TARGET' WHEN o_ATTAIN_RAW >= 100 THEN 'ON TRACK' WHEN o_ATTAIN_RAW >= 80 THEN 'AT RISK' ELSE 'OFF TRACK' END"),
          ("ETL_BATCH_ID", "'NIGHTLY_20251231'")], "jnr_tgt_act"),
      src("lkp_stores_src", "src_stores", "LKP_STORES"),
      jn("lkp_stores", "LKP_STORES", "left", [("o_STORE_ID", "store_id")], "exp_kpi", "lkp_stores_src", right_edits=drop("store_id") + [alias("store_name", "STORE_NAME"), alias("region", "REGION")]),
      sel("tgt_map_kpi", "STORE_QUARTER_KPI ports", [("o_STORE_ID", "STORE_ID"), "STORE_NAME", "REGION", ("o_YEAR_OUT", "FISCAL_YEAR"), ("o_QUARTER_OUT", "QUARTER"), ("o_TARGET", "TARGET_EUR"),
                                                     ("o_ACTUAL", "ACTUAL_EUR"), ("o_ATTAIN_PCT", "ATTAIN_PCT"), ("o_MARGIN_PCT", "MARGIN_PCT"), ("o_LINES", "LINES"), ("o_KPI_STATUS", "KPI_STATUS"), "ETL_BATCH_ID"],
          "lkp_stores"),
      out("out_store_quarter_kpi", "STORE_QUARTER_KPI", "store_quarter_kpi", "tgt_map_kpi"),
      flt("fil_has_target", "FIL_HAS_TARGET", "o_ATTAIN_RAW IS NOT NULL", "lkp_stores"),
      sql("rnk_bottom2", "RNK_BOTTOM2: Rank bottom 2 per region and quarter",
          "SELECT REGION, o_QUARTER_OUT AS QUARTER, o_STORE_ID AS STORE_ID, o_ATTAIN_PCT AS ATTAIN_PCT, WATCH_RANK FROM (SELECT *, RANK() OVER (PARTITION BY REGION, o_QUARTER_OUT ORDER BY o_ATTAIN_RAW) AS WATCH_RANK, "
          "ROW_NUMBER() OVER (PARTITION BY REGION, o_QUARTER_OUT ORDER BY o_ATTAIN_RAW, o_STORE_ID) AS rn FROM fil_has_target) WHERE rn <= 2", ["fil_has_target"]),
      out("out_store_watchlist", "STORE_WATCHLIST", "store_watchlist", "rnk_bottom2")]

README = {
    "m_STG_SALES": "## m_STG_SALES (wf_RETAIL_EDW_NIGHTLY > wklt_STAGE_AND_DIMS)\nUnion of 3 feeds, Master Outer join with lines, effective-dated product lookup (Use Last Value), 4 unconnected FX lookups, DQ Router (overlapping error groups, DEFAULT = Filter Excluded).\n**MANUAL**: SETMAXVARIABLE($$LAST_ORDER_TS) -> watermark table; Event Wait erp_extract.done -> job file-arrival trigger.",
    "m_DIM_CUSTOMER_SCD1": "## m_DIM_CUSTOMER_SCD1 (wklt_STAGE_AND_DIMS)\nShortcuts MPLT_STD_CUSTOMER + nested MPLT_STD_CODE from EDW_SHARED inlined; INITCAP via inline custom operator; Update else Insert -> Output MERGE on CUSTOMER_SK.",
    "m_FACT_SALES": "## m_FACT_SALES (wklt_FACTS)\nReads STG_SALES_LINE and DIM_CUSTOMER written by the two upstream pipelines. Variable ports -> window functions.",
    "m_AGG_STORE_KPI": "## m_AGG_STORE_KPI (reusable session: wklt_FACTS > wklt_MARTS and wf_RETAIL_MONTH_CLOSE)\nNormalizer, Full Outer join, bottom-2 Rank."}
sys.path.insert(0, GEN)
import designer_gen  # noqa
for name, nodes in [("m_STG_SALES", m1), ("m_DIM_CUSTOMER_SCD1", m2), ("m_FACT_SALES", m3), ("m_AGG_STORE_KPI", m4)]:
    spec = {"name": name, "readme": README[name], "nodes": nodes}
    if name == "m_DIM_CUSTOMER_SCD1":
        spec["inline_udos"] = {"infa_initcap": {"description": "Informatica INITCAP word rules (delimiters: white space and non-alphanumeric)",
                                                "properties": {"columns": {"type": "string", "title": "Columns (comma separated)", "default": ""}}, "code": INITCAP_CODE}}
    json.dump(spec, open(os.path.join(OUTD, name + ".spec.json"), "w"), indent=1)
    json.dump(designer_gen.build(spec), open(os.path.join(OUTD, name + ".designer.ipynb"), "w"), indent=1, ensure_ascii=False)
    print(name, len(nodes), "operators")
