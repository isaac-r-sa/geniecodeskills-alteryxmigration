#!/usr/bin/env python3
"""BASELINE conversion: the Dataiku skill as it is today (v1 designer_gen.py, v1 templates).
Hand-converts the DSS export in source/ into JSON specs, one per Designer file, then builds
.designer.ipynb with designer_gen.py. Usage: build_baseline.py <out_dir>  (out_dir = baseline/)
Node ids double as temp-view names inside sql operators."""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import designer_gen  # noqa: E402  (copied, unmodified, from the skill)

OUT = sys.argv[1]
SPECS = os.path.join(OUT, "specs")
DES = os.path.join(OUT, "designer")
os.makedirs(SPECS, exist_ok=True)
os.makedirs(DES, exist_ok=True)

CAT, SCH = "daphnedemos_catalog", "mig_cx_dku_03"
VOL = f"/Volumes/{CAT}/{SCH}/raw/src"
T = lambda name: f"{CAT}.{SCH}.{name}"   # noqa: E731


def src_file(nid, file, desc):
    return {"id": nid, "template": "source", "desc": desc, "config": {"file_source": {"path": f"{VOL}/{file}", "header": True}}}


def src_table(nid, table, desc):
    return {"id": nid, "template": "source", "desc": desc, "config": {"table_source": {"tableName": T(table)}}}


def out(nid, inp, table, desc):
    return {"id": nid, "template": "output", "desc": desc, "config": {"catalog": CAT, "schema": SCH, "table_name": table}, "inputs": [inp]}


def tr(nid, inp, exprs, desc=""):
    return {"id": nid, "template": "transform", "desc": desc, "config": {"expressions": exprs}, "inputs": [inp]}


def flt(nid, inp, cond, desc=""):
    return {"id": nid, "template": "filter", "desc": desc, "config": {"condition": cond}, "inputs": [inp]}


def join(nid, left, right, how, cond, exprs, desc=""):
    cfg = {"join_type": how, "join_conditions": cond, "expressions": exprs}
    return {"id": nid, "template": "join", "desc": desc, "config": cfg, "inputs": [left, right]}


def sql(nid, query, inp, desc=""):
    return {"id": nid, "template": "sql", "desc": desc, "config": {"query": query}, "inputs": inp if isinstance(inp, list) else [inp]}


def py(nid, code, inputs, desc=""):
    return {"id": nid, "template": "python", "desc": desc, "config": {"code": code}, "inputs": inputs}


def write_spec(name, readme, nodes):
    spec = {"name": name, "readme": readme, "nodes": nodes}
    p = os.path.join(SPECS, f"{name}.spec.json")
    json.dump(spec, open(p, "w"), indent=1, ensure_ascii=False)
    nb = designer_gen.build(spec)
    nbp = os.path.join(DES, f"{name}.designer.ipynb")
    json.dump(nb, open(nbp, "w"), indent=1, ensure_ascii=False)
    print("wrote", nbp, "operators:", len(nodes))


def readme(title, rows, extra=""):
    t = "\n".join(f"| {a} | {b} |" for a, b in rows)
    return f"# {title} (baseline: Dataiku skill v1)\n\n| DSS recipe / step | Designer operator |\n|---|---|\n{t}\n\n{extra}"


