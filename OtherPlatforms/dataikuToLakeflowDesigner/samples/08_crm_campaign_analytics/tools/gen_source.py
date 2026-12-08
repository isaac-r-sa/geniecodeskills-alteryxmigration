#!/usr/bin/env python3
"""Writes the unzipped Dataiku DSS project exports (CRM_CORE, CAMPAIGN_ANALYTICS incl. the
ATTRIBUTION_APP application) under <out>/. Payload formats follow the DSS export layout as seen in
dataikuToLakeflowDesigner/samples/05 (params.json, variables.json, datasets/*.json, recipes/*.json +
*.shaker/*.join/*.window/*.grouping/*.topn/*.distinct/*.split/*.sql/*.py, scenarios/*.json).
This is a hand-modelled export (no DSS instance was available), see LEARNINGS.md 'source fidelity'.
Usage: gen_source.py <out_dir>"""
import json, os, sys

OUT = sys.argv[1]


def w(path, obj):
    p = os.path.join(OUT, path)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        if isinstance(obj, str):
            f.write(obj)
        else:
            json.dump(obj, f, indent=2, ensure_ascii=False)


def cols(*names_types):
    return {"columns": [{"name": n, "type": t} for n, t in names_types], "userModified": False}


def ds(proj, name, typ, managed, params, schema, tags=()):
    w(f"{proj}/datasets/{name}.json", {"type": typ, "managed": managed, "formatType": None, "params": params,
                                      "schema": schema, "tags": list(tags)})


def recipe(proj, name, rtype, inputs, outputs, params=None, extra=None):
    body = {"type": rtype, "neverRecomputeExistingPartitions": False,
            "inputs": {"main": {"items": [{"ref": i, "deps": []} for i in inputs]}},
            "outputs": {"main": {"items": [{"ref": o, "deps": []} for o in outputs]}},
            "params": params or {}, "customMeta": {"kv": {}}, "versionTag": {"versionNumber": 2}}
    if extra:
        body.update(extra)
    w(f"{proj}/recipes/{name}.json", body)


def payload(proj, name, ext, obj):
    w(f"{proj}/recipes/{name}.{ext}", obj if isinstance(obj, str) else obj)


def shaker(steps, mode="ALL"):
    return {"columnsSelection": {"mode": mode}, "explorationSampling": {"selection": {"maxRecords": 10000}},
            "origin": "PREPARE_RECIPE",
            "steps": [{"preview": False, "metaType": "PROCESSOR", "disabled": False, "type": t, "params": p,
                       "alwaysShowComment": False} for t, p in steps]}


def strip(col, mode):
    return ("StringTransformer", {"appliesTo": "SINGLE_COLUMN", "columns": [col], "mode": mode})


# ============================================================ CRM_CORE
P = "CRM_CORE"
w(f"{P}/params.json", {"projectKey": P, "projectName": "CRM core (shared, curated)",
                       "flowZones": [{"id": "zone_main", "name": "Main"}]})
w(f"{P}/variables.json", {"standard": {"as_of_date": "2026-11-30", "rfm_quintiles": 5, "min_rows_customers": 500},
                          "local": {"env_tag": "dev"}})
ds(P, "crm_customers_raw", "UploadedFiles", False, {"path": "crm/customers.csv", "format": "csv",
   "parseOptions": {"separator": ",", "quoteChar": "\"", "headerRow": True}},
   cols(("row_id", "bigint"), ("customer_id", "string"), ("first_name", "string"), ("country", "string"),
        ("signup_date", "string"), ("loyalty_tier", "string"), ("email", "string"), ("source_system", "string")),
   ["source", "crm"])
ds(P, "crm_transactions_raw", "UploadedFiles", False, {"path": "crm/transactions.csv", "format": "csv",
   "parseOptions": {"separator": ",", "headerRow": True}},
   cols(("txn_id", "string"), ("customer_id", "string"), ("txn_date", "string"), ("store_id", "string"),
        ("amount_eur", "string"), ("channel", "string")), ["source", "pos"])
ds(P, "crm_customers_prepared", "Filesystem", True, {"connection": "managed_hdfs", "path": "crm_customers_prepared"},
   cols(("row_id", "bigint"), ("customer_id", "string"), ("first_name", "string"), ("country_iso", "string"),
        ("signup_date", "date"), ("loyalty_tier", "string"), ("tier_rank", "int"), ("display_name", "string"),
        ("tenure_days", "int"), ("signup_year", "int")))
