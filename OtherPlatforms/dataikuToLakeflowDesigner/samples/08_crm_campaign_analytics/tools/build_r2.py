#!/usr/bin/env python3
"""Round-2 Designer files.
  mode=baseline : skill as it is (v1 generator, v1 templates; no env_config, no parameterised app)
  mode=fixed    : v2 generator (tools/v2), env_config via python, one parameterised application file.
Usage: build_r2.py <baseline|fixed> <out_dir>
Writes <out_dir>/specs/*.spec.json and <out_dir>/*.designer.ipynb. Outputs live in schema mig_cx_dku_03."""
import importlib.util, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
MODE, OUT = sys.argv[1], sys.argv[2]
SPECS = os.path.join(OUT, "specs")
os.makedirs(SPECS, exist_ok=True)


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gen = load("gen_v1", os.path.join(HERE, "designer_gen.py")) if MODE == "baseline" else \
    load("gen_v2", os.path.join(HERE, "v2", "designer_gen.py"))

CAT, SCH = "daphnedemos_catalog", "mig_cx_dku_03"
VOL = f"/Volumes/{CAT}/{SCH}/raw/src"
T = lambda n: f"{CAT}.{SCH}.{n}"  # noqa: E731
_a = [0]


def A(kind, **kw):
    _a[0] += 1
    d = {"type": kind, "id": f"a{_a[0]}", "enabled": True}
    d.update(kw)
    return d


def src_csv(nid, file, cols):
    raw = {"id": nid + "_raw", "template": "source", "config": {"file_source": {"path": f"{VOL}/{file}", "header": True}}}
    if MODE == "baseline":        # raw only; v1 explicit transform (t_clean) drops _rescued_data implicitly
        return [raw]
    keep = {"id": nid, "template": "transform", "config": {"mode": "select", "ordered": cols,
                                                           "edits": [{"column": c, "checked": True} for c in cols]},
            "inputs": [nid + "_raw"]}
    return [raw, keep]


def src_tbl(nid, table):
    return {"id": nid, "template": "source", "config": {"table_source": {"tableName": T(table)}}}


def out(nid, inp, table):
    return {"id": nid, "template": "output", "config": {"catalog": CAT, "schema": SCH, "table_name": table}, "inputs": [inp]}


def tr(nid, inp, exprs):
    return {"id": nid, "template": "transform", "config": {"expressions": exprs}, "inputs": [inp]}


def flt(nid, inp, cond):
    return {"id": nid, "template": "filter", "config": {"condition": cond}, "inputs": [inp]}


def sql(nid, query, inputs):
    return {"id": nid, "template": "sql", "config": {"query": query}, "inputs": inputs if isinstance(inputs, list) else [inputs]}


def write_spec(name, nodes):
    spec = {"name": name, "readme": f"# {name} ({MODE})", "nodes": nodes}
    json.dump(spec, open(os.path.join(SPECS, f"{name}.spec.json"), "w"), indent=1, ensure_ascii=False)
    nb = gen.build(spec)
    json.dump(nb, open(os.path.join(OUT, f"{name}.designer.ipynb"), "w"), indent=1, ensure_ascii=False)
    print("wrote", name, "ops", len(nodes), "sql", sum(n["template"] == "sql" for n in nodes))


CONTACT_COLS = ["contact_id", "campaign_id", "customer_id", "contact_ts", "channel", "treatment_flag"]
CLEAN_EXPRS = ["contact_id", "UPPER(TRIM(customer_id)) AS customer_id", "UPPER(TRIM(campaign_id)) AS campaign_id",
               "TO_TIMESTAMP(contact_ts, 'yyyy-MM-dd HH:mm:ss') AS contact_ts", "UPPER(TRIM(channel)) AS channel",
               "UPPER(TRIM(treatment_flag)) AS treatment_flag"]

# ============================================================ r2_prep: clean, stack, split, topn ties, samples
if MODE == "baseline":
    clean = [tr("t_clean", "src_contacts_raw", CLEAN_EXPRS)]
    stack_inputs = {"t_t": None, "t_h": None}
    st = [
        flt("f_t", "f_clean", "treatment_flag = 'T'"),
        tr("t_t", "f_t", CONTACT_COLS + ["'treated' AS origin_dataset"]),
        flt("f_h", "f_clean", "treatment_flag = 'H'"),
        # holdout branch columns are reordered (customer_id before campaign_id): v1 combine unions BY POSITION
        tr("t_h", "f_h", ["contact_id", "customer_id", "campaign_id", "contact_ts", "channel", "treatment_flag", "'holdout' AS origin_dataset"]),
        {"id": "stack", "template": "combine", "config": {"operator": "UNION", "quantifier": "ALL"}, "inputs": ["t_t", "t_h"]},
        out("out_stacked", "stack", "r2_contacts_stacked"),
    ]
    topn = sql("topn_ties", "SELECT contact_id, campaign_id, channel, rnk FROM (SELECT contact_id, campaign_id, channel, "
               "ROW_NUMBER() OVER (PARTITION BY campaign_id ORDER BY channel ASC) AS rnk FROM f_clean) WHERE rnk <= 1", "f_clean")
