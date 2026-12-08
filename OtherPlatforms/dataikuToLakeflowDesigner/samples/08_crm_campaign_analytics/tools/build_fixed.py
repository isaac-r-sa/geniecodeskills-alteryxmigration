#!/usr/bin/env python3
"""FIXED conversion: same DSS source, but the Designer files are built with the Informatica skill's
v2 generator + templates (tools/v2/: prepare 3.0.0, filter 3.0.0, aggregate 2.0.0 COUNT_DISTINCT,
join 4.0.0 with match_case, unique 1.0.0, transform 3.0.0 select, output 4.0.0). sql is kept only where
no visual operator exists (DSS Window with NTILE/PERCENT_RANK, Top N, RFM scoring, uplift script).
Usage: build_fixed.py <out_dir>   (out_dir = designer/)"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "v2"))
import designer_gen  # noqa: E402  (v2 generator, copied unmodified)

OUT = sys.argv[1]
SPECS = os.path.join(OUT, "specs")
DES = os.path.join(OUT, "designer")
os.makedirs(SPECS, exist_ok=True)
os.makedirs(DES, exist_ok=True)

CAT, SCH = "daphnedemos_catalog", "mig_cx_dku_03"
VOL = f"/Volumes/{CAT}/{SCH}/raw/src"
T = lambda name: f"{CAT}.{SCH}.{name}"   # noqa: E731
_act = [0]


def A(kind, **kw):
    """prepare action (v2 schema: type/id/enabled + kind-specific keys)."""
    _act[0] += 1
    d = {"type": kind, "id": f"a{_act[0]}", "enabled": True}
    d.update(kw)
    return d


def src_file(nid, file, desc, cols):
    """read_files source + Select that drops the _rescued_data column read_files adds (else it leaks into outputs)."""
    raw = {"id": nid + "_raw", "template": "source", "desc": desc, "config": {"file_source": {"path": f"{VOL}/{file}", "header": True}}}
    keep = {"id": nid, "template": "transform", "desc": "drop _rescued_data",
            "config": {"mode": "select", "ordered": cols, "edits": [{"column": c, "checked": True} for c in cols]},
            "inputs": [nid + "_raw"]}
    return [raw, keep]


def src_table(nid, table, desc):
    return {"id": nid, "template": "source", "desc": desc, "config": {"table_source": {"tableName": T(table)}}}


def out(nid, inp, table, desc):
    return {"id": nid, "template": "output", "desc": desc, "config": {"catalog": CAT, "schema": SCH, "table_name": table, "write_mode": "overwrite"}, "inputs": [inp]}


def prep(nid, inp, actions, desc=""):
    return {"id": nid, "template": "prepare", "desc": desc, "config": {"actions": actions}, "inputs": [inp]}


def flt(nid, inp, cond, desc=""):
    return {"id": nid, "template": "filter", "desc": desc, "config": {"condition": cond}, "inputs": [inp]}


def sel(nid, inp, keep, all_cols, desc=""):
    edits = [{"column": c, "checked": c in keep} for c in all_cols]
    return {"id": nid, "template": "transform", "desc": desc,
            "config": {"mode": "select", "ordered": keep, "edits": edits}, "inputs": [inp]}


def join(nid, left, right, how, keys, cond, drop_right=(), desc="", cross=False):
    """join@4: columns[i] = per-input projection (edits: checked False drops a column)."""
    cfg = {"join_type": how, "match_case": True, "cross_join": cross,
           "conditions": [] if cross else [{"left_input": 0, "right_input": 1, "join_keys": keys, "join_conditions": cond}]}
    if drop_right:
        cfg["columns"] = [{"edits": []}, {"edits": [{"column": c, "checked": False} for c in drop_right]}]
    return {"id": nid, "template": "join", "desc": desc, "config": cfg, "inputs": [left, right]}


def agg(nid, inp, keys, aggs, desc=""):
    return {"id": nid, "template": "aggregate", "desc": desc,
            "config": {"group_bys": [{"expr": k} for k in keys],
                       "aggregations": [{"columnExpr": {"type": "column", "expr": c}, "fn": fn, "alias": al} for c, fn, al in aggs]},
            "inputs": [inp]}


def uniq(nid, inp, columns, desc=""):
    return {"id": nid, "template": "unique", "desc": desc,
            "config": {"unique_by_all_columns": False, "columns": columns, "sort_expressions": []}, "inputs": [inp]}


def sql(nid, query, inp, desc=""):
    return {"id": nid, "template": "sql", "desc": desc, "config": {"query": query}, "inputs": inp if isinstance(inp, list) else [inp]}


def py(nid, code, inputs, desc=""):
    return {"id": nid, "template": "python", "desc": desc, "config": {"code": code}, "inputs": inputs}


def write_spec(name, readme, nodes):
    spec = {"name": name, "readme": readme, "nodes": nodes}
    json.dump(spec, open(os.path.join(SPECS, f"{name}.spec.json"), "w"), indent=1, ensure_ascii=False)
    nb = designer_gen.build(spec)
    nbp = os.path.join(DES, f"{name}.designer.ipynb")
    json.dump(nb, open(nbp, "w"), indent=1, ensure_ascii=False)
    visual = sum(1 for n in nodes if n["template"] not in ("sql", "python", "source", "output"))
    print("wrote", nbp, "operators:", len(nodes), "| sql:", sum(n["template"] == "sql" for n in nodes),
          "| python:", sum(n["template"] == "python" for n in nodes), "| visual:", visual)


# ============================================================ 1. CRM_CORE customers
write_spec("crm_core_customers", "# CRM_CORE customers (fixed: v2)\n\nprepare 3.0.0 (one operator for the whole Prepare recipe) -> filter -> sql Top N.", [
    *src_file("src_customers", "crm_customers_raw.csv", "crm_customers_raw", ["row_id", "customer_id", "first_name", "country", "signup_date", "loyalty_tier", "email", "source_system"]),
    prep("prep_customers", "src_customers", [
        A("trim", columns=["customer_id", "first_name", "country", "loyalty_tier"], side="both"),
        A("text_case", columns=["customer_id", "loyalty_tier"], case="upper"),
        A("formula", target="first_name", expression="COALESCE(first_name, '')"),
        A("formula", target="country", expression="CASE WHEN country IS NULL OR country = '' THEN 'XX' ELSE country END"),
        A("formula", target="country_iso", expression=
          "UPPER(CASE LOWER(country) WHEN 'germany' THEN 'DE' WHEN 'deutschland' THEN 'DE' WHEN 'austria' THEN 'AT' WHEN 'österreich' THEN 'AT' ELSE country END)"),
        A("formula", target="signup_date", expression=
          "COALESCE(CAST(TRY_TO_TIMESTAMP(signup_date, 'yyyy-MM-dd') AS DATE), CAST(TRY_TO_TIMESTAMP(signup_date, 'dd.MM.yyyy') AS DATE))"),
        A("formula", target="loyalty_tier", expression="CASE WHEN loyalty_tier IS NULL OR loyalty_tier = '' THEN 'STANDARD' ELSE loyalty_tier END"),
        A("formula", target="tier_rank", expression=
          "CASE WHEN loyalty_tier = 'PLATINUM' THEN 4 WHEN loyalty_tier = 'GOLD' THEN 3 WHEN loyalty_tier = 'SILVER' THEN 2 ELSE 1 END"),
        A("formula", target="display_name", expression="CASE WHEN first_name = '' THEN 'Guest' ELSE first_name END || ' - ' || customer_id"),
        A("formula", target="tenure_days", expression="DATEDIFF(DATE'2026-11-30', signup_date)"),
        A("formula", target="signup_year", expression="YEAR(signup_date)"),
    ], "Prepare recipe: ordered actions, each formula sees earlier targets"),
    flt("f_key", "prep_customers", "customer_id IS NOT NULL AND customer_id <> ''", "RemoveRowsOnEmpty"),
    sql("topn_customer_latest",
        "SELECT row_id, customer_id, first_name, country_iso, signup_date, loyalty_tier, tier_rank, display_name, tenure_days, signup_year "
        "FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY signup_date DESC NULLS LAST, row_id DESC) AS rn FROM f_key) WHERE rn = 1",
        "f_key", "Top N: no visual operator in v2 -> sql (kept)"),
    out("out_crm_customers_dedup", "topn_customer_latest", "crm_customers_dedup", "managed output"),
])

# ============================================================ 2. CRM_CORE RFM
write_spec("crm_core_rfm", "# CRM_CORE RFM (fixed: v2)\n\nprepare+filter for txn Prepare; join@4 (match_case true); aggregate@2 COUNT_DISTINCT; sql for window and NTILE.", [
    *src_file("src_txn", "crm_transactions_raw.csv", "crm_transactions_raw", ["txn_id", "customer_id", "txn_date", "store_id", "amount_eur", "channel"]),
    prep("prep_txn", "src_txn", [
        A("trim", columns=["customer_id", "store_id", "channel"], side="both"),
        A("text_case", columns=["customer_id", "store_id", "channel"], case="upper"),
        A("formula", target="channel", expression="CASE WHEN channel IS NULL OR channel = '' THEN 'UNKNOWN' ELSE channel END"),
        A("formula", target="is_refund", expression="CASE WHEN CAST(amount_eur AS DOUBLE) < 0 THEN 1 ELSE 0 END"),
        A("formula", target="txn_date", expression=
          "COALESCE(CAST(TRY_TO_TIMESTAMP(txn_date, 'yyyy-MM-dd') AS DATE), CAST(TRY_TO_TIMESTAMP(txn_date, 'dd.MM.yyyy') AS DATE))"),
        A("formula", target="amount_eur", expression="FLOOR(CAST(amount_eur AS DOUBLE) * 100 + 0.5) / 100"),
    ], "Prepare: all 6 steps in one operator, ordered"),
    flt("f_txn", "prep_txn", "customer_id IS NOT NULL AND customer_id <> '' AND txn_date IS NOT NULL", "RemoveRowsOnEmpty x2"),
    src_table("src_dedup", "crm_customers_dedup", "crm_customers_dedup"),
    join("join_txn", "f_txn", "src_dedup", "left", [{"left": "customer_id", "right": "customer_id"}], "",
         drop_right=["customer_id"], desc="LEFT join, match_case true, right key dropped"),
    prep("tenure", "join_txn", [A("formula", target="tenure_at_txn", expression="DATEDIFF(txn_date, signup_date)")],
         "computed column referencing unselected signup_date (kept in the join output)"),
    sql("window_sql",
        "SELECT txn_id, customer_id, txn_date, store_id, amount_eur, channel, is_refund, country_iso, tier_rank, tenure_at_txn, "
        "ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY txn_date, txn_id) AS row_number, "
        "SUM(amount_eur) OVER (PARTITION BY customer_id ORDER BY txn_date, txn_id ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS amount_eur_running, "
        "DATEDIFF(txn_date, LAG(txn_date, 1) OVER (PARTITION BY customer_id ORDER BY txn_date, txn_id)) AS txn_date_lagdiff1 "
        "FROM tenure", "tenure", "no visual Window operator in v2 -> sql"),
    agg("group_rfm", "window_sql", ["customer_id", "country_iso"], [
        ("txn_date", "MAX", "txn_date_max"), ("txn_id", "COUNT", "count"), ("amount_eur", "SUM", "amount_eur_sum"),
        ("amount_eur", "AVG", "amount_eur_avg"), ("amount_eur_running", "MAX", "amount_eur_running_max"),
        ("store_id", "COUNT_DISTINCT", "store_id_distinct"), ("is_refund", "SUM", "is_refund_sum"),
        ("txn_date_lagdiff1", "AVG", "txn_date_lagdiff1_avg")], "aggregate 2.0.0: COUNT_DISTINCT visual (was sql in baseline)"),
    sql("rfm_sql",
        "WITH g AS (SELECT customer_id, country_iso, txn_date_max, `count` AS n_txn, ROUND(amount_eur_sum, 2) AS amount_sum, "
        "amount_eur_avg AS avg_amount, amount_eur_running_max AS spend_running_max, store_id_distinct, is_refund_sum AS refund_count, "
        "txn_date_lagdiff1_avg AS avg_gap_days FROM group_rfm), "
        "s AS (SELECT *, NTILE(5) OVER (ORDER BY txn_date_max, customer_id) AS r_score, "
        "NTILE(5) OVER (ORDER BY n_txn, customer_id) AS f_score, NTILE(5) OVER (ORDER BY amount_sum, customer_id) AS m_score FROM g) "
        "SELECT customer_id, country_iso, txn_date_max, n_txn, amount_sum, avg_amount, spend_running_max, store_id_distinct, refund_count, "
        "avg_gap_days, r_score, f_score, m_score, CONCAT(CAST(r_score AS STRING), CAST(f_score AS STRING), CAST(m_score AS STRING)) AS rfm_code, "
        "PERCENT_RANK() OVER (ORDER BY amount_sum) AS m_pct, DENSE_RANK() OVER (ORDER BY amount_sum DESC) AS value_dense_rank FROM s",
        "group_rfm", "NTILE/PERCENT_RANK: no visual operator -> sql (kept)"),
    out("out_crm_rfm", "rfm_sql", "crm_rfm", "exposed to CAMPAIGN_ANALYTICS"),
])

# ============================================================ 3. CAMPAIGN prep
write_spec("campaign_prep", "# CAMPAIGN prep (fixed: v2)\n\nprepare+filter+filter split; transform select + unique for Distinct; join@4 cross_join and left_anti.", [
    *src_file("src_contacts", "campaign_contacts_raw.csv", "campaign_contacts_raw", ["contact_id", "campaign_id", "customer_id", "contact_ts", "channel", "treatment_flag"]),
    *src_file("src_conv", "conversions_raw.csv", "conversions_raw", ["order_id", "customer_id", "order_ts", "order_amount"]),
    *src_file("src_cal", "campaign_calendar.csv", "campaign_calendar", ["campaign_id", "campaign_start", "campaign_end"]),
    src_table("src_rfm", "crm_rfm", "CRM_CORE.crm_rfm (exposed)"),
    prep("t_cal", "src_cal", [A("formula", target="campaign_start", expression="CAST(campaign_start AS DATE)"),
                              A("formula", target="campaign_end", expression="CAST(campaign_end AS DATE)")]),
    out("out_campaign_calendar", "t_cal", "campaign_calendar", "calendar table"),
    prep("t_contacts", "src_contacts", [
        A("trim", columns=["customer_id", "campaign_id", "treatment_flag"], side="both"),
        A("text_case", columns=["customer_id", "campaign_id", "treatment_flag"], case="upper"),
        A("formula", target="contact_ts", expression="TO_TIMESTAMP(contact_ts, 'yyyy-MM-dd HH:mm:ss')"),
    ], "Prepare contacts"),
    flt("f_contacts", "t_contacts", "customer_id IS NOT NULL AND customer_id <> ''", "RemoveRowsOnEmpty"),
    flt("f_treated", "f_contacts", "treatment_flag = 'T'", "Split rule 0"),
    flt("f_holdout", "f_contacts", "treatment_flag = 'H' AND NOT (treatment_flag = 'T')", "Split rule 1"),
    out("out_contacts_treated", "f_treated", "contacts_treated", "treated contacts"),
    sel("sel_keys", "f_treated", ["campaign_id", "customer_id"], ["contact_id", "campaign_id", "customer_id", "contact_ts", "channel", "treatment_flag"], "Distinct: keep keys"),
    uniq("uniq_treated", "sel_keys", ["campaign_id", "customer_id"], "unique 1.0.0 (distinct keys)"),
    out("out_campaign_treated", "uniq_treated", "campaign_treated", "distinct treated"),
    flt("f_rfm", "src_rfm", "country_iso IS NOT NULL", "pre-filter right side"),
    join("cross_cc", "f_rfm", "t_cal", "inner", [], "", cross=True, desc="cross_join true (join_type stays inner)"),
    join("anti_ctl", "cross_cc", "uniq_treated", "left_anti",
         [{"left": "customer_id", "right": "customer_id"}], "t0.campaign_id = t1.campaign_id",
         drop_right=["campaign_id", "customer_id"], desc="left_anti via join@4 (right columns must be unchecked or projection fails)"),
    sel("sel_control", "anti_ctl", ["campaign_id", "customer_id", "country_iso", "m_score"],
        ["campaign_id", "customer_id", "country_iso", "m_score", "txn_date_max", "n_txn", "amount_sum", "avg_amount", "spend_running_max",
         "store_id_distinct", "refund_count", "avg_gap_days", "r_score", "f_score", "rfm_code", "m_pct", "value_dense_rank"],
        "join@4 keeps all left columns (v1 join expressions did not); select the 4 contract columns"),
    out("out_campaign_control", "sel_control", "campaign_control", "control group"),
    prep("t_conv", "src_conv", [
        A("trim", columns=["customer_id"], side="both"),
        A("text_case", columns=["customer_id"], case="upper"),
        A("formula", target="order_ts", expression="TO_TIMESTAMP(order_ts, 'yyyy-MM-dd HH:mm:ss')"),
        A("formula", target="order_amount", expression="FLOOR(CAST(order_amount AS DOUBLE) * 100 + 0.5) / 100"),
    ], "Prepare conversions"),
    out("out_conversions_clean", "t_conv", "conversions_clean", "orders"),
])


# ============================================================ 4/5. Application instances
def attribution(cc):
    lc = cc.lower()
    nodes = [
        src_table("src_conv", "conversions_clean", "conversions_clean"),
        src_table("src_rfm", "crm_rfm", "crm_rfm"),
        src_table("src_touch", "contacts_treated", "contacts_treated"),
        flt("f_rfm_cc", "src_rfm", f"country_iso = '{cc}'", f"application pre-filter country={cc}"),
        join("j_conv", "src_conv", "f_rfm_cc", "inner", [{"left": "customer_id", "right": "customer_id"}], "",
             drop_right=["customer_id"], desc="join_conv_rfm"),
        join("j_touch", "src_touch", "f_rfm_cc", "inner", [{"left": "customer_id", "right": "customer_id"}], "",
             drop_right=["customer_id"], desc="touches for country"),
        join("j_window", "j_conv", "j_touch", "inner", [{"left": "customer_id", "right": "customer_id"}],
             "t1.contact_ts <= t0.order_ts AND t0.order_ts <= t1.contact_ts + INTERVAL 14 DAYS",
             drop_right=["country_iso"], desc="non-equi: contact <= order <= contact + 14d (t0 = conv, t1 = touch)"),
        prep("touch_lag", "j_window", [A("formula", target="touch_lag_seconds",
             expression="CAST(unix_timestamp(order_ts) - unix_timestamp(contact_ts) AS BIGINT)")]),
        sql("w_last",
            "SELECT order_id, contact_id, campaign_id, customer_id, country_iso, touch_lag_seconds, "
            "COUNT(*) OVER (PARTITION BY order_id) AS n_touches, "
            "CASE WHEN ROW_NUMBER() OVER (PARTITION BY order_id ORDER BY contact_ts DESC, contact_id DESC) = 1 THEN 1 ELSE 0 END AS last_touch_flag, "
            "FLOOR(order_amount / COUNT(*) OVER (PARTITION BY order_id) * 100 + 0.5) / 100 AS linear_credit_eur "
            "FROM touch_lag", "touch_lag", "window: no visual operator -> sql (kept)"),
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
           ["j_conv", "j_touch"], "pandas merge_asof (no visual equivalent): kept as python"),
        out(f"out_attribution_touch_{lc}", "w_last", f"attribution_touch_{lc}", f"attribution {cc}"),
        out(f"out_asof_last_touch_{lc}", "py_asof", f"asof_last_touch_{lc}", f"merge_asof check {cc}"),
    ]
    write_spec(f"attribution_{lc}", f"# ATTRIBUTION_APP country={cc} (fixed: v2)\n\njoin@4 with match_case; non-equi via t0/t1 qualifiers; sql window; python merge_asof.", nodes)


attribution("DE")
attribution("AT")
