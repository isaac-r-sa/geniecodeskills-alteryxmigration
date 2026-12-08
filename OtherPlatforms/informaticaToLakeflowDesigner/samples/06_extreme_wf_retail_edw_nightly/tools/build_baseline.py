#!/usr/bin/env python3
"""Baseline conversion of wf_RETAIL_EDW_NIGHTLY with the CURRENT informatica-to-vdp skill (Nov 2 operator set:
source/transform/filter 1.0/join 1.0/aggregate 1.0/combine/pivot/sql/python/output 1.0). Followed literally."""
import json, os, subprocess, sys
H = os.path.dirname(os.path.abspath(__file__))
SKILL = sys.argv[1] if len(sys.argv) > 1 else os.path.abspath(os.path.join(H, "..", "..", ".."))
OUTD = os.path.join(H, "..", "baseline"); os.makedirs(OUTD, exist_ok=True)
CAT, SCH = "daphnedemos_catalog", "migration_skill_x"
T = lambda t: {"table_source": {"tableName": f"{CAT}.{SCH}.{t}"}}
OUT = lambda t: {"catalog": CAT, "schema": SCH, "table_name": t}


def src(i, t, d): return {"id": i, "template": "source", "desc": d, "config": T(t)}
def tr(i, d, exprs, inp): return {"id": i, "template": "transform", "desc": d, "config": {"expressions": exprs}, "inputs": [inp]}
def fl(i, d, cond, inp): return {"id": i, "template": "filter", "desc": d, "config": {"condition": cond}, "inputs": [inp]}
def jn(i, d, jt, cond, exprs, l, r): return {"id": i, "template": "join", "desc": d, "config": {"join_type": jt, "join_conditions": cond, "expressions": exprs}, "inputs": [l, r]}
def sql(i, d, q, inps): return {"id": i, "template": "sql", "desc": d, "config": {"query": q}, "inputs": inps}
def cb(i, d, a, b): return {"id": i, "template": "combine", "desc": d, "config": {"operator": "UNION", "quantifier": "ALL"}, "inputs": [a, b]}
def out(i, d, t, inp): return {"id": i, "template": "output", "desc": d, "config": OUT(t), "inputs": [inp]}
def env(i="env_config"):
    return {"id": i, "template": "python", "desc": "$$LOAD_DATE / $$HIGH_VALUE_EUR from wf_RETAIL_EDW_NIGHTLY.par",
            "config": {"code": 'LOAD_DATE = "2025-12-31"   # $$LOAD_DATE\nHIGH_VALUE_EUR = 150       # $$HIGH_VALUE_EUR\n'
                               'result = spark.createDataFrame([(LOAD_DATE, HIGH_VALUE_EUR)], "load_date string, high_value_eur int")'}, "inputs": []}

ORD = ["CHANNEL", "ORDER_NO", "CUSTOMER_ID", "ORDER_TS", "CURRENCY", "PROMO", "STORE_ID"]