ds(P, "crm_customers_dedup", "Filesystem", True, {"connection": "managed_hdfs", "path": "crm_customers_dedup"},
   cols(("row_id", "bigint"), ("customer_id", "string"), ("first_name", "string"), ("country_iso", "string"),
        ("signup_date", "date"), ("loyalty_tier", "string"), ("tier_rank", "int"), ("display_name", "string"),
        ("tenure_days", "int"), ("signup_year", "int")), ["managed"])
ds(P, "crm_txn_clean", "Redshift", True, {"connection": "redshift_crm", "mode": "table", "schema": "crm_stage",
   "table": "txn_clean"},
   cols(("txn_id", "string"), ("customer_id", "string"), ("txn_date", "date"), ("store_id", "string"),
        ("amount_eur", "double"), ("channel", "string"), ("is_refund", "int")), ["managed"])
ds(P, "crm_rfm", "Redshift", True, {"connection": "redshift_crm", "mode": "table", "schema": "crm_mart",
   "table": "rfm_customer"},
   cols(("customer_id", "string"), ("country_iso", "string"), ("txn_date_max", "date"), ("n_txn", "bigint"),
        ("amount_sum", "double"), ("avg_amount", "double"), ("spend_running_max", "double"),
        ("store_id_distinct", "bigint"), ("refund_count", "bigint"), ("avg_gap_days", "double"),
        ("r_score", "int"), ("f_score", "int"), ("m_score", "int"), ("rfm_code", "string"),
        ("m_pct", "double"), ("value_dense_rank", "bigint")), ["managed", "exposed"])

payload(P, "prep_customers", "shaker", shaker([
    strip("customer_id", "TRIM"), ("StringTransformer", {"appliesTo": "SINGLE_COLUMN", "columns": ["customer_id"], "mode": "TO_UPPER"}),
    strip("first_name", "TRIM"),
    ("FillEmptyWithValue", {"appliesTo": "SINGLE_COLUMN", "columns": ["first_name"], "value": ""}),
    strip("country", "TRIM"),
    ("FillEmptyWithValue", {"appliesTo": "SINGLE_COLUMN", "columns": ["country"], "value": "XX"}),
    ("FindReplace", {"appliesTo": "SINGLE_COLUMN", "columns": ["country"], "output": "country_iso",
                     "matching": "FULL_STRING", "normalization": "LOWERCASE", "stopAfterFirstMatch": True,
                     "mapping": [{"from": "Germany", "to": "DE"}, {"from": "Deutschland", "to": "DE"},
                                 {"from": "Austria", "to": "AT"}, {"from": "Österreich", "to": "AT"}]}),
    ("StringTransformer", {"appliesTo": "SINGLE_COLUMN", "columns": ["country_iso"], "mode": "TO_UPPER"}),
    ("DateParser", {"appliesTo": "SINGLE_COLUMN", "columns": ["signup_date"], "formats": ["yyyy-MM-dd", "dd.MM.yyyy"],
                    "outputFormat": "yyyy-MM-dd", "toDate": True}),
    strip("loyalty_tier", "TRIM"),
    ("FillEmptyWithValue", {"appliesTo": "SINGLE_COLUMN", "columns": ["loyalty_tier"], "value": "STANDARD"}),
    ("StringTransformer", {"appliesTo": "SINGLE_COLUMN", "columns": ["loyalty_tier"], "mode": "TO_UPPER"}),
    ("CreateColumnWithGREL", {"outputColumn": "tier_rank", "expression":
        'if(val("loyalty_tier")=="PLATINUM", 4, if(val("loyalty_tier")=="GOLD", 3, if(val("loyalty_tier")=="SILVER", 2, 1)))'}),
    ("CreateColumnWithGREL", {"outputColumn": "display_name", "expression":
        'if(isBlank(val("first_name")), "Guest", val("first_name")) + " - " + val("customer_id")'}),
    ("CreateColumnWithGREL", {"outputColumn": "tenure_days", "expression":
        'diff(asDate("${as_of_date}"), val("signup_date"), "days")'}),
    ("CreateColumnWithGREL", {"outputColumn": "signup_year", "expression": 'datePart(val("signup_date"), "year")'}),
    ("RemoveRowsOnEmpty", {"appliesTo": "SINGLE_COLUMN", "columns": ["customer_id"]}),
    ("ColumnsSelector", {"mode": "REMOVE", "appliesTo": "COLUMNS", "columns": ["email", "source_system"]}),
]))
recipe(P, "prep_customers", "shaker", ["crm_customers_raw"], ["crm_customers_prepared"])