else:
    clean = [A_ for A_ in [
        {"id": "prep_clean", "template": "prepare", "config": {"actions": [
            A("trim", columns=["customer_id", "campaign_id", "channel", "treatment_flag"], side="both"),
            A("text_case", columns=["customer_id", "campaign_id", "channel", "treatment_flag"], case="upper"),
            A("formula", target="contact_ts", expression="TO_TIMESTAMP(contact_ts, 'yyyy-MM-dd HH:mm:ss')")]},
         "inputs": ["src_contacts"]}]]
    st = [
        flt("f_t", "f_clean", "treatment_flag = 'T'"),
        {"id": "t_t", "template": "prepare", "config": {"actions": [A("formula", target="origin_dataset", expression="'treated'")]}, "inputs": ["f_t"]},
        flt("f_h", "f_clean", "treatment_flag = 'H'"),
        {"id": "t_h", "template": "prepare", "config": {"actions": [A("formula", target="origin_dataset", expression="'holdout'")]}, "inputs": ["f_h"]},
        {"id": "stack", "template": "combine", "config": {"operator": "UNION", "quantifier": "ALL", "union_by_name": True},
         "inputs": ["t_t", "t_h"]},
        out("out_stacked", "stack", "r2_contacts_stacked"),
    ]
    topn = sql("topn_ties", "SELECT contact_id, campaign_id, channel, rnk FROM (SELECT contact_id, campaign_id, channel, "
               "RANK() OVER (PARTITION BY campaign_id ORDER BY channel ASC) AS rnk FROM f_clean) WHERE rnk <= 1", "f_clean")

nodes = []
if MODE == "baseline":
    nodes += src_csv("src_contacts", "campaign_contacts_raw.csv", CONTACT_COLS)
else:
    nodes += src_csv("src_contacts", "campaign_contacts_raw.csv", CONTACT_COLS)
nodes += clean + [
    flt("f_clean", "t_clean" if MODE == "baseline" else "prep_clean", "customer_id IS NOT NULL AND customer_id <> ''"),
    out("out_clean", "f_clean", "r2_contacts_clean"),
] + st + [
    flt("f_r0", "f_clean", "treatment_flag = 'T' AND channel = 'SMS'"),
    flt("f_r1", "f_clean", "treatment_flag = 'T' AND NOT (channel = 'SMS')"),
    flt("f_r2", "f_clean", "channel = 'SMS' AND NOT (treatment_flag = 'T')"),
    out("out_r0", "f_r0", "r2_split_r0"), out("out_r1", "f_r1", "r2_split_r1"), out("out_r2", "f_r2", "r2_split_r2"),
    topn, out("out_topn", "topn_ties", "r2_topn_ties"),
    sql("sample_first", "SELECT contact_id, campaign_id, customer_id FROM f_clean ORDER BY contact_id LIMIT 300", "f_clean"),
    out("out_sample_first", "sample_first", "r2_sample_first"),
    sql("sample_hash", "SELECT contact_id, campaign_id, customer_id FROM f_clean WHERE pmod(crc32(contact_id), 10) = 0", "f_clean"),
    out("out_sample_hash", "sample_hash", "r2_sample_hash"),
]
write_spec("r2_prep", nodes)