# ------------------------------------------------------------------------------------------- m_STG_SALES
m1 = [
    env(),
    src("sq_orders_web", "src_orders_web", "SQ_ORDERS_WEB"),
    fl("sq_orders_web_filter", "SQ Source Filter: ORDER_STATUS <> 'CANCELLED'", "order_status <> 'CANCELLED'", "sq_orders_web"),
    tr("exp_web", "EXP_WEB: two timestamp formats (IS_DATE/TO_DATE), REG_MATCH/REG_EXTRACT promo", [
        "'WEB' AS CHANNEL", "web_order_id AS ORDER_NO", "customer_no AS CUSTOMER_ID",
        "CAST(COALESCE(TRY_TO_TIMESTAMP(order_ts_txt, 'yyyy-MM-dd HH:mm:ss'), TRY_TO_TIMESTAMP(order_ts_txt, 'dd/MM/yyyy HH:mm')) AS TIMESTAMP_NTZ) AS ORDER_TS",
        "UPPER(TRIM(currency)) AS CURRENCY",
        "CASE WHEN promo_code RLIKE '(?i)^promo-.*' THEN UPPER(REGEXP_EXTRACT(promo_code, '(?i)^promo-([a-z0-9]+).*', 1)) END AS PROMO",
        "CAST(NULL AS DECIMAL(10,0)) AS STORE_ID"], "sq_orders_web_filter"),
    src("sq_orders_store", "src_orders_store", "SQ_ORDERS_STORE"),
    fl("sq_orders_store_filter", "SQ Source Filter: RECEIPT_STATUS = 'POSTED'", "receipt_status = 'POSTED'", "sq_orders_store"),
    tr("exp_store", "EXP_STORE", ["'STORE' AS CHANNEL", "receipt_no AS ORDER_NO", "CAST(CAST(TRIM(customer_ref) AS INT) AS DECIMAL(10,0)) AS CUSTOMER_ID",
                                  "CAST(sale_date AS TIMESTAMP_NTZ) AS ORDER_TS", "currency AS CURRENCY", "CAST(NULL AS STRING) AS PROMO", "store_id AS STORE_ID"], "sq_orders_store_filter"),
    src("sq_orders_app", "src_orders_app", "SQ_ORDERS_APP"),
    fl("sq_orders_app_filter", "SQ Source Filter: IS_TEST = 'N'", "is_test = 'N'", "sq_orders_app"),
    tr("exp_app", "EXP_APP: ADD_TO_DATE(1970-01-01, 'SS', EPOCH_S)", ["'APP' AS CHANNEL", "app_order_id AS ORDER_NO", "cust AS CUSTOMER_ID",
                                                                     "TIMESTAMP_NTZ'1970-01-01 00:00:00' + make_dt_interval(0, 0, 0, CAST(epoch_s AS INT)) AS ORDER_TS",
                                                                     "ccy AS CURRENCY", "CAST(NULL AS STRING) AS PROMO", "CAST(NULL AS DECIMAL(10,0)) AS STORE_ID"], "sq_orders_app_filter"),
    cb("un_orders_1", "UN_ORDERS (groups WEB + STORE)", "exp_web", "exp_store"),
    cb("un_orders", "UN_ORDERS (+ group APP)", "un_orders_1", "exp_app"),
    src("sq_order_lines", "src_order_lines", "SQ_ORDER_LINES"),
    fl("sq_order_lines_override", "Session SQL override wins over the mapping override: QTY > 0", "qty > 0", "sq_order_lines"),
    jn("jnr_order_lines", "JNR_ORDER_LINES Master Outer: keep every detail (line) row", "left", "left.channel_cd = right.CHANNEL AND left.order_no = right.ORDER_NO",
       ["left.channel_cd", "left.order_no AS ORDER_NO1", "left.line_no", "left.product_id", "left.qty", "left.unit_price", "left.disc_pct",
        "right.ORDER_NO AS HDR_ORDER_NO", "right.CUSTOMER_ID", "right.ORDER_TS", "right.CURRENCY", "right.PROMO", "right.STORE_ID"],
       "sq_order_lines_override", "un_orders"),
    tr("mplt_std_code_ccy", "MPLT_STD_CODE (inlined): currency, default EUR", ["*", "CASE WHEN CURRENCY IS NULL OR TRIM(CURRENCY) = '' THEN 'EUR' ELSE UPPER(TRIM(CURRENCY)) END AS o_CURRENCY"], "jnr_order_lines"),
    tr("exp_line_calc", "EXP_LINE_CALC", ["*", "CAST(ORDER_TS AS DATE) AS o_ORDER_DATE", "channel_cd || '-' || LPAD(CAST(ORDER_NO1 AS STRING), 8, '0') AS o_ORDER_KEY",
                                          "ROUND(qty * unit_price * (1 - disc_pct), 2) AS o_NET_AMOUNT", "CASE WHEN HDR_ORDER_NO IS NULL THEN 1 ELSE 0 END AS o_HDR_MISSING"],
       "mplt_std_code_ccy"),
    src("lkp_product_src", "src_product_versions", "LKP_PRODUCT_VERSION source"),
    sql("lkp_product_version", "LKP_PRODUCT_VERSION: range condition + Use Last Value (ORDER BY PRODUCT_ID, VALID_FROM, VERSION_NO of the SQL override)",
        "SELECT l.*, p.version_no AS VERSION_NO, p.product_name AS PRODUCT_NAME, p.category AS CATEGORY, p.std_cost AS STD_COST FROM exp_line_calc l "
        "LEFT JOIN (SELECT * FROM lkp_product_src) p ON p.product_id = l.product_id AND p.valid_from <= l.o_ORDER_DATE AND p.valid_to >= l.o_ORDER_DATE "
        "QUALIFY ROW_NUMBER() OVER (PARTITION BY l.channel_cd, l.ORDER_NO1, l.line_no ORDER BY p.valid_from DESC, p.version_no DESC) = 1",
        ["exp_line_calc", "lkp_product_src"]),
    tr("exp_fx_keys", "keys for the 4 :LKP.LKP_FX calls", ["*", "o_ORDER_DATE AS fx_d0", "DATE_ADD(o_ORDER_DATE, -1) AS fx_d1", "DATE_ADD(o_ORDER_DATE, -2) AS fx_d2", "DATE_ADD(o_ORDER_DATE, -3) AS fx_d3"],
       "lkp_product_version"),
    src("lkp_fx_src", "src_fx_rates", "LKP_FX source"),
]
prev = "exp_fx_keys"
for k in range(4):
    m1.append(jn(f"lkp_fx_d{k}", f":LKP.LKP_FX(o_CURRENCY, order date - {k})", "left", f"left.o_CURRENCY = right.from_ccy AND left.fx_d{k} = right.rate_date",
                 ["left.*", f"right.rate_to_eur AS fx_rate_d{k}"], prev, "lkp_fx_src"))
    prev = f"lkp_fx_d{k}"