payload(P, "topn_customer_latest", "topn", {
    "keys": ["customer_id"], "orders": [{"column": "signup_date", "desc": True, "nullsLast": True},
                                         {"column": "row_id", "desc": True}],
    "firstRows": 1, "lastRows": False, "rowNumberColumn": None})
recipe(P, "topn_customer_latest", "topn", ["crm_customers_prepared"], ["crm_customers_dedup"])

payload(P, "prep_txn", "shaker", shaker([
    strip("customer_id", "TRIM"), ("StringTransformer", {"appliesTo": "SINGLE_COLUMN", "columns": ["customer_id"], "mode": "TO_UPPER"}),
    strip("store_id", "TRIM"), ("StringTransformer", {"appliesTo": "SINGLE_COLUMN", "columns": ["store_id"], "mode": "TO_UPPER"}),
    strip("channel", "TRIM"), ("StringTransformer", {"appliesTo": "SINGLE_COLUMN", "columns": ["channel"], "mode": "TO_UPPER"}),
    ("RemoveRowsOnEmpty", {"appliesTo": "SINGLE_COLUMN", "columns": ["customer_id"]}),
    ("DateParser", {"appliesTo": "SINGLE_COLUMN", "columns": ["txn_date"], "formats": ["yyyy-MM-dd", "dd.MM.yyyy"],
                    "outputFormat": "yyyy-MM-dd", "toDate": True}),
    ("RemoveRowsOnEmpty", {"appliesTo": "SINGLE_COLUMN", "columns": ["txn_date"]}),
    ("FillEmptyWithValue", {"appliesTo": "SINGLE_COLUMN", "columns": ["channel"], "value": "UNKNOWN"}),
    ("CreateColumnWithGREL", {"outputColumn": "amount_eur_r", "expression": 'round(toNumber(val("amount_eur")) * 100) / 100'}),
    ("CreateColumnWithGREL", {"outputColumn": "is_refund", "expression": 'if(toNumber(val("amount_eur")) < 0, 1, 0)'}),
    ("ColumnsSelector", {"mode": "REMOVE", "appliesTo": "COLUMNS", "columns": ["amount_eur"]}),
    ("ColumnRenamer", {"renamingRules": [{"from": "amount_eur_r", "to": "amount_eur"}]}),
]))
recipe(P, "prep_txn", "shaker", ["crm_transactions_raw"], ["crm_txn_clean"])

payload(P, "join_txn_customer", "join", {
    "virtualInputs": [{"index": 0}, {"index": 1}],
    "joins": [{"table1": 0, "table2": 1, "type": "LEFT", "on": [{"column1": {"name": "customer_id", "table": 0},
                                                                  "column2": {"name": "customer_id", "table": 1}, "type": "EQ"}]}],
    "selectedColumns": [{"name": n, "table": 0} for n in ["txn_id", "customer_id", "txn_date", "store_id", "amount_eur", "channel", "is_refund"]]
                       + [{"name": n, "table": 1} for n in ["country_iso", "tier_rank"]],
    "computedColumns": [{"name": "tenure_at_txn", "expression": 'diff(val("txn_date"), val("signup_date"), "days")'}],
    "postFilter": {"enabled": False}})
recipe(P, "join_txn_customer", "join", ["crm_txn_clean", "crm_customers_dedup"], ["join_txn_customer_out"])

payload(P, "window_txn_running", "window", {
    "windows": [{"prefix": "", "enablePartitioning": True, "partitioningColumns": ["customer_id"], "enableOrdering": True,
                 "orders": [{"column": "txn_date", "desc": False}, {"column": "txn_id", "desc": False}],
                 "rowNumber": True, "rank": False, "denseRank": False}],
    "values": [{"column": "amount_eur", "agg": "SUM", "frame": "ROWS_UNBOUNDED_PRECEDING", "prefix": "amount_eur_running"},
               {"column": "txn_date", "agg": "LAG_DIFF", "lag": 1, "unit": "days", "prefix": "txn_date_lagdiff"}],
    "postFilter": {"enabled": False}})