# ============================================================ r2_enrich: join5, pivot, fold, group, dates
en = []
if MODE == "baseline":
    en += [src_tbl("src_clean", "r2_contacts_clean"), src_tbl("src_dedup", "crm_customers_dedup"), src_tbl("src_rfm", "crm_rfm"),
           src_tbl("src_cal", "campaign_calendar"), src_tbl("src_treated", "campaign_treated"),
           {"id": "j1", "template": "join", "config": {"join_type": "left", "join_conditions": "left.customer_id = right.customer_id",
            "expressions": ["left.contact_id", "left.campaign_id", "left.customer_id", "left.contact_ts", "left.channel",
                            "left.treatment_flag", "right.country_iso", "right.signup_date"]}, "inputs": ["src_clean", "src_dedup"]},
           {"id": "j2", "template": "join", "config": {"join_type": "left", "join_conditions": "left.customer_id = right.customer_id",
            "expressions": ["left.contact_id", "left.campaign_id", "left.customer_id", "left.contact_ts", "left.channel",
                            "left.treatment_flag", "left.country_iso", "left.signup_date", "right.m_score", "right.r_score"]},
            "inputs": ["j1", "src_rfm"]},
           {"id": "j3", "template": "join", "config": {"join_type": "inner", "join_conditions": "left.campaign_id = right.campaign_id",
            "expressions": ["left.contact_id", "left.campaign_id", "left.customer_id", "left.contact_ts", "left.channel",
                            "left.treatment_flag", "left.country_iso", "left.signup_date", "left.m_score", "left.r_score", "right.campaign_start"]},
            "inputs": ["j2", "src_cal"]},
           {"id": "j4", "template": "join", "config": {"join_type": "left",
            "join_conditions": "left.campaign_id = right.campaign_id AND left.customer_id = right.customer_id",
            "expressions": ["left.contact_id", "left.campaign_id", "left.customer_id", "left.country_iso", "left.m_score",
                            "DATEDIFF(CAST(left.contact_ts AS DATE), left.campaign_start) AS days_since_start",
                            "DATEDIFF(CAST(left.contact_ts AS DATE), left.signup_date) AS tenure_at_contact",
                            "CONCAT_WS('-', CONCAT('M', left.m_score), CONCAT('R', left.r_score)) AS seg_label",
                            "CASE WHEN right.customer_id IS NULL THEN 0 ELSE 1 END AS in_treated"]},
            "inputs": ["j3", "src_treated"]},
           out("out_enriched", "j4", "r2_contact_enriched"),
           # pivot: dynamic values NOT available in v1; static top-2 (SMS, EMAIL) chosen at conversion time
           tr("p_sel", "src_clean", ["campaign_id", "channel", "contact_id"]),
           {"id": "p_piv", "template": "pivot", "config": {"mode": "pivot", "pivot_column": "channel", "value_column": "contact_id", "agg_fn": "COUNT"},
            "inputs": ["p_sel"]},
           tr("p_out", "p_piv", ["campaign_id", "SMS AS SMS_cnt", "EMAIL AS EMAIL_cnt"]),
           out("out_pivot", "p_out", "r2_channel_pivot"),
           ]
    write_spec("r2_enrich", en)
    misc = [src_tbl("src_uplift", "campaign_uplift"), flt("f_seg0", "src_uplift", "segment = 0"),
           {"id": "fold", "template": "pivot", "config": {"mode": "unpivot", "unpivot_columns": [{"expr": c} for c in
            ["treated_rate_pct", "control_rate_pct", "uplift_pp"]], "key_column_name": "metric_name", "value_column_name": "metric_value"},
            "inputs": ["f_seg0"]},
           out("out_fold", "fold", "r2_uplift_long"),
           src_tbl("src_conv", "conversions_clean"),
           sql("grp_orders", "SELECT customer_id, COUNT(*) AS n_orders, MIN_BY(order_amount, STRUCT(order_ts, order_id)) AS first_amount, "
               "MAX_BY(order_id, STRUCT(order_ts, order_id)) AS last_order_id, ARRAY_JOIN(COLLECT_LIST(order_id), ',') AS order_ids "
               "FROM src_conv GROUP BY customer_id", "src_conv"),
           out("out_orders", "grp_orders", "r2_customer_orders"),
           src_tbl("src_dedup2", "crm_customers_dedup"),
           tr("dates", "src_dedup2", ["customer_id", "signup_date", "DATE_ADD(signup_date, 30) AS trial_end",
                                      "DATE_TRUNC('MONTH', signup_date) AS signup_month"]),
           out("out_dates", "dates", "r2_date_funcs")]
    fold_ids = {"src_uplift", "f_seg0", "fold", "out_fold"}
    write_spec("r2_fold", [n for n in misc if n["id"] in fold_ids])
    write_spec("r2_misc", [n for n in misc if n["id"] not in fold_ids])