# ============================================================ 1. CRM_CORE customers
name = "crm_core_customers"
write_spec(name, readme("CRM_CORE customers", [
    ("prep_customers (Prepare)", "t_clean, f_key, t_country, t_tier"),
    ("topn_customer_latest (Top N)", "topn (sql ROW_NUMBER)"),
], "MANUAL: none. Writes crm_customers_dedup."), [
    src_file("src_customers", "crm_customers_raw.csv", "crm_customers_raw (UploadedFiles csv)"),
    tr("t_clean", "src_customers", [
        "row_id",
        "UPPER(TRIM(customer_id)) AS customer_id",
        "COALESCE(TRIM(first_name), '') AS first_name",
        "CASE WHEN TRIM(country) IS NULL OR TRIM(country) = '' THEN 'XX' ELSE TRIM(country) END AS country_t",
        "signup_date",
        "CASE WHEN TRIM(loyalty_tier) IS NULL OR TRIM(loyalty_tier) = '' THEN 'STANDARD' ELSE UPPER(TRIM(loyalty_tier)) END AS loyalty_tier",
    ], "TRIM/TO_UPPER/FillEmpty"),
    flt("f_key", "t_clean", "customer_id IS NOT NULL AND customer_id <> ''", "RemoveRowsOnEmpty customer_id"),
    tr("t_country", "f_key", [
        "row_id", "customer_id", "first_name",
        "CASE LOWER(country_t) WHEN 'germany' THEN 'DE' WHEN 'deutschland' THEN 'DE' WHEN 'austria' THEN 'AT' WHEN 'österreich' THEN 'AT' ELSE UPPER(country_t) END AS country_iso",
        "CAST(TRY_TO_TIMESTAMP(signup_date, 'yyyy-MM-dd') AS DATE) AS sd1",
        "CAST(TRY_TO_TIMESTAMP(signup_date, 'dd.MM.yyyy') AS DATE) AS sd2",
        "loyalty_tier",
    ], "FindReplace + TO_UPPER; sequential: country_iso needs country_t from previous step"),
    tr("t_tier", "t_country", [
        "row_id", "customer_id", "first_name", "country_iso", "loyalty_tier",
        "COALESCE(sd1, sd2) AS signup_date",
        "CASE WHEN loyalty_tier = 'PLATINUM' THEN 4 WHEN loyalty_tier = 'GOLD' THEN 3 WHEN loyalty_tier = 'SILVER' THEN 2 ELSE 1 END AS tier_rank",
        "CASE WHEN first_name = '' THEN 'Guest' ELSE first_name END || ' - ' || customer_id AS display_name",
        "DATEDIFF(DATE'2026-11-30', COALESCE(sd1, sd2)) AS tenure_days",
        "YEAR(COALESCE(sd1, sd2)) AS signup_year",
    ], "formulas (nested if as CASE, tenure via diff(asDate(as_of), signup))"),
    sql("topn_customer_latest",
        "SELECT row_id, customer_id, first_name, country_iso, signup_date, loyalty_tier, tier_rank, display_name, tenure_days, signup_year "
        "FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY signup_date DESC NULLS LAST, row_id DESC) AS rn FROM t_tier) WHERE rn = 1",
        "t_tier", "Top N: first 1 per customer_id, signup_date desc nulls last, row_id desc"),
    out("out_crm_customers_dedup", "topn_customer_latest", "crm_customers_dedup", "managed output"),
])