recipe(P, "window_txn_running", "window", ["join_txn_customer_out"], ["window_txn_running_out"])

payload(P, "group_rfm", "grouping", {
    "keys": [{"column": "customer_id"}, {"column": "country_iso"}], "globalCount": True,
    "values": [{"column": "txn_date", "sum": False, "max": True},
               {"column": "amount_eur", "sum": True, "avg": True},
               {"column": "amount_eur_running", "max": True},
               {"column": "store_id", "countDistinct": True},
               {"column": "is_refund", "sum": True},
               {"column": "txn_date_lagdiff1", "avg": True}],
    "preFilter": {"enabled": False}, "postFilter": {"enabled": False}})
recipe(P, "group_rfm", "grouping", ["window_txn_running_out"], ["group_rfm_out"])

payload(P, "sql_rfm_scores", "sql", """-- Redshift dialect (connection redshift_crm)
SELECT customer_id, country_iso, txn_date_max, n_txn, amount_sum, avg_amount, spend_running_max,
       store_id_distinct, refund_count, avg_gap_days, r_score, f_score, m_score,
       r_score::VARCHAR || f_score::VARCHAR || m_score::VARCHAR AS rfm_code,
       PERCENT_RANK() OVER (ORDER BY amount_sum) AS m_pct,
       DENSE_RANK() OVER (ORDER BY amount_sum DESC) AS value_dense_rank
FROM (
  SELECT customer_id, country_iso, txn_date_max, count AS n_txn,
         ROUND(CAST(amount_eur_sum AS NUMERIC(18,2)), 2) AS amount_sum, amount_eur_avg AS avg_amount,
         amount_eur_running_max AS spend_running_max, store_id_distinct,
         is_refund_sum AS refund_count, txn_date_lagdiff1_avg AS avg_gap_days,
         NTILE(5) OVER (ORDER BY txn_date_max, customer_id) AS r_score,
         NTILE(5) OVER (ORDER BY count, customer_id) AS f_score,
         NTILE(5) OVER (ORDER BY ROUND(CAST(amount_eur_sum AS NUMERIC(18,2)), 2), customer_id) AS m_score
  FROM group_rfm_out
) g;
""")
recipe(P, "sql_rfm_scores", "sql", ["group_rfm_out"], ["crm_rfm"], extra={"connection": "redshift_crm"})

w(f"{P}/scenarios/CRM_NIGHTLY.json", {
    "name": "CRM nightly", "type": "step_based", "active": True,
    "triggers": [{"type": "temporal", "params": {"frequency": "Daily", "hour": 2, "minute": 15, "timezone": "Europe/Berlin"}}],
    "params": {"steps": [
        {"type": "build_flowitem", "params": {"builds": [{"type": "DATASET", "itemId": "crm_rfm"}], "jobType": "RECURSIVE_FORCED_BUILD"}},
        {"type": "check_dataset", "params": {"checks": [{"type": "recordCount", "minValue": 500, "name": "crm_rfm rows"}]}},
        {"type": "metric_dataset", "params": {"metric": "mean:amount_sum", "dataset": "crm_rfm"}},
    ]},
    "reporters": [{"messaging": {"type": "mail-scenario", "configuration": {"recipients": "crm-analytics@retail.example",
                   "subject": "CRM_CORE nightly ${outcome}"}}, "phase": "END", "runConditionEnabled": True,
                   "runCondition": "outcome != 'SUCCESS'"}]})

# ============================================================ CAMPAIGN_ANALYTICS
P = "CAMPAIGN_ANALYTICS"
w(f"{P}/params.json", {"projectKey": P, "projectName": "Campaign analytics (consumer)",
                       "flowZones": [{"id": "zone_campaign", "name": "Campaign"}, {"id": "zone_attr", "name": "Attribution"}]})
w(f"{P}/variables.json", {"standard": {"attribution_window_days": 14, "min_contacts": 1000, "build_attribution": "true"},
                          "local": {"env_tag": "dev", "build_attribution": "true"}})
ds(P, "campaign_contacts_raw", "UploadedFiles", False, {"path": "campaign/contacts.csv", "format": "csv"},
   cols(("contact_id", "string"), ("campaign_id", "string"), ("customer_id", "string"), ("contact_ts", "string"),
        ("channel", "string"), ("treatment_flag", "string")), ["source"])