m1 += [
    {"id": "jn_env", "template": "join", "desc": "cross join with env_config", "config": {"join_type": "cross", "join_conditions": "", "expressions": ["left.*", "right.load_date", "right.high_value_eur"]},
     "inputs": [prev, "env_config"]},
    tr("exp_fx", "EXP_FX: FX fallback chain", ["*", "CASE WHEN o_CURRENCY = 'EUR' THEN 1 ELSE COALESCE(fx_rate_d0, fx_rate_d1, fx_rate_d2, fx_rate_d3) END AS o_FX_RATE",
                                                "CAST(load_date AS DATE) AS o_LOAD_DATE"], "jn_env"),
    tr("exp_fx_2", "EXP_FX: amounts", ["*", "ROUND(o_NET_AMOUNT * o_FX_RATE, 2) AS o_AMOUNT_EUR"], "exp_fx"),
    tr("exp_fx_3", "EXP_FX: margin, high value", ["*", "ROUND(o_AMOUNT_EUR - qty * STD_COST, 2) AS o_MARGIN_EUR", "CASE WHEN o_AMOUNT_EUR >= high_value_eur THEN 'Y' ELSE 'N' END AS o_HIGH_VALUE"], "exp_fx_2"),
]
ERRS = [("NO_HEADER", "o_HDR_MISSING = 1"), ("NO_PRODUCT", "VERSION_NO IS NULL"), ("BAD_PRICE", "unit_price IS NULL"), ("DATE_FX", "o_HDR_MISSING = 0 AND (o_ORDER_DATE IS NULL OR o_FX_RATE IS NULL)")]
for k, c in ERRS:
    m1.append(fl(f"rtr_dq_{k.lower()}", f"RTR_DQ group ERR_{k}", c, "exp_fx_3"))
    m1.append(tr(f"exp_err_{k.lower()}", f"EXP_ERR_{k}", [f"'{k}' AS ERROR_CODE", "channel_cd AS CHANNEL", "ORDER_NO1 AS ORDER_NO", "line_no AS LINE_NO", "product_id AS PRODUCT_ID", "o_LOAD_DATE AS LOAD_DATE"], f"rtr_dq_{k.lower()}"))