# ============================================================ 2. CRM_CORE RFM
name = "crm_core_rfm"
write_spec(name, readme("CRM_CORE RFM", [
    ("prep_txn (Prepare)", "t_txn1, f_txn_key, t_txn2, f_txn_date, t_txn3"),
    ("join_txn_customer (Join LEFT, computed col)", "join_txn"),
    ("window_txn_running (Window)", "window_sql"),
    ("group_rfm (Group incl countDistinct)", "group_sql"),
    ("sql_rfm_scores (Redshift SQL)", "rfm_sql (rewritten to Spark SQL)"),
], "crm_customers_dedup is read as a table written by crm_core_customers."), [
    src_file("src_txn", "crm_transactions_raw.csv", "crm_transactions_raw"),
    tr("t_txn1", "src_txn", [
        "txn_id", "UPPER(TRIM(customer_id)) AS customer_id", "txn_date",
        "UPPER(TRIM(store_id)) AS store_id",
        "CASE WHEN TRIM(channel) IS NULL OR TRIM(channel) = '' THEN 'UNKNOWN' ELSE UPPER(TRIM(channel)) END AS channel",
        "amount_eur AS amount_raw",
    ]),
    flt("f_txn_key", "t_txn1", "customer_id IS NOT NULL AND customer_id <> ''"),
    tr("t_txn2", "f_txn_key", [
        "txn_id", "customer_id", "store_id", "channel",
        "COALESCE(CAST(TRY_TO_TIMESTAMP(txn_date, 'yyyy-MM-dd') AS DATE), CAST(TRY_TO_TIMESTAMP(txn_date, 'dd.MM.yyyy') AS DATE)) AS txn_date",
        "CAST(amount_raw AS DOUBLE) AS amount_num",
    ], "DateParser (2 formats) then amount to number"),
    flt("f_txn_date", "t_txn2", "txn_date IS NOT NULL"),
    tr("t_txn3", "f_txn_date", [
        "txn_id", "customer_id", "txn_date", "store_id", "channel",
        "FLOOR(amount_num * 100 + 0.5) / 100 AS amount_eur",
        "CASE WHEN amount_num < 0 THEN 1 ELSE 0 END AS is_refund",
    ], "round(amount*100)/100 = Java Math.round"),
    src_table("src_dedup", "crm_customers_dedup", "crm_customers_dedup (written by crm_core_customers)"),
    join("join_txn", "t_txn3", "src_dedup",
         "left", "left.customer_id = right.customer_id", [
        "left.txn_id", "left.customer_id", "left.txn_date", "left.store_id", "left.amount_eur", "left.channel", "left.is_refund",
        "right.country_iso", "right.tier_rank", "DATEDIFF(left.txn_date, right.signup_date) AS tenure_at_txn"]),
    sql("window_sql",
        "SELECT txn_id, customer_id, txn_date, store_id, amount_eur, channel, is_refund, country_iso, tier_rank, tenure_at_txn, "
        "ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY txn_date, txn_id) AS row_number, "
        "SUM(amount_eur) OVER (PARTITION BY customer_id ORDER BY txn_date, txn_id ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS amount_eur_running, "
        "DATEDIFF(txn_date, LAG(txn_date, 1) OVER (PARTITION BY customer_id ORDER BY txn_date, txn_id)) AS txn_date_lagdiff1 "
        "FROM join_txn", "join_txn", "Window: running sum ROWS frame, lagdiff, row number (tie-break txn_id)"),
    sql("group_sql",
        "SELECT customer_id, country_iso, MAX(txn_date) AS txn_date_max, COUNT(*) AS `count`, SUM(amount_eur) AS amount_eur_sum, "
        "AVG(amount_eur) AS amount_eur_avg, MAX(amount_eur_running) AS amount_eur_running_max, "
        "COUNT(DISTINCT store_id) AS store_id_distinct, SUM(is_refund) AS is_refund_sum, AVG(txn_date_lagdiff1) AS txn_date_lagdiff1_avg "
        "FROM window_sql GROUP BY customer_id, country_iso", "window_sql", "Group: countDistinct -> sql"),
    sql("rfm_sql",
        "WITH g AS (SELECT customer_id, country_iso, txn_date_max, `count` AS n_txn, ROUND(amount_eur_sum, 2) AS amount_sum, "
        "amount_eur_avg AS avg_amount, amount_eur_running_max AS spend_running_max, store_id_distinct, is_refund_sum AS refund_count, "
        "txn_date_lagdiff1_avg AS avg_gap_days FROM group_sql), "
        "s AS (SELECT *, NTILE(5) OVER (ORDER BY txn_date_max, customer_id) AS r_score, "
        "NTILE(5) OVER (ORDER BY n_txn, customer_id) AS f_score, NTILE(5) OVER (ORDER BY amount_sum, customer_id) AS m_score FROM g) "
        "SELECT customer_id, country_iso, txn_date_max, n_txn, amount_sum, avg_amount, spend_running_max, store_id_distinct, refund_count, "
        "avg_gap_days, r_score, f_score, m_score, CONCAT(CAST(r_score AS STRING), CAST(f_score AS STRING), CAST(m_score AS STRING)) AS rfm_code, "
        "PERCENT_RANK() OVER (ORDER BY amount_sum) AS m_pct, DENSE_RANK() OVER (ORDER BY amount_sum DESC) AS value_dense_rank FROM s",
        "group_sql", "Redshift SQL recipe rewritten to Spark SQL (NTILE w/ tie-break, PERCENT_RANK, DENSE_RANK)"),
    out("out_crm_rfm", "rfm_sql", "crm_rfm", "exposed to CAMPAIGN_ANALYTICS"),
])