ds(P, "conversions_raw", "UploadedFiles", False, {"path": "campaign/conversions.csv", "format": "csv"},
   cols(("order_id", "string"), ("customer_id", "string"), ("order_ts", "string"), ("order_amount", "string")), ["source"])
ds(P, "campaign_calendar", "Inline", True, {"editable": True, "rows": [
    ["CMP_SPRING26", "2026-03-01", "2026-04-30"], ["CMP_SUMMER26", "2026-06-01", "2026-07-31"],
    ["CMP_LOYALTY_X", "2026-09-01", "2026-10-31"]]},
   cols(("campaign_id", "string"), ("campaign_start", "date"), ("campaign_end", "date")), ["variables"])
ds(P, "crm_rfm", "Redshift", False, {"shared": {"projectKey": "CRM_CORE", "datasetName": "crm_rfm"}},
   cols(("customer_id", "string"), ("country_iso", "string"), ("txn_date_max", "date"), ("n_txn", "bigint"),
        ("amount_sum", "double"), ("avg_amount", "double"), ("spend_running_max", "double"),
        ("store_id_distinct", "bigint"), ("refund_count", "bigint"), ("avg_gap_days", "double"),
        ("r_score", "int"), ("f_score", "int"), ("m_score", "int"), ("rfm_code", "string"),
        ("m_pct", "double"), ("value_dense_rank", "bigint")), ["shared", "from CRM_CORE"])
for name, cs in [
    ("contacts_clean", (("contact_id", "string"), ("campaign_id", "string"), ("customer_id", "string"), ("contact_ts", "timestamp"), ("channel", "string"), ("treatment_flag", "string"))),
    ("contacts_treated", (("contact_id", "string"), ("campaign_id", "string"), ("customer_id", "string"), ("contact_ts", "timestamp"), ("channel", "string"), ("treatment_flag", "string"))),
    ("campaign_treated", (("campaign_id", "string"), ("customer_id", "string"))),
    ("campaign_control", (("campaign_id", "string"), ("customer_id", "string"), ("country_iso", "string"), ("m_score", "int"))),
    ("conversions_clean", (("order_id", "string"), ("customer_id", "string"), ("order_ts", "timestamp"), ("order_amount", "double"))),
]:
    ds(P, name, "Filesystem", True, {"connection": "managed_hdfs", "path": name}, cols(*cs), ["managed"])
for cc in ("de", "at"):
    ds(P, f"attribution_touch_{cc}", "Filesystem", True, {"connection": "managed_hdfs", "path": f"attribution_touch_{cc}"},
       cols(("order_id", "string"), ("contact_id", "string"), ("campaign_id", "string"), ("customer_id", "string"),
            ("country_iso", "string"), ("n_touches", "bigint"), ("last_touch_flag", "int"),
            ("touch_lag_seconds", "bigint"), ("linear_credit_eur", "double")), ["managed", "exposed"])
    ds(P, f"asof_last_touch_{cc}", "Filesystem", True, {"connection": "managed_hdfs", "path": f"asof_last_touch_{cc}"},
       cols(("order_id", "string"), ("customer_id", "string"), ("contact_id", "string"), ("campaign_id", "string")), ["managed"])
ds(P, "campaign_uplift", "Redshift", True, {"connection": "redshift_campaign", "mode": "table", "schema": "campaign_mart",
   "table": "campaign_uplift"},
   cols(("campaign_id", "string"), ("segment", "int"), ("treated_n", "bigint"), ("treated_conv", "bigint"),
        ("treated_rate_pct", "double"), ("control_n", "bigint"), ("control_conv", "bigint"),
        ("control_rate_pct", "double"), ("uplift_pp", "double"), ("treated_rev_per_cust", "double")), ["managed", "exposed"])