m1 += [cb("err_union_1", "ERR_SALES_LINE1 + 2", "exp_err_no_header", "exp_err_no_product"), cb("err_union_2", "+ ERR_SALES_LINE3", "err_union_1", "exp_err_bad_price"),
       cb("err_union", "+ ERR_SALES_LINE4", "err_union_2", "exp_err_date_fx"), out("out_err_sales_line", "ERR_SALES_LINE (4 target instances)", "err_sales_line", "err_union"),
       fl("rtr_dq_default", "RTR_DQ DEFAULT group (valid rows)", " AND ".join(f"NOT COALESCE({c}, false)" for _, c in ERRS), "exp_fx_3"),
       tr("tgt_map_stg", "STG_SALES_LINE target ports", ["o_ORDER_KEY AS ORDER_KEY", "channel_cd AS CHANNEL", "ORDER_NO1 AS ORDER_NO", "line_no AS LINE_NO", "CUSTOMER_ID", "STORE_ID",
                                                         "o_ORDER_DATE AS ORDER_DATE", "product_id AS PRODUCT_ID", "VERSION_NO AS PRODUCT_VERSION", "PRODUCT_NAME", "CATEGORY", "qty AS QTY",
                                                         "o_NET_AMOUNT AS NET_AMOUNT", "o_CURRENCY AS CURRENCY", "o_FX_RATE AS FX_RATE", "o_AMOUNT_EUR AS AMOUNT_EUR", "o_MARGIN_EUR AS MARGIN_EUR",
                                                         "o_HIGH_VALUE AS HIGH_VALUE_FLAG", "PROMO", "o_LOAD_DATE AS LOAD_DATE"], "rtr_dq_default"),
       out("out_stg_sales_line", "STG_SALES_LINE", "stg_sales_line", "tgt_map_stg")]