# ============================================================ 3. CAMPAIGN prep
name = "campaign_prep"
write_spec(name, readme("CAMPAIGN prep, split, control, conversions", [
    ("prep_contacts (Prepare)", "t_contacts, f_contacts"),
    ("split_contacts (Split FILTER)", "f_treated / f_holdout"),
    ("distinct_campaign_treated (Distinct)", "sql_distinct"),
    ("cross_campaign_customers (Join CROSS with calendar)", "cross_cc (pre-filter on rfm)"),
    ("control_anti_join (Join LEFT ANTI)", "anti_ctl"),
    ("prep_conversions (Prepare)", "t_conv"),
], "crm_rfm is the CRM_CORE exposed dataset (cross-project, read as table)."), [
    src_file("src_contacts", "campaign_contacts_raw.csv", "campaign_contacts_raw"),
    src_file("src_conv", "conversions_raw.csv", "conversions_raw"),
    src_file("src_cal", "campaign_calendar.csv", "campaign_calendar (Inline/Editable)"),
    src_table("src_rfm", "crm_rfm", "CRM_CORE.crm_rfm (shared/exposed)"),
    tr("t_cal", "src_cal", ["campaign_id", "CAST(campaign_start AS DATE) AS campaign_start", "CAST(campaign_end AS DATE) AS campaign_end"]),
    out("out_campaign_calendar", "t_cal", "campaign_calendar", "calendar as table for the uplift SQL script"),
    tr("t_contacts", "src_contacts", [
        "contact_id", "UPPER(TRIM(customer_id)) AS customer_id", "UPPER(TRIM(campaign_id)) AS campaign_id",
        "TO_TIMESTAMP(contact_ts, 'yyyy-MM-dd HH:mm:ss') AS contact_ts", "channel",
        "UPPER(TRIM(treatment_flag)) AS treatment_flag"]),
    flt("f_contacts", "t_contacts", "customer_id IS NOT NULL AND customer_id <> ''", "RemoveRowsOnEmpty customer_id"),
    flt("f_treated", "f_contacts", "treatment_flag = 'T'", "Split rule 0 (exclusive, first match)"),
    flt("f_holdout", "f_contacts", "treatment_flag = 'H' AND NOT (treatment_flag = 'T')", "Split rule 1"),
    out("out_contacts_treated", "f_treated", "contacts_treated", "treated contacts"),
    sql("sql_distinct", "SELECT DISTINCT campaign_id, customer_id FROM f_treated", "f_treated", "Distinct keys"),
    out("out_campaign_treated", "sql_distinct", "campaign_treated", "distinct treated customers per campaign"),
    flt("f_rfm", "src_rfm", "country_iso IS NOT NULL", "pre-filter right side of cross join"),
    join("cross_cc", "f_rfm", "t_cal", "cross", "", [
        "left.customer_id", "left.country_iso", "left.m_score", "right.campaign_id"], "CROSS JOIN (campaign x customer)"),
    join("anti_ctl", "cross_cc", "sql_distinct", "left_anti",
         "left.campaign_id = right.campaign_id AND left.customer_id = right.customer_id",
         ["campaign_id", "customer_id", "country_iso", "m_score"], "LEFT ANTI: not treated in campaign"),
    out("out_campaign_control", "anti_ctl", "campaign_control", "control group"),
    tr("t_conv", "src_conv", [
        "order_id", "UPPER(TRIM(customer_id)) AS customer_id",
        "TO_TIMESTAMP(order_ts, 'yyyy-MM-dd HH:mm:ss') AS order_ts",
        "FLOOR(CAST(order_amount AS DOUBLE) * 100 + 0.5) / 100 AS order_amount"], "round to cents (Java Math.round)"),
    out("out_conversions_clean", "t_conv", "conversions_clean", "orders"),
])