payload(P, "prep_contacts", "shaker", shaker([
    strip("customer_id", "TRIM"), ("StringTransformer", {"appliesTo": "SINGLE_COLUMN", "columns": ["customer_id"], "mode": "TO_UPPER"}),
    strip("campaign_id", "TRIM"), ("StringTransformer", {"appliesTo": "SINGLE_COLUMN", "columns": ["campaign_id"], "mode": "TO_UPPER"}),
    strip("treatment_flag", "TRIM"), ("StringTransformer", {"appliesTo": "SINGLE_COLUMN", "columns": ["treatment_flag"], "mode": "TO_UPPER"}),
    ("RemoveRowsOnEmpty", {"appliesTo": "SINGLE_COLUMN", "columns": ["customer_id"]}),
    ("ParseDate", {"appliesTo": "SINGLE_COLUMN", "columns": ["contact_ts"], "formats": ["yyyy-MM-dd HH:mm:ss"]}),
]))
recipe(P, "prep_contacts", "shaker", ["campaign_contacts_raw"], ["contacts_clean"])

payload(P, "split_contacts", "split", {
    "mode": "FILTER", "rules": [
        {"outputIndex": 0, "name": "treated", "condition": 'treatment_flag == "T"'},
        {"outputIndex": 1, "name": "holdout", "condition": 'treatment_flag == "H"'}],
    "defaultOutputIndex": None, "dropOutputIndex": 2, "firstMatchOnly": True})
recipe(P, "split_contacts", "split", ["contacts_clean"], ["contacts_treated", "contacts_holdout"])

payload(P, "distinct_campaign_treated", "distinct", {"keys": ["campaign_id", "customer_id"]})
recipe(P, "distinct_campaign_treated", "distinct", ["contacts_treated"], ["campaign_treated"])

payload(P, "cross_campaign_customers", "join", {"joins": [{"table1": 0, "table2": 1, "type": "CROSS"}],
        "virtualInputs": [{"index": 0, "preFilter": 'country_iso IS NOT NULL'}, {"index": 1}],
        "selectedColumns": [{"name": "campaign_id", "table": 1}, {"name": "customer_id", "table": 0},
                            {"name": "country_iso", "table": 0}, {"name": "m_score", "table": 0}]})
recipe(P, "cross_campaign_customers", "join", ["crm_rfm", "campaign_calendar"], ["cross_campaign_customers_out"])

payload(P, "control_anti_join", "join", {"joins": [{"table1": 0, "table2": 1, "type": "LEFT_ANTI", "maxMatches": 1,
        "on": [{"column1": {"name": "campaign_id", "table": 0}, "column2": {"name": "campaign_id", "table": 1}, "type": "EQ"},
               {"column1": {"name": "customer_id", "table": 0}, "column2": {"name": "customer_id", "table": 1}, "type": "EQ"}]}]})
recipe(P, "control_anti_join", "join", ["cross_campaign_customers_out", "campaign_treated"], ["campaign_control"])

payload(P, "prep_conversions", "shaker", shaker([
    strip("customer_id", "TRIM"), ("StringTransformer", {"appliesTo": "SINGLE_COLUMN", "columns": ["customer_id"], "mode": "TO_UPPER"}),
    ("ParseDate", {"appliesTo": "SINGLE_COLUMN", "columns": ["order_ts"], "formats": ["yyyy-MM-dd HH:mm:ss"]}),
    ("CreateColumnWithGREL", {"outputColumn": "order_amount_r", "expression": 'round(toNumber(val("order_amount")) * 100) / 100'}),
    ("ColumnsSelector", {"mode": "REMOVE", "appliesTo": "COLUMNS", "columns": ["order_amount"]}),
    ("ColumnRenamer", {"renamingRules": [{"from": "order_amount_r", "to": "order_amount"}]}),
]))
recipe(P, "prep_conversions", "shaker", ["conversions_raw"], ["conversions_clean"])

# Application instantiated per country. Sub-flow lives in the application project folder.
w(f"{P}/applications/ATTRIBUTION_APP/params.json", {"applicationId": "ATTRIBUTION_APP",
  "variables": [{"name": "country", "type": "STRING", "description": "ISO country code, e.g. DE or AT"}]})
payload("%s/applications/ATTRIBUTION_APP" % P, "join_conv_rfm", "join", {"joins": [{"table1": 0, "table2": 1, "type": "INNER",
        "maxMatches": 1, "on": [{"column1": {"name": "customer_id", "table": 0}, "column2": {"name": "customer_id", "table": 1}, "type": "EQ"}]}],
        "virtualInputs": [{"index": 0}, {"index": 1, "preFilter": "country_iso = '${country}'"}]})