else:
    en += [src_tbl("src_clean", "r2_contacts_clean"), src_tbl("src_dedup", "crm_customers_dedup"), src_tbl("src_rfm", "crm_rfm"),
           src_tbl("src_cal", "campaign_calendar"), src_tbl("src_treated", "campaign_treated"),
           {"id": "j1", "template": "join", "config": {"join_type": "left", "match_case": True,
            "conditions": [{"left_input": 0, "right_input": 1, "join_keys": [{"left": "customer_id", "right": "customer_id"}], "join_conditions": ""}],
            "columns": [{"edits": []}, {"edits": [{"column": "customer_id", "checked": False}]}]}, "inputs": ["src_clean", "src_dedup"]},
           {"id": "j2", "template": "join", "config": {"join_type": "left", "match_case": True,
            "conditions": [{"left_input": 0, "right_input": 1, "join_keys": [{"left": "customer_id", "right": "customer_id"}], "join_conditions": ""}],
            "columns": [{"edits": []}, {"edits": [{"column": "customer_id", "checked": False}]}]}, "inputs": ["j1", "src_rfm"]},
           {"id": "j3", "template": "join", "config": {"join_type": "inner", "match_case": True,
            "conditions": [{"left_input": 0, "right_input": 1, "join_keys": [{"left": "campaign_id", "right": "campaign_id"}], "join_conditions": ""}],
            "columns": [{"edits": []}, {"edits": [{"column": "campaign_id", "checked": False}]}]}, "inputs": ["j2", "src_cal"]},
           {"id": "j4", "template": "join", "config": {"join_type": "left", "match_case": True,
            "conditions": [{"left_input": 0, "right_input": 1, "join_keys": [{"left": "campaign_id", "right": "campaign_id"}, {"left": "customer_id", "right": "customer_id"}], "join_conditions": ""}],
            "columns": [{"edits": []}, {"edits": [{"column": "campaign_id", "checked": False}]}]}, "inputs": ["j3", "src_treated"]},
           {"id": "enrich_calc", "template": "prepare", "config": {"actions": [
               A("formula", target="days_since_start", expression="DATEDIFF(CAST(contact_ts AS DATE), campaign_start)"),
               A("formula", target="tenure_at_contact", expression="DATEDIFF(CAST(contact_ts AS DATE), signup_date)"),
               A("formula", target="seg_label", expression="CONCAT_WS('-', CONCAT('M', m_score), CONCAT('R', r_score))"),
               A("formula", target="in_treated", expression="CASE WHEN right_customer_id IS NULL THEN 0 ELSE 1 END")]}, "inputs": ["j4"]},
           tr("enrich_sel", "enrich_calc", ["contact_id", "campaign_id", "customer_id", "country_iso", "m_score", "days_since_start",
                                            "tenure_at_contact", "seg_label", "in_treated"]),
           out("out_enriched", "enrich_sel", "r2_contact_enriched"),
           {"id": "pivot_dyn", "template": "python", "config": {"code":
               "from pyspark.sql import functions as F\n"
               "df = data[0]\n"
               "top = [r.channel for r in df.groupBy('channel').count().orderBy(F.desc('count'), F.asc('channel')).limit(2).collect()]\n"
               "g = df.withColumn('grp', F.when(F.col('channel').isin(top), F.col('channel')).otherwise(F.lit('OTHER')))\n"
               "piv = g.groupBy('campaign_id').pivot('grp', top + ['OTHER']).agg(F.count('contact_id'))\n"
               "result = piv.select('campaign_id', *[F.col(c).alias(c + '_cnt') for c in top], F.col('OTHER').alias('other_cnt'))\n"},
            "inputs": ["src_clean"]},
           out("out_pivot", "pivot_dyn", "r2_channel_pivot"),
           src_tbl("src_uplift", "campaign_uplift"),
           flt("f_seg0", "src_uplift", "segment = 0"),
           sql("fold", "SELECT campaign_id, stack(3, 'treated_rate_pct', CAST(treated_rate_pct AS DOUBLE), 'control_rate_pct', CAST(control_rate_pct AS DOUBLE), "
               "'uplift_pp', CAST(uplift_pp AS DOUBLE)) AS (metric_name, metric_value) FROM f_seg0", "f_seg0"),
           out("out_fold", "fold", "r2_uplift_long"),
           src_tbl("src_conv", "conversions_clean"),
           sql("grp_orders", "SELECT customer_id, COUNT(*) AS n_orders, MIN_BY(order_amount, STRUCT(order_ts, order_id)) AS first_amount, "
               "MAX_BY(order_id, STRUCT(order_ts, order_id)) AS last_order_id, "
               "ARRAY_JOIN(TRANSFORM(SORT_ARRAY(COLLECT_LIST(STRUCT(order_ts, order_id))), x -> x.order_id), ',') AS order_ids "
               "FROM src_conv GROUP BY customer_id", "src_conv"),
           out("out_orders", "grp_orders", "r2_customer_orders"),
           src_tbl("src_dedup2", "crm_customers_dedup"),
           {"id": "dates", "template": "prepare", "config": {"actions": [
               A("formula", target="trial_end", expression="DATE_ADD(signup_date, 30)"),
               A("formula", target="signup_month", expression="TRUNC(signup_date, 'MM')")]}, "inputs": ["src_dedup2"]},
           tr("dates_sel", "dates", ["customer_id", "signup_date", "trial_end", "signup_month"]),
           out("out_dates", "dates_sel", "r2_date_funcs")]
    misc_ids = {"src_uplift", "f_seg0", "fold", "out_fold", "src_conv", "grp_orders", "out_orders", "src_dedup2", "dates",
                "dates_sel", "out_dates"}
    write_spec("r2_enrich", [n for n in en if n["id"] not in misc_ids])
    fold_ids = {"src_uplift", "f_seg0", "fold", "out_fold"}
    write_spec("r2_fold", [n for n in en if n["id"] in fold_ids])
    write_spec("r2_misc", [n for n in en if n["id"] in misc_ids and n["id"] not in fold_ids])