# ------------------------------------------------------------------------------------------- m_DIM_CUSTOMER_SCD1
m2 = [
    env(),
    src("sq_customers", "src_customers", "SQ_CUSTOMERS (sorted by CUST_ID)"),
    tr("mplt_std_customer", "MPLT_STD_CUSTOMER (inlined, incl. nested MPLT_STD_CODE for the segment)", [
        "cust_id AS o_CUSTOMER_ID", "COALESCE(INITCAP(TRIM(first_nm)), '') || ' ' || COALESCE(INITCAP(TRIM(last_nm)), '') AS o_FULL_NAME", "LOWER(TRIM(email_addr)) AS o_EMAIL",
        "CASE UPPER(TRIM(country_txt)) WHEN 'DE' THEN 'DE' WHEN 'GERMANY' THEN 'DE' WHEN 'AT' THEN 'AT' WHEN 'AUSTRIA' THEN 'AT' WHEN 'CH' THEN 'CH' WHEN 'SCHWEIZ' THEN 'CH' WHEN 'NL' THEN 'NL' ELSE 'XX' END AS o_COUNTRY",
        "CASE WHEN segment_cd IS NULL OR TRIM(segment_cd) = '' THEN 'UNKNOWN' ELSE UPPER(TRIM(segment_cd)) END AS o_SEGMENT",
        "CASE WHEN phone IS NULL THEN NULL ELSE '+49 ' || REGEXP_REPLACE(REPLACE(REPLACE(phone, '+49', ''), '0049-', ''), '[^0-9]', '') END AS o_PHONE",
        "TRY_TO_DATE(created_yyyymmdd, 'yyyyMMdd') AS o_CREATED_DT"], "sq_customers"),
    tr("tgt_map_profile", "CUSTOMER_PROFILE ports", ["o_CUSTOMER_ID AS CUSTOMER_ID", "o_FULL_NAME AS FULL_NAME", "o_PHONE AS PHONE", "o_CREATED_DT AS CREATED_DT"], "mplt_std_customer"),
    out("out_customer_profile", "CUSTOMER_PROFILE", "customer_profile", "tgt_map_profile"),
    src("lkp_dim_customer_src", "dim_customer", "LKP_DIM_CUSTOMER (lookup on the target)"),
    jn("lkp_dim_customer", "LKP_DIM_CUSTOMER", "left", "left.o_CUSTOMER_ID = right.customer_id",
       ["left.*", "right.customer_sk AS LKP_CUSTOMER_SK", "right.email AS LKP_EMAIL", "right.segment AS LKP_SEGMENT", "right.country AS LKP_COUNTRY"], "mplt_std_customer", "lkp_dim_customer_src"),
    tr("exp_hash", "EXP_HASH: MD5 with NULL-as-empty concatenation", ["*",
        "MD5(COALESCE(o_EMAIL, '') || '|' || COALESCE(o_SEGMENT, '') || '|' || COALESCE(o_COUNTRY, '')) AS v_NEW_HASH",
        "MD5(COALESCE(LKP_EMAIL, '') || '|' || COALESCE(LKP_SEGMENT, '') || '|' || COALESCE(LKP_COUNTRY, '')) AS v_OLD_HASH"], "lkp_dim_customer"),
    tr("exp_action", "EXP_HASH o_ACTION", ["*", "CASE WHEN LKP_CUSTOMER_SK IS NULL THEN 'I' WHEN v_NEW_HASH <> v_OLD_HASH THEN 'U' ELSE 'N' END AS o_ACTION"], "exp_hash"),
    {"id": "jn_env", "template": "join", "desc": "cross join env_config", "config": {"join_type": "cross", "join_conditions": "", "expressions": ["left.*", "right.load_date"]}, "inputs": ["exp_action", "env_config"]},
    fl("rtr_action_insert", "RTR_ACTION INSERT", "o_ACTION = 'I'", "jn_env"),
    sql("seq_customer_sk", "SEQ_CUSTOMER_SK: persisted Current Value 1421, insert path only, arrival order = CUST_ID",
        "SELECT *, 1421 - 1 + ROW_NUMBER() OVER (ORDER BY o_CUSTOMER_ID) AS NEXTVAL FROM rtr_action_insert", ["rtr_action_insert"]),
    tr("exp_ins", "EXP_INS + UPD_INSERT (DD_INSERT)", ["CAST(NEXTVAL AS DECIMAL(10,0)) AS customer_sk", "o_CUSTOMER_ID AS customer_id", "o_EMAIL AS email", "o_SEGMENT AS segment", "o_COUNTRY AS country",
                                                      "CAST(load_date AS DATE) AS last_update_dt", "'NIGHTLY_' || DATE_FORMAT(CAST(load_date AS DATE), 'yyyyMMdd') AS etl_batch_id"], "seq_customer_sk"),
    fl("rtr_action_update", "RTR_ACTION UPDATE", "o_ACTION = 'U'", "jn_env"),
    tr("exp_upd", "EXP_UPD + UPD_UPDATE (DD_UPDATE)", ["LKP_CUSTOMER_SK AS customer_sk", "o_CUSTOMER_ID AS customer_id", "o_EMAIL AS email", "o_SEGMENT AS segment", "o_COUNTRY AS country",
                                                      "CAST(load_date AS DATE) AS last_update_dt", "'NIGHTLY_' || DATE_FORMAT(CAST(load_date AS DATE), 'yyyyMMdd') AS etl_batch_id"], "rtr_action_update"),
    # final-state rebuild (Step 7): unchanged current rows + updated rows + inserted rows
    jn("dim_unchanged", "current rows not updated", "left_anti", "left.customer_id = right.customer_id",
       ["left.customer_sk", "left.customer_id", "left.email", "left.segment", "left.country", "left.last_update_dt", "left.etl_batch_id"], "lkp_dim_customer_src", "exp_upd"),
    cb("dim_union_1", "unchanged + updated", "dim_unchanged", "exp_upd"), cb("dim_union", "+ inserted", "dim_union_1", "exp_ins"),
    out("out_dim_customer", "DIM_CUSTOMER (Update else Insert -> final-state rebuild)", "dim_customer", "dim_union"),
]