payload("%s/applications/ATTRIBUTION_APP" % P, "join_touch_window", "join", {"joins": [{"table1": 0, "table2": 1, "type": "INNER",
        "on": [{"column1": {"name": "customer_id", "table": 0}, "column2": {"name": "customer_id", "table": 1}, "type": "EQ"},
               {"column1": {"name": "order_ts", "table": 0}, "column2": {"name": "contact_ts", "table": 1}, "type": "GTE"},
               {"column1": {"name": "order_ts", "table": 0}, "column2": {"name": "contact_ts", "table": 1}, "type": "WITHIN_RANGE_DAYS", "days": "${attribution_window_days}"}]}]})
payload("%s/applications/ATTRIBUTION_APP" % P, "touch_window_rank", "window", {"windows": [
        {"enablePartitioning": True, "partitioningColumns": ["order_id"], "enableOrdering": True,
         "orders": [{"column": "contact_ts", "desc": True}, {"column": "contact_id", "desc": True}], "rowNumber": True}],
        "values": [{"column": "order_id", "agg": "COUNT", "frame": "PARTITION", "prefix": "n_touches"}]})
payload("%s/applications/ATTRIBUTION_APP" % P, "asof_last_touch", "python",
        "# pandas merge_asof: nearest EARLIER contact per conversion, tolerance = window, by customer\n"
        "import pandas as pd\n"
        "conv = dataiku.Dataset('conv_cc').get_dataframe()\n"
        "touches = dataiku.Dataset('touches_cc').get_dataframe()\n"
        "conv = conv.sort_values('order_ts'); touches = touches.sort_values(['contact_ts', 'contact_id'])\n"
        "out = pd.merge_asof(conv, touches, left_on='order_ts', right_on='contact_ts', by='customer_id',\n"
        "                    direction='backward', tolerance=pd.Timedelta(days=${attribution_window_days}))\n"
        "dataiku.Dataset('asof_out').write_with_schema(out.dropna(subset=['contact_id']))\n")
w(f"{P}/applications/ATTRIBUTION_APP/recipes_index.json", {"note": "application sub-flow, parameters: country, attribution_window_days",
  "outputs": ["attribution_touch", "asof_last_touch"]})
for cc in ("DE", "AT"):
    recipe(P, f"attribution_{cc.lower()}", "application", ["conversions_clean", "crm_rfm", "contacts_treated"],
           [f"attribution_touch_{cc.lower()}", f"asof_last_touch_{cc.lower()}"],
           params={"applicationId": "ATTRIBUTION_APP", "variables": {"country": cc}, "projectKey": P})