# ============================================================ 4/5. Application instances (per country)
def attribution(cc):
    lc = cc.lower()
    name = f"attribution_{lc}"
    return write_spec(name, readme(f"ATTRIBUTION_APP instance country={cc}", [
        ("application instance (country=" + cc + ")", "f_rfm_cc, j_conv, j_touch, j_window, w_last, py_asof"),
        ("Join non-equi (contact <= order <= contact+14d)", "j_window"),
        ("Window last touch + linear credit", "w_last"),
        ("pandas merge_asof nearest earlier contact", "py_asof"),
    ], "Application variable country=" + cc + "; window hardcoded to 14 days (variable resolved at conversion)."), [
        src_table("src_conv", "conversions_clean", "conversions_clean"),
        src_table("src_rfm", "crm_rfm", "crm_rfm"),
        src_table("src_touch", "contacts_treated", "contacts_treated"),
        flt("f_rfm_cc", "src_rfm", f"country_iso = '{cc}'", f"application pre-filter country={cc}"),
        join("j_conv", "src_conv", "f_rfm_cc", "inner", "left.customer_id = right.customer_id",
             ["left.order_id", "left.customer_id", "left.order_ts", "left.order_amount", "right.country_iso"]),
        join("j_touch", "src_touch", "f_rfm_cc", "inner", "left.customer_id = right.customer_id",
             ["left.contact_id", "left.campaign_id", "left.customer_id", "left.contact_ts", "right.country_iso"]),
        join("j_window", "j_conv", "j_touch", "inner",
             "left.customer_id = right.customer_id AND right.contact_ts <= left.order_ts AND left.order_ts <= right.contact_ts + INTERVAL 14 DAYS",
             ["left.order_id", "left.customer_id", "left.country_iso", "left.order_ts", "left.order_amount",
              "right.contact_id", "right.campaign_id", "right.contact_ts",
              "CAST(unix_timestamp(left.order_ts) - unix_timestamp(right.contact_ts) AS BIGINT) AS touch_lag_seconds"],
             "non-equi join (order within 14 days after contact), inclusive"),
        sql("w_last",
            "SELECT order_id, contact_id, campaign_id, customer_id, country_iso, touch_lag_seconds, "
            "COUNT(*) OVER (PARTITION BY order_id) AS n_touches, "
            "CASE WHEN ROW_NUMBER() OVER (PARTITION BY order_id ORDER BY contact_ts DESC, contact_id DESC) = 1 THEN 1 ELSE 0 END AS last_touch_flag, "
            "FLOOR(order_amount / COUNT(*) OVER (PARTITION BY order_id) * 100 + 0.5) / 100 AS linear_credit_eur "
            "FROM j_window", "j_window", "window: last touch (contact_ts desc, contact_id desc), n touches, linear share"),
        py("py_asof",
           "import pandas as pd\n"
           "conv = data[0].select('order_id', 'customer_id', 'order_ts').toPandas()\n"
           "touch = data[1].select('contact_id', 'campaign_id', 'customer_id', 'contact_ts').toPandas()\n"
           "conv = conv.sort_values(['order_ts', 'order_id'], kind='mergesort')\n"
           "touch = touch.sort_values(['contact_ts', 'contact_id'], kind='mergesort')\n"
           "out_pd = pd.merge_asof(conv, touch, left_on='order_ts', right_on='contact_ts', by='customer_id',\n"
           "                       direction='backward', tolerance=pd.Timedelta(days=14))\n"
           "out_pd = out_pd.dropna(subset=['contact_id'])[['order_id', 'customer_id', 'contact_id', 'campaign_id']]\n"
           "result = spark.createDataFrame(out_pd.astype(str))\n",
           ["j_conv", "j_touch"], "pandas merge_asof (nearest earlier contact, tolerance 14d, by customer)"),
        out(f"out_attribution_touch_{lc}", "w_last", f"attribution_touch_{lc}", f"attribution {cc}"),
        out(f"out_asof_last_touch_{lc}", "py_asof", f"asof_last_touch_{lc}", f"merge_asof check {cc}"),
    ])


attribution("DE")
attribution("AT")