# ------------------------------------------------------------------------------------------- m_FACT_SALES
m3 = [
    src("sq_stg_sales_line", "stg_sales_line", "SQ_STG_SALES_LINE (written by m_STG_SALES)"),
    src("lkp_dim_customer_src", "dim_customer", "LKP_DIM_CUSTOMER (written by m_DIM_CUSTOMER_SCD1)"),
    jn("lkp_dim_customer", "LKP_DIM_CUSTOMER", "left", "left.CUSTOMER_ID = right.customer_id", ["left.*", "right.customer_sk AS LKP_CUSTOMER_SK", "right.segment AS LKP_SEGMENT"],
       "sq_stg_sales_line", "lkp_dim_customer_src"),
    sql("exp_running", "SRT_CUST_DATE + EXP_RUNNING variable ports (row order) + SEQ_FACT_SK -> window functions",
        "SELECT *, SUM(AMOUNT_EUR) OVER (PARTITION BY CUSTOMER_ID ORDER BY ORDER_DATE, ORDER_KEY, LINE_NO) AS o_CUM_SPEND_EUR, "
        "DENSE_RANK() OVER (PARTITION BY CUSTOMER_ID ORDER BY ORDER_DATE, ORDER_KEY) AS o_CUST_ORDER_SEQ, "
        "5000001 - 1 + ROW_NUMBER() OVER (ORDER BY CUSTOMER_ID, ORDER_DATE, ORDER_KEY, LINE_NO) AS o_FACT_SK FROM lkp_dim_customer", ["lkp_dim_customer"]),
    tr("exp_running_2", "EXP_RUNNING outputs", ["*", "COALESCE(LKP_CUSTOMER_SK, -1) AS o_CUSTOMER_SK", "COALESCE(LKP_SEGMENT, 'UNKNOWN') AS o_SEGMENT",
                                                 "CASE WHEN o_CUM_SPEND_EUR >= 1500 THEN 'GOLD' WHEN o_CUM_SPEND_EUR >= 500 THEN 'SILVER' ELSE 'BRONZE' END AS o_LOYALTY_TIER",
                                                 "DATE_FORMAT(ORDER_DATE, 'yyyy-MM') AS o_MONTH_KEY", "'NIGHTLY_20251231' AS ETL_BATCH_ID"], "exp_running"),
    tr("tgt_map_fact", "FACT_SALES ports", ["o_FACT_SK AS FACT_SK", "ORDER_KEY", "LINE_NO", "o_CUSTOMER_SK AS CUSTOMER_SK", "CUSTOMER_ID", "ORDER_DATE", "CHANNEL", "STORE_ID", "PRODUCT_ID",
                                            "CATEGORY", "QTY", "AMOUNT_EUR", "MARGIN_EUR", "o_CUM_SPEND_EUR AS CUM_SPEND_EUR", "o_CUST_ORDER_SEQ AS CUST_ORDER_SEQ", "o_LOYALTY_TIER AS LOYALTY_TIER", "ETL_BATCH_ID"],
       "exp_running_2"),
    out("out_fact_sales", "FACT_SALES", "fact_sales", "tgt_map_fact"),
    sql("agg_cust_month", "AGG_CUST_MONTH (sorted input; last-row pass-through via MAX_BY)",
        "SELECT o_CUSTOMER_SK AS CUSTOMER_SK, CUSTOMER_ID, o_MONTH_KEY AS MONTH_KEY, SUM(AMOUNT_EUR) AS REVENUE_EUR, MAX(o_CUST_ORDER_SEQ) - MIN(o_CUST_ORDER_SEQ) + 1 AS ORDERS, "
        "COUNT(CASE WHEN CHANNEL = 'WEB' THEN LINE_NO END) AS LINES_WEB, SUM(CASE WHEN HIGH_VALUE_FLAG = 'Y' THEN 1 ELSE 0 END) AS HIGH_VALUE_LINES, "
        "ROUND(MEDIAN(AMOUNT_EUR), 2) AS MEDIAN_LINE_EUR, MAX_BY(o_LOYALTY_TIER, o_FACT_SK) AS TIER_AT_MONTH_END, MAX_BY(o_SEGMENT, o_FACT_SK) AS SEGMENT "
        "FROM exp_running_2 GROUP BY o_CUSTOMER_SK, CUSTOMER_ID, o_MONTH_KEY", ["exp_running_2"]),
    out("out_agg_customer_month", "AGG_CUSTOMER_MONTH", "agg_customer_month", "agg_cust_month"),
    {"id": "agg_prod_month", "template": "aggregate", "desc": "AGG_PROD_MONTH", "inputs": ["exp_running_2"],
     "config": {"group_bys": [{"expr": "CATEGORY", "type": "expr"}, {"expr": "PRODUCT_ID", "type": "expr"}, {"expr": "o_MONTH_KEY", "type": "expr"}],
                "aggregations": [{"columnExpr": {"expr": "AMOUNT_EUR", "type": "expr"}, "fn": "SUM", "alias": "REVENUE_EUR"}, {"columnExpr": {"expr": "QTY", "type": "expr"}, "fn": "SUM", "alias": "QTY_SUM"}]}},
    sql("rnk_top3", "RNK_TOP3: RANK() per CATEGORY, month; top 3", "SELECT CATEGORY, o_MONTH_KEY AS MONTH_KEY, PRODUCT_ID, REVENUE_EUR, QTY_SUM AS QTY, RANK_NO FROM ("
        "SELECT *, RANK() OVER (PARTITION BY CATEGORY, o_MONTH_KEY ORDER BY REVENUE_EUR DESC) AS RANK_NO FROM agg_prod_month) WHERE RANK_NO <= 3", ["agg_prod_month"]),
    out("out_top_products_month", "TOP_PRODUCTS_MONTH", "top_products_month", "rnk_top3"),
]