payload(P, "uplift_script", "sql", """-- SQL script (Redshift), one CTE chain + window
WITH window_conv AS (
  SELECT c.campaign_id, o.customer_id, o.order_amount, DATE(o.order_ts) AS order_date
  FROM campaign_calendar c JOIN conversions_clean o
    ON DATE(o.order_ts) BETWEEN c.campaign_start AND DATEADD(day, ${attribution_window_days}, c.campaign_end)
), conv_by_cust AS (
  SELECT campaign_id, customer_id, SUM(order_amount) AS rev, 1 AS converted FROM window_conv GROUP BY 1, 2
), treated AS (
  SELECT t.campaign_id, t.customer_id, r.m_score, COALESCE(cv.converted, 0) AS converted, COALESCE(cv.rev, 0) AS rev
  FROM campaign_treated t JOIN crm_rfm r ON r.customer_id = t.customer_id AND r.country_iso IS NOT NULL
  LEFT JOIN conv_by_cust cv ON cv.campaign_id = t.campaign_id AND cv.customer_id = t.customer_id
), ctl AS (
  SELECT k.campaign_id, k.m_score, k.customer_id, COALESCE(cv.converted, 0) AS converted
  FROM campaign_control k LEFT JOIN conv_by_cust cv ON cv.campaign_id = k.campaign_id AND cv.customer_id = k.customer_id
), seg AS (
  SELECT t.campaign_id, t.m_score, COUNT(*) AS treated_n, SUM(t.converted) AS treated_conv, SUM(t.rev) AS treated_rev
  FROM treated t GROUP BY 1, 2
), cseg AS (
  SELECT campaign_id, m_score, COUNT(*) AS control_n, SUM(converted) AS control_conv FROM ctl GROUP BY 1, 2
), joined AS (
  SELECT COALESCE(s.campaign_id, c.campaign_id) AS campaign_id, COALESCE(s.m_score, c.m_score) AS segment,
         COALESCE(s.treated_n, 0) AS treated_n, COALESCE(s.treated_conv, 0) AS treated_conv,
         COALESCE(s.treated_rev, 0) AS treated_rev, COALESCE(c.control_n, 0) AS control_n,
         COALESCE(c.control_conv, 0) AS control_conv
  FROM seg s FULL OUTER JOIN cseg c ON s.campaign_id = c.campaign_id AND s.m_score = c.m_score
)
SELECT campaign_id, segment, treated_n, treated_conv,
       ROUND(100.0 * treated_conv / treated_n, 2) AS treated_rate_pct,
       control_n, control_conv, ROUND(100.0 * control_conv / control_n, 2) AS control_rate_pct,
       ROUND(100.0 * treated_conv / treated_n - 100.0 * control_conv / control_n, 2) AS uplift_pp,
       ROUND(treated_rev / treated_n, 2) AS treated_rev_per_cust
FROM joined
UNION ALL
-- ratio of sums across segments (pooled rates, NOT an average of segment rates)
SELECT campaign_id, 0, SUM(treated_n), SUM(treated_conv), ROUND(100.0 * SUM(treated_conv) / SUM(treated_n), 2),
       SUM(control_n), SUM(control_conv), ROUND(100.0 * SUM(control_conv) / SUM(control_n), 2),
       ROUND(100.0 * SUM(treated_conv) / SUM(treated_n) - 100.0 * SUM(control_conv) / SUM(control_n), 2),
       ROUND(SUM(treated_rev) / SUM(treated_n), 2)
FROM joined GROUP BY campaign_id;
""")
recipe(P, "uplift_script", "sql_script", ["conversions_clean", "crm_rfm", "campaign_treated", "campaign_control",
       "campaign_calendar", "attribution_touch_de", "attribution_touch_at"], ["campaign_uplift"],
       params={"connection": "redshift_campaign", "variables": {"attribution_window_days": "${attribution_window_days}"}})

w(f"{P}/scenarios/CAMPAIGN_WEEKLY.json", {
    "name": "Campaign weekly", "type": "step_based", "active": True,
    "triggers": [{"type": "dataset_change", "params": {"datasetRef": {"projectKey": "CRM_CORE", "datasetName": "crm_rfm"},
                  "watchMode": "NEW_DATA"}}],
    "params": {"steps": [
        {"type": "check_dataset", "name": "gate_rowcount", "params": {"dataset": "crm_rfm",
            "checks": [{"type": "recordCount", "minValue": 500}]}},
        {"type": "metric_dataset", "name": "gate_drift", "params": {"dataset": "crm_rfm", "metric": "mean:amount_sum",
            "check": {"type": "drift", "maxRelativeChange": 0.2, "comparedTo": "previous_run"}}},
        {"type": "python", "name": "set_variables", "params": {"code": "dataiku.set_scenario_variables(build_attribution=('true' if int(scenario.get_variables()['standard']['min_contacts']) <= 1000 else 'false'))"}},
        {"type": "build_flowitem", "name": "build_attribution", "condition": "${build_attribution} == 'true'",
         "params": {"builds": [{"type": "DATASET", "itemId": "attribution_touch_de"}, {"type": "DATASET", "itemId": "attribution_touch_at"}],
                    "jobType": "NON_RECURSIVE_FORCED_BUILD"}},
        {"type": "build_flowitem", "name": "build_uplift", "params": {"builds": [{"type": "DATASET", "itemId": "campaign_uplift"}],
                    "jobType": "RECURSIVE_BUILD"}},
    ]},
    "reporters": [{"messaging": {"type": "slack", "configuration": {"channel": "#campaign-analytics", "message": "weekly uplift ${outcome}"}},
                   "phase": "END", "runConditionEnabled": False}],
    "webapp_note": "Dashboard webapp 'Campaign Uplift' reads campaign_uplift - MANUAL (not converted)."})
w(f"{P}/README.md", "Campaign analytics consumer project. Reads CRM_CORE.crm_rfm (exposed). Attribution is an application "
  "instantiated per country (DE, AT). Webapp 'Campaign Uplift' is documented here only (MANUAL).\n")
print("wrote", OUT)
