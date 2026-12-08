#!/usr/bin/env python3
"""Round-2 extension of the DSS export (CAMPAIGN_ANALYTICS): stack with custom mapping, split FILTER rules
with overlap (first match), top N with ties, sample first/hash, 5-way join chain, dynamic pivot with other
aggregation, fold, group first/last/concat, date functions, application instantiated twice with
base parameters, and project variables with a LOCAL override. Same payload conventions as gen_source.py.
Usage: gen_source_r2.py <source_dir>"""
import json, os, sys

OUT = sys.argv[1]
P = "CAMPAIGN_ANALYTICS"


def w(rel, obj):
    p = os.path.join(OUT, P, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(obj if isinstance(obj, str) else json.dumps(obj, indent=2, ensure_ascii=False))


def rec(name, rtype, inputs, outputs, params=None, ext=None):
    body = {"type": rtype, "neverRecomputeExistingPartitions": False,
            "inputs": {"main": {"items": [{"ref": i, "deps": []} for i in inputs]}},
            "outputs": {"main": {"items": [{"ref": o, "deps": []} for o in outputs]}},
            "params": params or {}, "customMeta": {"kv": {}}, "versionTag": {"versionNumber": 1}}
    w(f"recipes/{name}.json", body)
    if ext:
        for suffix, payload in ext.items():
            w(f"recipes/{name}.{suffix}", payload)


# variables: standard window 10, LOCAL override 14 (local wins for this project instance)
w("variables.json", {"standard": {"attribution_window_days": 10, "as_of_date": "2026-11-30", "min_contacts": 1000,
                                   "build_attribution": "true"},
                     "local": {"attribution_window_days": 14, "env_tag": "dev", "build_attribution": "true"}})

# 1. Stack with CUSTOM mapping (by name) of treated + holdout, origin column
rec("stack_contacts", "vstack", ["contacts_clean_r2"], ["contacts_stacked"],
    params={"mode": "CUSTOM", "addOriginColumn": True, "originColumnName": "origin_dataset",
            "originColumnMapping": {"treated": "treatment_flag = 'T'", "holdout": "treatment_flag = 'H'"}})

# 2. Split FILTER rules, overlapping, first match wins (rules are ordered)
rec("split_rules", "split", ["contacts_clean_r2"], ["split_r0", "split_r1", "split_r2"],
    params={"mode": "FILTER", "rules": [
        {"outputIndex": 0, "condition": "treatment_flag == 'T' && channel == 'SMS'"},
        {"outputIndex": 1, "condition": "treatment_flag == 'T'"},
        {"outputIndex": 2, "condition": "channel == 'SMS'"}],
        "firstMatchOnly": True, "defaultOutputIndex": None, "dropOutputIndex": 3})

# 3. Top N per group with ties (keep all rows tied with the Nth value)
rec("topn_ties", "topn", ["contacts_clean_r2"], ["topn_ties"],
    params={"keys": ["campaign_id"], "orders": [{"column": "channel", "desc": False}], "firstRows": 1,
            "keepTies": True, "rowNumberColumn": None})

# 4. Sample: first N (sorted by contact_id) and deterministic hash sample (seeded substitute)
rec("sample_first", "sampling", ["contacts_clean_r2"], ["sample_first"],
    params={"mode": "FIRST_N", "n": 300, "orderBy": [{"column": "contact_id"}]})
rec("sample_hash", "sampling", ["contacts_clean_r2"], ["sample_hash"],
    params={"mode": "HASH_SAMPLE", "keyColumn": "contact_id", "modulo": 10, "remainder": 0})

# 5. 5-way chained join with computed columns that reference unselected columns
rec("enrich_join5", "join", ["contacts_clean_r2", "customers_dedup", "crm_rfm", "campaign_calendar", "campaign_treated"],
    ["contact_enriched"], params={"chain": [
        {"left": 0, "right": 1, "type": "LEFT", "on": ["customer_id"]},
        {"left": 0, "right": 2, "type": "LEFT", "on": ["customer_id"]},
        {"left": 0, "right": 3, "type": "INNER", "on": ["campaign_id"]},
        {"left": 0, "right": 4, "type": "LEFT", "on": ["campaign_id", "customer_id"]}],
        "computedColumns": [
            {"name": "days_since_start", "expression": 'datediff(to_date(val("contact_ts")), val("campaign_start"))'},
            {"name": "tenure_at_contact", "expression": 'diff(val("contact_ts"), val("signup_date"), "days")'},
            {"name": "seg_label", "expression": 'concat_ws("-", concat("M", val("m_score")), concat("R", val("r_score")))'},
            {"name": "in_treated", "expression": 'if(isNull(val("t_customer_id")), 0, 1)'}]})

# 6. Pivot with DYNAMIC values (most frequent 2), others aggregated into other_cnt
rec("pivot_channel", "pivot", ["contacts_clean_r2"], ["channel_pivot"],
    params={"pivotColumn": "channel", "valueColumn": "contact_id", "aggregation": "COUNT",
            "dynamicValues": {"mostFrequent": 2}, "otherColumnsAggregation": {"name": "other_cnt", "fn": "COUNT"},
            "groupBy": ["campaign_id"]})

# 7. Fold: unpivot three rate columns (pooled rows only)
rec("fold_uplift", "fold", ["campaign_uplift"], ["uplift_long"],
    params={"foldColumns": ["treated_rate_pct", "control_rate_pct", "uplift_pp"], "keyName": "metric_name",
            "valueName": "metric_value", "filter": "segment = 0"})

# 8. Group with first / last / concat
rec("group_orders", "grouping", ["conversions_clean"], ["customer_orders"],
    params={"keys": ["customer_id"], "globalCount": True,
            "custom": [{"name": "first_amount", "fn": "FIRST", "column": "order_amount", "orderBy": ["order_ts", "order_id"]},
                       {"name": "last_order_id", "fn": "LAST", "column": "order_id", "orderBy": ["order_ts", "order_id"]},
                       {"name": "order_ids", "fn": "CONCAT", "column": "order_id", "separator": ",", "orderBy": ["order_ts", "order_id"]}]})

# 9. Date functions: inc(), trunc()
rec("date_funcs", "shaker", ["customers_dedup"], ["date_funcs"], ext={"shaker": {"steps": [
    {"type": "CreateColumnWithGREL", "params": {"outputColumn": "trial_end", "expression": 'inc(val("signup_date"), 30, "days")'}},
    {"type": "CreateColumnWithGREL", "params": {"outputColumn": "signup_month", "expression": 'trunc(val("signup_date"), "month")'}},
    {"type": "ColumnsSelector", "params": {"mode": "KEEP", "columns": ["customer_id", "signup_date", "trial_end", "signup_month"]}}]}})

# 10. Application instantiated twice with base parameters (one application definition)
for cc in ("DE", "AT"):
    w(f"applications_instances/attribution_{cc.lower()}.json", {
        "applicationId": "ATTRIBUTION_APP", "projectKey": P,
        "baseParameters": {"country": cc}, "variablesFrom": "variables.json (standard + local)"})
print("round-2 source written under", os.path.join(OUT, P))