# ------------------------------------------------------------------------------------------- m_AGG_STORE_KPI
m4 = [
    src("sq_fact_sales", "fact_sales", "SQ_FACT_SALES (written by m_FACT_SALES)"),
    fl("sq_fact_sales_filter", "Source Filter CHANNEL = 'STORE'", "CHANNEL = 'STORE'", "sq_fact_sales"),
    tr("exp_qtr", "EXP_QTR", ["*", "YEAR(ORDER_DATE) AS o_YEAR", "QUARTER(ORDER_DATE) AS o_QUARTER"], "sq_fact_sales_filter"),
    {"id": "agg_store_q", "template": "aggregate", "desc": "AGG_STORE_Q", "inputs": ["exp_qtr"],
     "config": {"group_bys": [{"expr": "STORE_ID", "type": "expr"}, {"expr": "o_YEAR", "type": "expr"}, {"expr": "o_QUARTER", "type": "expr"}],
                "aggregations": [{"columnExpr": {"expr": "AMOUNT_EUR", "type": "expr"}, "fn": "SUM", "alias": "ACTUAL"}, {"columnExpr": {"expr": "MARGIN_EUR", "type": "expr"}, "fn": "SUM", "alias": "MARGIN"},
                                 {"columnExpr": {"expr": "STORE_ID", "type": "expr"}, "fn": "COUNT", "alias": "LINES"}]}},
    src("sq_store_targets", "src_store_targets", "SQ_STORE_TARGETS"),
    sql("nrm_targets", "NRM_TARGETS: Normalizer OCCURS 4, GCID = occurrence", "SELECT store_id AS STORE_ID1, fiscal_year AS FISCAL_YEAR, GCID_TGT_Q, TGT_Q FROM sq_store_targets "
        "LATERAL VIEW STACK(4, 1, tgt_q1, 2, tgt_q2, 3, tgt_q3, 4, tgt_q4) s AS GCID_TGT_Q, TGT_Q", ["sq_store_targets"]),
    jn("jnr_tgt_act", "JNR_TGT_ACT Full Outer", "full", "left.STORE_ID = right.STORE_ID1 AND left.o_YEAR = right.FISCAL_YEAR AND left.o_QUARTER = right.GCID_TGT_Q",
       ["left.STORE_ID", "left.o_YEAR", "left.o_QUARTER", "left.ACTUAL", "left.MARGIN", "left.LINES", "right.STORE_ID1", "right.FISCAL_YEAR", "right.TGT_Q", "right.GCID_TGT_Q"],
       "agg_store_q", "nrm_targets"),
    tr("exp_kpi", "EXP_KPI (1)", ["COALESCE(STORE_ID, STORE_ID1) AS o_STORE_ID", "COALESCE(o_YEAR, FISCAL_YEAR) AS o_YEAR_OUT", "COALESCE(o_QUARTER, GCID_TGT_Q) AS o_QUARTER_OUT",
                                  "COALESCE(ACTUAL, 0) AS o_ACTUAL", "COALESCE(LINES, 0) AS o_LINES", "MARGIN", "TGT_Q AS o_TARGET"], "jnr_tgt_act"),
    tr("exp_kpi_2", "EXP_KPI (2)", ["*", "CASE WHEN o_TARGET IS NULL OR o_TARGET = 0 THEN NULL ELSE o_ACTUAL / o_TARGET * 100 END AS o_ATTAIN_RAW",
                                    "CASE WHEN o_ACTUAL = 0 THEN 0 ELSE ROUND(MARGIN / o_ACTUAL * 100, 2) END AS o_MARGIN_PCT"], "exp_kpi"),
    tr("exp_kpi_3", "EXP_KPI (3)", ["*", "ROUND(o_ATTAIN_RAW, 1) AS o_ATTAIN_PCT",
                                    "CASE WHEN o_ATTAIN_RAW IS NULL THEN 'NO TARGET' WHEN o_ATTAIN_RAW >= 100 THEN 'ON TRACK' WHEN o_ATTAIN_RAW >= 80 THEN 'AT RISK' ELSE 'OFF TRACK' END AS o_KPI_STATUS"], "exp_kpi_2"),
    src("lkp_stores_src", "src_stores", "LKP_STORES"),
    jn("lkp_stores", "LKP_STORES", "left", "left.o_STORE_ID = right.store_id", ["left.*", "right.store_name AS STORE_NAME", "right.region AS REGION"], "exp_kpi_3", "lkp_stores_src"),
    tr("tgt_map_kpi", "STORE_QUARTER_KPI ports", ["o_STORE_ID AS STORE_ID", "STORE_NAME", "REGION", "o_YEAR_OUT AS FISCAL_YEAR", "o_QUARTER_OUT AS QUARTER", "o_TARGET AS TARGET_EUR",
                                                  "o_ACTUAL AS ACTUAL_EUR", "o_ATTAIN_PCT AS ATTAIN_PCT", "o_MARGIN_PCT AS MARGIN_PCT", "o_LINES AS LINES", "o_KPI_STATUS AS KPI_STATUS",
                                                  "'NIGHTLY_20251231' AS ETL_BATCH_ID"], "lkp_stores"),
    out("out_store_quarter_kpi", "STORE_QUARTER_KPI", "store_quarter_kpi", "tgt_map_kpi"),
    fl("fil_has_target", "FIL_HAS_TARGET", "o_ATTAIN_RAW IS NOT NULL", "lkp_stores"),
    sql("rnk_bottom2", "RNK_BOTTOM2", "SELECT REGION, o_QUARTER_OUT AS QUARTER, o_STORE_ID AS STORE_ID, o_ATTAIN_PCT AS ATTAIN_PCT, WATCH_RANK FROM ("
        "SELECT *, RANK() OVER (PARTITION BY REGION, o_QUARTER_OUT ORDER BY o_ATTAIN_RAW ASC) AS WATCH_RANK FROM fil_has_target) WHERE WATCH_RANK <= 2", ["fil_has_target"]),
    out("out_store_watchlist", "STORE_WATCHLIST", "store_watchlist", "rnk_bottom2"),
]