# ============================================================ r2_attr: ONE parameterised file (fixed only)
if MODE == "fixed":
    env_code = (
        "standard = {'attribution_window_days': 10, 'as_of_date': '2026-11-30'}\n"
        "local = {'attribution_window_days': 14}          # LOCAL override wins over standard\n"
        "cfg = dict(standard, **local)\n"
        "country = dbutils.widgets.get('country')           # job base_parameter: one file, many instances\n"
        "result = spark.createDataFrame([(int(cfg['attribution_window_days']), cfg['as_of_date'], country)],\n"
        "                               'window_days int, as_of string, country string')\n")
    write_spec("r2_attr", [
        src_tbl("src_conv", "conversions_clean"), src_tbl("src_rfm", "crm_rfm"), src_tbl("src_touch", "contacts_treated"),
        {"id": "env_cfg", "template": "python", "config": {"code": env_code}, "inputs": []},
        sql("rfm_cc", "SELECT r.* FROM src_rfm r CROSS JOIN env_cfg e WHERE r.country_iso = e.country", ["src_rfm", "env_cfg"]),
        sql("touch_cc", "SELECT t.*, e.window_days FROM src_touch t JOIN rfm_cc r ON t.customer_id = r.customer_id "
            "CROSS JOIN env_cfg e", ["src_touch", "rfm_cc", "env_cfg"]),
        {"id": "j_conv", "template": "join", "config": {"join_type": "inner", "match_case": True,
            "conditions": [{"left_input": 0, "right_input": 1, "join_keys": [{"left": "customer_id", "right": "customer_id"}], "join_conditions": ""}],
            "columns": [{"edits": []}, {"edits": [{"column": "customer_id", "checked": False}]}]}, "inputs": ["src_conv", "rfm_cc"]},
        {"id": "j_window", "template": "join", "config": {"join_type": "inner", "match_case": True,
            "conditions": [{"left_input": 0, "right_input": 1, "join_keys": [{"left": "customer_id", "right": "customer_id"}],
                            "join_conditions": "t1.contact_ts <= t0.order_ts AND t0.order_ts <= t1.contact_ts + make_interval(0, 0, 0, t1.window_days)"}]},
         "inputs": ["j_conv", "touch_cc"]},
        {"id": "touch_lag", "template": "prepare", "config": {"actions": [
            A("formula", target="touch_lag_seconds", expression="CAST(unix_timestamp(order_ts) - unix_timestamp(contact_ts) AS BIGINT)")]},
         "inputs": ["j_window"]},
        sql("w_last", "SELECT order_id, contact_id, campaign_id, customer_id, country_iso, touch_lag_seconds, "
            "COUNT(*) OVER (PARTITION BY order_id) AS n_touches, "
            "CASE WHEN ROW_NUMBER() OVER (PARTITION BY order_id ORDER BY contact_ts DESC, contact_id DESC) = 1 THEN 1 ELSE 0 END AS last_touch_flag, "
            "FLOOR(order_amount / COUNT(*) OVER (PARTITION BY order_id) * 100 + 0.5) / 100 AS linear_credit_eur FROM touch_lag", "touch_lag"),
        {"id": "write_out", "template": "python", "config": {"code":
            "country = dbutils.widgets.get('country').lower()\n"
            "data[0].write.mode('overwrite').saveAsTable(f'daphnedemos_catalog.mig_cx_dku_03.r2_attribution_touch_{country}')\n"
            "result = data[0]\n"}, "inputs": ["w_last"]},
    ])