READ = {"m_STG_SALES": "Converted from PowerCenter mapping **m_STG_SALES** (worklet wklt_STAGE_AND_DIMS). MANUAL: SETMAXVARIABLE($$LAST_ORDER_TS) persistent variable -> watermark table; session Pre SQL TRUNCATE is implicit in overwrite.",
        "m_DIM_CUSTOMER_SCD1": "Converted from **m_DIM_CUSTOMER_SCD1**: mapplet MPLT_STD_CUSTOMER + nested MPLT_STD_CODE (shortcuts from EDW_SHARED) inlined; Update else Insert as final-state rebuild.",
        "m_FACT_SALES": "Converted from **m_FACT_SALES** (worklet wklt_FACTS). Depends on m_STG_SALES and m_DIM_CUSTOMER_SCD1 outputs.",
        "m_AGG_STORE_KPI": "Converted from **m_AGG_STORE_KPI** (reusable session in wklt_MARTS and wf_RETAIL_MONTH_CLOSE). Depends on m_FACT_SALES."}
sys.path.insert(0, SKILL)
import designer_gen  # noqa
for name, nodes in [("m_STG_SALES", m1), ("m_DIM_CUSTOMER_SCD1", m2), ("m_FACT_SALES", m3), ("m_AGG_STORE_KPI", m4)]:
    spec = {"name": name, "readme": READ[name], "nodes": nodes}
    json.dump(spec, open(os.path.join(OUTD, name + ".spec.json"), "w"), indent=1)
    nb = designer_gen.build(spec)
    json.dump(nb, open(os.path.join(OUTD, name + ".designer.ipynb"), "w"), indent=1, ensure_ascii=False)
    print(name, len(nodes), "operators")
