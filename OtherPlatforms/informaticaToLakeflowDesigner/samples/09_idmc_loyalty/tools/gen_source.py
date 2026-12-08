#!/usr/bin/env python3
"""Writes the IDMC (Informatica Intelligent Cloud Services, CDI) asset export for the loyalty test into ../source/.

IMPORTANT: no real CDI export was available in the repo or the environment. The layout below is reconstructed from the
test brief: exportMetadata.v2.json manifest, Explore/<project>/<folder>/ with *.DTEMPLATE (unzipped: mapping.json,
JSON, "@3.0 mapping" style, transformations + fieldRules + parameters), *.MTT (mapping task JSON, in-out parameters,
runtime environment), *.TASKFLOW.xml (taskflow steps). Exact key names are the reconstruction's, not verified against a
real export. LEARNINGS.md says so, and lists what must be checked against a real export.
"""
import json, os, xml.etree.ElementTree as ET
from xml.dom import minidom

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "source")
PROJ = "Explore/LOYALTY_PROJ/Loyalty"
ORG_ID = "org-7a31c0de"


def w(path, obj, xml=False):
    full = os.path.join(SRC, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    if xml:
        open(full, "w").write(obj)
    else:
        json.dump(obj, open(full, "w"), indent=2)


def T(name, ttype, ports, **props):
    """Transformation: ports = [(name, datatype, porttype, expression_or_None)]."""
    return {"name": name, "type": ttype, "ports": [{"name": p[0], "datatype": p[1], "portType": p[2], "expression": p[3]} for p in ports],
            "properties": props}


def IN(name, dt_="string"):
    return (name, dt_, "INPUT", None)


def OUT(name, dt_, expr):
    return (name, dt_, "OUTPUT", expr)


def VAR(name, dt_, expr):
    return (name, dt_, "VARIABLE", expr)


def mapping(name, desc, params, transformations, links, targets=None, sources=None, mapplets=None, dynamic_rules=None):
    return {"@type": "mapping", "@version": "3.0", "name": name, "description": desc, "projectPath": PROJ,
            "createdBy": "daphne.koch", "parameters": params, "sources": sources or [],
            "mapplets": mapplets or [], "transformations": transformations, "links": links,
            "targets": targets or [], "dynamicFieldRules": dynamic_rules or []}


def L(a, ap, b, bp):
    return {"from": a, "fromPort": ap, "to": b, "toPort": bp}


ASOF = {"name": "$$AS_OF", "type": "IN", "datatype": "string", "defaultValue": "2026-12-07"}
LASTRUN = {"name": "$$LastRunTime", "type": "IN_OUT", "datatype": "date/time", "defaultValue": "2026-10-31 00:00:00", "persistent": True}

# ============================================================ mapplet (reusable, used by M2 and M6)
MPLT = {"@type": "mapplet", "@version": "3.0", "name": "mplt_STD_MEMBER", "projectPath": PROJ, "shared": True,
        "description": "Standardize member attributes (shared with m_LO_MEMBER_MASKED and m_LO_MEMBER_SCD2)",
        "inputs": ["in_member"], "outputs": ["out_member"],
        "transformations": [
            T("EXP_STD", "Expression", [IN("member_id"), IN("first_name"), IN("last_name"), IN("email"), IN("phone"), IN("card_pan"), IN("postal_code"),
                                        IN("country_code"), IN("tier_code"), IN("status"), IN("enrolled_date", "date/time"), IN("updated_at", "date/time"),
                                        OUT("member_id", "string", "UPPER(LTRIM(RTRIM(member_id)))"),
                                        OUT("first_name", "string", "INITCAP(LTRIM(RTRIM(first_name)))"),
                                        OUT("last_name", "string", "INITCAP(LTRIM(RTRIM(last_name)))"),
                                        OUT("email", "string", "IIF(LENGTH(LTRIM(RTRIM(email))) = 0 OR ISNULL(email), NULL, LOWER(LTRIM(RTRIM(email))))"),
                                        OUT("phone", "string", "IIF(LENGTH(LTRIM(RTRIM(phone))) = 0, NULL, LTRIM(RTRIM(phone)))"),
                                        OUT("card_pan", "string", "IIF(LENGTH(LTRIM(RTRIM(card_pan))) = 0, NULL, LTRIM(RTRIM(card_pan)))"),
                                        OUT("postal_code", "string", "LTRIM(RTRIM(postal_code))"),
                                        OUT("country_code", "string", "IIF(ISNULL(country_code), 'DE', UPPER(LTRIM(RTRIM(country_code))))"),
                                        OUT("tier_code", "string", "UPPER(LTRIM(RTRIM(tier_code)))"),
                                        OUT("status", "string", "UPPER(LTRIM(RTRIM(status)))"),
                                        OUT("enrolled_date", "date/time", "enrolled_date"), OUT("updated_at", "date/time", "updated_at")])],
        "links": [], "inputPorts": ["member_id", "first_name", "last_name", "email", "phone", "card_pan", "postal_code", "country_code", "tier_code", "status", "enrolled_date", "updated_at"]}
w(f"{PROJ}/mapplets/mplt_STD_MEMBER.DTEMPLATE/mapplet.json", MPLT)

# ============================================================ M1 m_LO_EVENTS_FLATTEN
m1_t = [
    T("HP_EVENTS", "Hierarchy Parser", [IN("member_json", "string"), OUT("member_id", "string", None), OUT("txn_id", "string", None)],
      inputHierarchy="member_json", outputGroups=["transactions", "line_items", "redemptions"],
      hierarchy={"root": "member", "children": [{"name": "transactions", "children": [{"name": "line_items"}, {"name": "redemptions"}]}]}),
    T("SP_DEVICE", "Structure Parser", [IN("device_json"), OUT("device_os", "string", "XX"), OUT("device_app_ver", "string", "XX")],
      inputFormat="JSON", fieldsFrom={"os": "device_os", "app_ver": "device_app_ver"}),
    T("EXP_TXN", "Expression", [IN("txn_id"), IN("member_id"), IN("txn_ts_txt"), IN("status"), IN("store_id"),
                               OUT("txn_status", "string", "UPPER(LTRIM(RTRIM(status)))"),
                               OUT("store_id", "string", "UPPER(LTRIM(RTRIM(store_id)))"),
                               OUT("txn_ts", "date/time", "IIF(IS_DATE(txn_ts_txt, 'YYYY-MM-DD HH24:MI:SS'), TO_DATE(txn_ts_txt, 'YYYY-MM-DD HH24:MI:SS'), NULL)"),
                               OUT("member_id", "string", "UPPER(LTRIM(RTRIM(member_id)))")]),
    T("FIL_TXN_INCR", "Filter", [IN("txn_status"), IN("txn_ts", "date/time")],
      filterCondition="txn_ts IS NOT NULL AND txn_ts > $$LastRunTime AND (txn_status = 'POSTED' OR txn_status = 'REVERSED')"),
    T("JNR_LINE_TXN", "Joiner", [IN("txn_id"), IN("line_txn_id"), IN("txn_ts", "date/time")],
      joinType="Normal", masterSource="HP_EVENTS.transactions", joinCondition="txn_id = line_txn_id"),
    T("FIL_LINE_VALID", "Filter", [IN("qty", "decimal")], filterCondition="qty > 0 AND NOT ISNULL(qty) AND NOT ISNULL(unit_price)"),
    T("EXP_LINE", "Expression", [IN("qty", "decimal"), IN("unit_price", "decimal"), IN("discount_amt", "decimal"), IN("category"),
                                OUT("net_amount", "decimal", "ROUND(qty * unit_price - NVL(discount_amt, 0), 2)"),
                                OUT("category_clean", "string", "IIF(LENGTH(LTRIM(RTRIM(category))) = 0 OR ISNULL(category), 'UNKNOWN', UPPER(LTRIM(RTRIM(category))))")]),
    T("NRM_COUPON", "Normalizer", [IN("coupon_1"), IN("coupon_2"), IN("coupon_3"), OUT("coupon_code", "string", None), OUT("occurrence_no", "integer", None)],
      occurs=3, generatedKey="occurrence_no"),
    T("FIL_COUPON", "Filter", [IN("coupon_code")], filterCondition="LENGTH(LTRIM(RTRIM(coupon_code))) > 0"),
    T("FIL_RD", "Filter", [IN("points_used", "integer")], filterCondition="points_used > 0"),
    T("EXP_WATERMARK", "Expression", [IN("txn_ts", "date/time"), OUT("wm_out", "date/time", "SETMAXVARIABLE($$LastRunTime, txn_ts)")]),
]
m1_links = [L("HP_EVENTS", "transactions", "EXP_TXN", "txn_id"), L("EXP_TXN", "txn_status", "FIL_TXN_INCR", "txn_status"),
            L("FIL_TXN_INCR", "txn_ts", "JNR_LINE_TXN", "txn_ts"), L("HP_EVENTS", "line_items", "JNR_LINE_TXN", "line_txn_id"),
            L("JNR_LINE_TXN", "joined", "FIL_LINE_VALID", "qty"), L("FIL_LINE_VALID", "qty", "EXP_LINE", "qty"),
            L("EXP_LINE", "net_amount", "TGT_lo_stg_txn_line", "net_amount"), L("FIL_TXN_INCR", "txn_ts", "EXP_WATERMARK", "txn_ts"),
            L("HP_EVENTS", "coupons", "NRM_COUPON", "coupon_1"), L("NRM_COUPON", "coupon_code", "FIL_COUPON", "coupon_code"),
            L("HP_EVENTS", "redemptions", "FIL_RD", "points_used")]
m1 = mapping("m_LO_EVENTS_FLATTEN",
             "Incremental flatten of nested loyalty JSON (member -> transactions -> line items / redeemed rewards / coupons). Appends to staging. Watermark = $$LastRunTime (in-out, SETMAXVARIABLE).",
             [LASTRUN], m1_t, m1_links,
             targets=[{"name": "TGT_lo_stg_txn_line", "connection": "UC_LOYALTY", "table": "lo_stg_txn_line", "operation": "Insert"},
                      {"name": "TGT_lo_stg_redemption", "connection": "UC_LOYALTY", "table": "lo_stg_redemption", "operation": "Insert"},
                      {"name": "TGT_lo_stg_coupon", "connection": "UC_LOYALTY", "table": "lo_stg_coupon", "operation": "Insert"}],
             sources=[{"name": "SRC_loyalty_events", "connection": "ADLS_RAW", "file": "loyalty_events.json", "format": "JSON hierarchical", "hierarchyRoot": "member"}])
w(f"{PROJ}/mappings/m_LO_EVENTS_FLATTEN.DTEMPLATE/mapping.json", m1)

# ============================================================ M2 m_LO_MEMBER_MASKED
m2_t = [
    T("mplt_STD_MEMBER_INST", "Mapplet", [], mapplet="mplt_STD_MEMBER"),
    T("SRT_MEMBER", "Sorter", [IN("member_id"), IN("updated_at", "date/time")],
      sortKeys=[{"field": "member_id", "direction": "ASC"}, {"field": "updated_at", "direction": "DESC"}]),
    T("EXP_FIRST_ROW", "Expression", [IN("member_id"), IN("first_name"), IN("last_name"), IN("email"), IN("phone"), IN("card_pan"),
                                     IN("postal_code"), IN("country_code"), IN("status"), IN("tier_code"), IN("enrolled_date", "date/time"),
                                     VAR("v_prev_member", "string", "member_id"), VAR("v_is_dup", "integer", "IIF(member_id = v_prev_member, 1, 0)"),
                                     OUT("keep_row", "integer", "IIF(v_is_dup = 0, 1, 0)")]),
    T("FIL_FIRST_ROW", "Filter", [IN("keep_row", "integer")], filterCondition="keep_row = 1"),
    T("DDP_MASK", "Data Masking", [IN("email"), IN("phone"), IN("card_pan"), OUT("email_m", "string", None), OUT("phone_m", "string", None), OUT("card_m", "string", None)],
      maskingRules=[{"field": "email", "rule": "EMAIL_MASK", "keepFirstChars": 1, "keepDomain": True, "mask": "***"},
                    {"field": "phone", "rule": "PHONE_MASK", "keepLastDigits": 4, "format": "***-***-{last4}"},
                    {"field": "card_pan", "rule": "CREDIT_CARD_MASK", "keepLastDigits": 4, "format": "**** **** **** {last4}", "stripSpaces": True}]),
    T("EXP_MEMBER_OUT", "Expression", [IN("member_id"), IN("enrolled_date", "date/time"), IN("postal_code"), IN("country_code"), IN("status"), IN("tier_code"),
                                      OUT("loyalty_years", "integer", "FLOOR(MONTHS_BETWEEN(TO_DATE('2026-12-07'), enrolled_date) / 12)")]),
]
m2 = mapping("m_LO_MEMBER_MASKED",
             "Member master for analytics: standardize (mapplet), keep latest row per member, mask email/phone/card, dynamic rename of all strings to mem_*.",
             [ASOF], m2_t,
             [L("src_MEMBERS", "member_id", "mplt_STD_MEMBER_INST", "in_member"), L("mplt_STD_MEMBER_INST", "out_member", "SRT_MEMBER", "member_id"),
              L("SRT_MEMBER", "member_id", "EXP_FIRST_ROW", "member_id"), L("EXP_FIRST_ROW", "keep_row", "FIL_FIRST_ROW", "keep_row"),
              L("FIL_FIRST_ROW", "member_id", "DDP_MASK", "email"), L("DDP_MASK", "email_m", "EXP_MEMBER_OUT", "member_id"),
              L("EXP_MEMBER_OUT", "loyalty_years", "TGT_lo_member_masked", "loyalty_years")],
             targets=[{"name": "TGT_lo_member_masked", "connection": "UC_LOYALTY", "table": "lo_member_masked", "operation": "Truncate and Insert"}],
             sources=[{"name": "src_MEMBERS", "connection": "ADLS_RAW", "file": "members.csv", "format": "delimited", "delimiter": ",", "header": True}],
             mapplets=["mplt_STD_MEMBER"],
             dynamic_rules=[{"name": "prefix_strings", "include": {"dataTypes": ["string"]}, "action": "rename", "pattern": "mem_{name}", "appliesTo": "TGT_lo_member_masked"}])
w(f"{PROJ}/mappings/m_LO_MEMBER_MASKED.DTEMPLATE/mapping.json", m2)

# ============================================================ M3 m_LO_POINTS_EARN
m3_t = [
    T("JNR_MEMBER", "Joiner", [IN("member_id"), IN("mem_member_id"), IN("mem_tier_code")], joinType="Normal", masterSource="src_MEMBER_MASKED", joinCondition="member_id = mem_member_id"),
    T("LKP_TIER", "Lookup", [IN("tier_key"), OUT("multiplier", "decimal", None)], lookupTable="tier_rules", lookupCondition="tier_code = tier_key",
      multipleMatchPolicy="Return first row", returnPorts=["multiplier"], defaultValue=1.00),
    T("LKP_CAMPAIGN", "Lookup", [IN("category_clean"), IN("txn_date", "date/time"), OUT("campaign_id", "string", None), OUT("campaign_mult", "decimal", None)],
      lookupTable="campaigns", lookupSqlOverride="SELECT campaign_id, UPPER(TRIM(category)) AS category, start_date, end_date, campaign_mult FROM campaigns",
      lookupCondition="category = category_clean AND start_date <= txn_date AND (end_date IS NULL OR end_date >= txn_date)",
      multipleMatchPolicy="Return any value", returnPorts=["campaign_id", "campaign_mult"], defaultValue={"campaign_mult": 1.00}),
    T("EXP_EARN", "Expression", [IN("net_amount", "decimal"), IN("multiplier", "decimal"), IN("campaign_mult", "decimal"), IN("category_clean"),
                                OUT("earn_points", "decimal", "IIF(category_clean = 'GIFTCARD', 0, ROUND(net_amount * multiplier * campaign_mult, 0))")]),
    T("RTR_LINE", "Router", [IN("is_refund")], groups=[{"name": "EARN", "condition": "is_refund = 'N'"}, {"name": "REVERSAL", "condition": "is_refund = 'Y'"}],
      defaultGroup="DEFAULT"),
    T("EXP_EARN_ROW", "Expression", [IN("earn_points", "decimal"), OUT("ledger_type", "string", "'EARN'"), OUT("points", "decimal", "earn_points")]),
    T("EXP_REV_ROW", "Expression", [IN("earn_points", "decimal"), OUT("ledger_type", "string", "'REVERSAL'"), OUT("points", "decimal", "-earn_points")]),
    T("EXP_REDEEM", "Expression", [IN("points_used", "integer"), OUT("ledger_type", "string", "'REDEEM'"), OUT("points", "decimal", "-points_used")]),
    T("UNI_LEDGER", "Union", [], unionMode="by name", groups=["EXP_EARN_ROW", "EXP_REV_ROW", "EXP_REDEEM"]),
    T("SRT_LEDGER", "Sorter", [IN("ledger_ts", "date/time"), IN("txn_id"), IN("line_no", "integer"), IN("ledger_type"), IN("redeem_id")],
      sortKeys=[{"field": "ledger_ts"}, {"field": "txn_id"}, {"field": "line_no"}, {"field": "ledger_type"}, {"field": "redeem_id"}]),
    T("SEQ_LEDGER", "Sequence Generator", [OUT("ledger_id", "bigint", None)], startValue=1, increment=1, connectedTo="SRT_LEDGER"),
]
m3_links = [L("src_lo_stg_txn_line", "member_id", "JNR_MEMBER", "member_id"), L("src_MEMBER_MASKED", "mem_member_id", "JNR_MEMBER", "mem_member_id"),
            L("JNR_MEMBER", "mem_tier_code", "LKP_TIER", "tier_key"), L("JNR_MEMBER", "txn_date", "LKP_CAMPAIGN", "txn_date"),
            L("LKP_TIER", "multiplier", "LKP_CAMPAIGN", "category_clean"), L("LKP_CAMPAIGN", "campaign_mult", "EXP_EARN", "campaign_mult"),
            L("EXP_EARN", "earn_points", "RTR_LINE", "is_refund"), L("RTR_LINE", "EARN", "EXP_EARN_ROW", "earn_points"),
            L("RTR_LINE", "REVERSAL", "EXP_REV_ROW", "earn_points"), L("src_lo_stg_redemption", "points_used", "EXP_REDEEM", "points_used"),
            L("UNI_LEDGER", "combined", "SRT_LEDGER", "ledger_ts"), L("SRT_LEDGER", "sorted", "SEQ_LEDGER", "ledger_id")]
m3 = mapping("m_LO_POINTS_EARN",
             "Points ledger: tier multiplier (lookup), campaign multiplier by date range (lookup, Return any), router EARN/REVERSAL, redemptions as REDEEM debits, union by name, sequence on the sorted rows.",
             [], m3_t, m3_links,
             targets=[{"name": "TGT_lo_points_ledger", "connection": "UC_LOYALTY", "table": "lo_points_ledger", "operation": "Truncate and Insert"}],
             sources=[{"name": "src_lo_stg_txn_line", "connection": "UC_LOYALTY", "table": "lo_stg_txn_line"},
                      {"name": "src_lo_stg_redemption", "connection": "UC_LOYALTY", "table": "lo_stg_redemption"},
                      {"name": "src_MEMBER_MASKED", "connection": "UC_LOYALTY", "table": "lo_member_masked"}])
w(f"{PROJ}/mappings/m_LO_POINTS_EARN.DTEMPLATE/mapping.json", m3)

# ============================================================ M4 m_LO_TIER_REQUAL
m4_t = [
    T("EXP_SIGNED", "Expression", [IN("net_amount", "decimal"), IN("is_refund"), IN("txn_ts", "date/time"),
                                  OUT("signed_net", "decimal", "IIF(is_refund = 'Y', -net_amount, net_amount)"),
                                  OUT("txn_date", "date/time", "TO_DATE(TO_CHAR(txn_ts, 'YYYY-MM-DD'), 'YYYY-MM-DD')")]),
    T("FIL_12M", "Filter", [IN("txn_date", "date/time")], filterCondition="txn_date > ADD_TO_DATE(TO_DATE($$AS_OF, 'YYYY-MM-DD'), 'MM', -12) AND txn_date <= TO_DATE($$AS_OF, 'YYYY-MM-DD')"),
    T("AGG_SPEND", "Aggregator", [IN("member_id"), IN("signed_net", "decimal"), OUT("spend_12m", "decimal", "SUM(signed_net)")], groupBy=["member_id"]),
    T("JNR_MASTER", "Joiner", [IN("mem_member_id"), IN("member_id"), IN("spend_12m", "decimal")], joinType="Detail Outer", masterSource="src_MEMBER_MASKED",
      joinCondition="mem_member_id = member_id", note="Detail Outer: keeps ALL master rows (members without spend get NULL, then 0)"),
    T("EXP_SPEND0", "Expression", [IN("spend_12m", "decimal"), OUT("spend_12m_0", "decimal", "NVL(spend_12m, 0)")]),
    T("LKP_TIER_RANGE", "Lookup", [IN("spend_12m_0", "decimal"), OUT("tier_code", "string", None), OUT("tier_min", "decimal", None)],
      lookupTable="tier_rules", lookupCondition="min_spend <= spend_12m_0 AND (max_spend > spend_12m_0 OR max_spend IS NULL)",
      multipleMatchPolicy="Report error", returnPorts=["tier_code", "min_spend"]),
    T("EXP_REQUAL", "Expression", [IN("tier_code"), IN("tier_src"), OUT("requal_flag", "string", "IIF(NVL(tier_code, '~') != NVL(tier_src, '~'), 'Y', 'N')")]),
    T("RNK_TOP2", "Rank", [IN("member_id"), IN("tier_code"), IN("spend_12m_0", "decimal"), OUT("rank_index", "integer", None)],
      rankType="Top", topBottomNumber=2, groupBy=["tier_code"], rankOn="spend_12m_0", rankOrder="DESC", ties="include all tied rows (RANK)"),
]
m4_links = [L("src_lo_stg_txn_line", "txn_ts", "EXP_SIGNED", "txn_ts"), L("EXP_SIGNED", "txn_date", "FIL_12M", "txn_date"),
            L("FIL_12M", "member_id", "AGG_SPEND", "member_id"), L("AGG_SPEND", "spend_12m", "JNR_MASTER", "spend_12m"),
            L("JNR_MASTER", "spend_12m", "EXP_SPEND0", "spend_12m"), L("EXP_SPEND0", "spend_12m_0", "LKP_TIER_RANGE", "spend_12m_0"),
            L("LKP_TIER_RANGE", "tier_code", "EXP_REQUAL", "tier_code"), L("EXP_REQUAL", "requal_flag", "TGT_lo_member_tier", "requal_flag"),
            L("LKP_TIER_RANGE", "tier_code", "RNK_TOP2", "tier_code"), L("RNK_TOP2", "rank_index", "TGT_lo_tier_top_spenders", "rank_in_tier")]
m4 = mapping("m_LO_TIER_REQUAL",
             "Tier requalification on 12-month rolling signed spend (refunds negative). Range lookup (Report error), Rank top 2 per tier with ties.",
             [ASOF], m4_t, m4_links,
             targets=[{"name": "TGT_lo_member_tier", "connection": "UC_LOYALTY", "table": "lo_member_tier", "operation": "Truncate and Insert"},
                      {"name": "TGT_lo_tier_top_spenders", "connection": "UC_LOYALTY", "table": "lo_tier_top_spenders", "operation": "Truncate and Insert"}],
             sources=[{"name": "src_lo_stg_txn_line", "connection": "UC_LOYALTY", "table": "lo_stg_txn_line"},
                      {"name": "src_MEMBER_MASKED", "connection": "UC_LOYALTY", "table": "lo_member_masked"}])
w(f"{PROJ}/mappings/m_LO_TIER_REQUAL.DTEMPLATE/mapping.json", m4)

# ============================================================ M5 m_LO_POINTS_EXPIRY (FIFO expiry + fraud self-join)
m5_t = [
    T("AGG_DEBIT", "Aggregator", [IN("member_id"), IN("points", "decimal"), OUT("debit_total", "decimal", "SUM(IIF(points < 0, -points, 0))"),
                                  OUT("earned_total", "decimal", "SUM(IIF(ledger_type = 'EARN', points, 0))")], groupBy=["member_id"]),
    T("JNR_DEBIT", "Joiner", [IN("member_id"), IN("debit_total", "decimal")], joinType="Normal", masterSource="AGG_DEBIT", joinCondition="member_id = member_id_m"),
    T("EXP_FIFO", "Expression", [IN("member_id"), IN("ledger_type"), IN("earn_date", "date/time"), IN("ledger_id", "bigint"), IN("points", "decimal"), IN("debit_total", "decimal"),
                                VAR("v_member_chg", "integer", "IIF(member_id != v_prev_member, 1, 0)"),
                                VAR("v_prev_member", "string", "member_id"),
                                VAR("v_cum_before", "decimal", "IIF(v_member_chg = 1, 0, v_cum_before + IIF(ledger_type = 'EARN', points, 0))"),
                                OUT("consumed", "decimal", "MIN(MAX(debit_total - v_cum_before, 0), points)"),
                                OUT("remaining", "decimal", "points - consumed"),
                                OUT("expires_on", "date/time", "ADD_TO_DATE(earn_date, 'MM', 12)"),
                                OUT("is_expired", "integer", "IIF(expires_on <= TO_DATE($$AS_OF, 'YYYY-MM-DD'), 1, 0)")],
      note="variable ports keep state across rows: input must be sorted by member_id, earn_date, ledger_id (SRT_LOTS)"),
    T("SRT_LOTS", "Sorter", [IN("member_id"), IN("earn_date", "date/time"), IN("ledger_id", "bigint")],
      sortKeys=[{"field": "member_id"}, {"field": "earn_date"}, {"field": "ledger_id"}]),
    T("AGG_EXPIRY", "Aggregator", [IN("member_id"), IN("remaining", "decimal"), IN("is_expired", "integer"), IN("earned_flag"),
                                  OUT("points_expired", "decimal", "SUM(IIF(is_expired = 1, remaining, 0))"),
                                  OUT("points_balance", "decimal", "SUM(IIF(is_expired = 0, remaining, 0))"),
                                  OUT("lots_expired", "integer", "COUNT(IIF(is_expired = 1 AND remaining > 0, 1, NULL))")], groupBy=["member_id"]),
    # fraud: self join on the redemption rows, 24 hour window (inclusive of simultaneous redemptions)
    T("JNR_SELF_24H", "Joiner", [IN("redeem_id"), IN("member_id"), IN("redeem_ts", "date/time"), IN("m_redeem_ts", "date/time")], joinType="Normal",
      joinCondition="member_id = m_member_id AND m_redeem_ts BETWEEN ADD_TO_DATE(redeem_ts, 'HH', -24) AND redeem_ts"),
    T("AGG_24H", "Aggregator", [IN("redeem_id"), IN("member_id"), IN("redeem_ts", "date/time"), OUT("redemptions_24h", "integer", "COUNT(m_redeem_id)")], groupBy=["redeem_id", "member_id", "redeem_ts"]),
    T("EXP_FRAUD", "Expression", [IN("redemptions_24h", "integer"), OUT("fraud_flag", "string", "IIF(redemptions_24h > 3, 'Y', 'N')")]),
]
m5_links = [L("src_lo_points_ledger", "member_id", "AGG_DEBIT", "member_id"), L("AGG_DEBIT", "debit_total", "JNR_DEBIT", "debit_total"),
            L("src_lo_points_ledger", "member_id", "SRT_LOTS", "member_id"), L("SRT_LOTS", "sorted", "EXP_FIFO", "member_id"),
            L("JNR_DEBIT", "joined", "EXP_FIFO", "debit_total"), L("EXP_FIFO", "remaining", "AGG_EXPIRY", "remaining"),
            L("AGG_EXPIRY", "points_expired", "TGT_lo_points_expiry", "points_expired"),
            L("src_lo_stg_redemption", "redeem_id", "JNR_SELF_24H", "redeem_id"), L("JNR_SELF_24H", "joined", "AGG_24H", "redeem_id"),
            L("AGG_24H", "redemptions_24h", "EXP_FRAUD", "redemptions_24h"), L("EXP_FRAUD", "fraud_flag", "TGT_lo_fraud_flag", "fraud_flag")]
m5 = mapping("m_LO_POINTS_EXPIRY",
             "Points expiry: FIFO consumption of lots (variable ports, sorted input), 12-month expiry. Fraud flag: >3 redemptions per member in any 24h window (self join).",
             [ASOF], m5_t, m5_links,
             targets=[{"name": "TGT_lo_points_expiry", "connection": "UC_LOYALTY", "table": "lo_points_expiry", "operation": "Truncate and Insert"},
                      {"name": "TGT_lo_fraud_flag", "connection": "UC_LOYALTY", "table": "lo_fraud_flag", "operation": "Truncate and Insert"}],
             sources=[{"name": "src_lo_points_ledger", "connection": "UC_LOYALTY", "table": "lo_points_ledger"},
                      {"name": "src_lo_stg_redemption", "connection": "UC_LOYALTY", "table": "lo_stg_redemption"}])
w(f"{PROJ}/mappings/m_LO_POINTS_EXPIRY.DTEMPLATE/mapping.json", m5)

# ============================================================ M6 m_LO_MEMBER_SCD2
m6_t = [
    T("mplt_STD_MEMBER_INST", "Mapplet", [], mapplet="mplt_STD_MEMBER"),
    T("SRT_MEMBER", "Sorter", [IN("member_id"), IN("updated_at", "date/time")], sortKeys=[{"field": "member_id"}, {"field": "updated_at", "direction": "DESC"}]),
    T("FIL_LATEST", "Filter", [IN("keep_row", "integer")], filterCondition="keep_row = 1"),
    T("EXP_HASH", "Expression", [IN("tier_code"), IN("postal_code"), IN("email"),
                                OUT("tracked_hash", "string", "MD5(CONCAT(NVL(tier_code, ''), '|', NVL(postal_code, ''), '|', NVL(email, '')))")]),
    T("LKP_DIM_CURRENT", "Lookup", [IN("member_id"), OUT("dim_key", "bigint", None), OUT("dim_hash", "string", None)], lookupTable="dim_member",
      lookupSqlOverride="SELECT member_key, member_id, MD5(CONCAT(NVL(tier_code, ''), '|', NVL(postal_code, ''), '|', NVL(email, ''))) AS dim_hash FROM dim_member WHERE current_flag = 'Y'",
      lookupCondition="member_id = member_id", multipleMatchPolicy="Return last row"),
    T("EXP_CHANGE", "Expression", [IN("dim_key", "bigint"), IN("dim_hash"), IN("tracked_hash"),
                                  OUT("change_flag", "string", "IIF(ISNULL(dim_key), 'NEW', IIF(dim_hash != tracked_hash, 'CHANGED', 'NOCHANGE'))")]),
    T("RTR_CHANGE", "Router", [IN("change_flag")], groups=[{"name": "NEW_VERSION", "condition": "change_flag = 'NEW' OR change_flag = 'CHANGED'"},
                                                       {"name": "EXPIRE", "condition": "change_flag = 'CHANGED'"}], defaultGroup="NOCHANGE"),
    T("SEQ_DIM_KEY", "Sequence Generator", [OUT("member_key", "bigint", None)], startValue="$$DIM_MAX_KEY", increment=1, connectedTo="RTR_CHANGE.NEW_VERSION"),
    T("UPD_NEW", "Update Strategy", [IN("member_key", "bigint")], strategy="DD_INSERT"),
    T("UPD_EXPIRE", "Update Strategy", [IN("dim_key", "bigint")], strategy="DD_UPDATE", setValues={"valid_to": "TO_DATE($$AS_OF) - 1", "current_flag": "'N'"}),
]
m6 = mapping("m_LO_MEMBER_SCD2",
             "Member dimension SCD2 on tier, postal code, email (MD5 change detection). NEW/CHANGED get new versions; CHANGED expire the current row. Sequence on the new-version path.",
             [ASOF, {"name": "$$DIM_MAX_KEY", "type": "IN", "datatype": "bigint", "defaultValue": "769"}], m6_t,
             [L("src_MEMBERS", "member_id", "mplt_STD_MEMBER_INST", "in_member"), L("mplt_STD_MEMBER_INST", "out_member", "SRT_MEMBER", "member_id"),
              L("SRT_MEMBER", "member_id", "FIL_LATEST", "keep_row"), L("FIL_LATEST", "member_id", "EXP_HASH", "tier_code"),
              L("FIL_LATEST", "member_id", "LKP_DIM_CURRENT", "member_id"), L("EXP_HASH", "tracked_hash", "EXP_CHANGE", "tracked_hash"),
              L("LKP_DIM_CURRENT", "dim_key", "EXP_CHANGE", "dim_key"), L("EXP_CHANGE", "change_flag", "RTR_CHANGE", "change_flag"),
              L("RTR_CHANGE", "NEW_VERSION", "SEQ_DIM_KEY", "member_key"), L("SEQ_DIM_KEY", "member_key", "UPD_NEW", "member_key"),
              L("RTR_CHANGE", "EXPIRE", "UPD_EXPIRE", "dim_key"), L("UPD_NEW", "member_key", "TGT_dim_member", "member_key"),
              L("UPD_EXPIRE", "dim_key", "TGT_dim_member", "member_key")],
             targets=[{"name": "TGT_dim_member", "connection": "UC_LOYALTY", "table": "dim_member", "operation": "Update as Update", "updateKeys": ["member_key"]}],
             sources=[{"name": "src_MEMBERS", "connection": "ADLS_RAW", "file": "members.csv", "format": "delimited", "delimiter": ",", "header": True}],
             mapplets=["mplt_STD_MEMBER"])
w(f"{PROJ}/mappings/m_LO_MEMBER_SCD2.DTEMPLATE/mapping.json", m6)

# ============================================================ M7 m_LO_MEMBER_SUMMARY (Hierarchy Builder JSON, REST enrich)
m7_t = [
    T("JNR_EXPIRY", "Joiner", [IN("member_id"), IN("tier_code"), IN("points_balance", "decimal"), IN("points_expired", "decimal")], joinType="Detail Outer",
      masterSource="src_lo_member_tier", joinCondition="member_id = exp_member_id"),
    T("LKP_OFFERS", "Lookup", [IN("tier_code"), OUT("offer_id", "string", None)], lookupTable="partner_offers", lookupCondition="tier_code = tier_code_o",
      multipleMatchPolicy="Return all rows", returnPorts=["offer_id"]),
    T("AGG_OFFERS", "Aggregator", [IN("member_id"), IN("offer_id"), OUT("offers_count", "integer", "COUNT(offer_id)"),
                                  OUT("offers_json_list", "string", "COLLECT_LIST_SORTED(offer_id)")], groupBy=["member_id"]),
    T("WS_TIER_API", "Web Services Consumer", [IN("member_id"), OUT("api_tier_code", "string", None)],
      endpoint="https://tier-api.internal.example/v1/members/{member_id}/tier", method="GET", note="REST enrichment: MANUAL in conversion, mock table tier_api_mock in test"),
    T("EXP_MISMATCH", "Expression", [IN("api_tier_code"), IN("tier_code"), OUT("tier_mismatch", "string", "IIF(NOT ISNULL(api_tier_code) AND api_tier_code != tier_code, 'Y', 'N')")]),
    T("HB_SUMMARY", "Hierarchy Builder", [IN("member_id"), IN("tier_code"), IN("points_balance", "decimal"), IN("points_expired", "decimal"), IN("offers_json_list")],
      outputFormat="JSON", root="member", children=[{"name": "points", "fields": ["points_balance", "points_expired"]}, {"name": "offers", "fields": ["offers_json_list"]}],
      outputField="summary_json"),
]
m7 = mapping("m_LO_MEMBER_SUMMARY",
             "One JSON summary per member (Hierarchy Builder): tier, points balance/expired, partner offers (Return all lookup), REST tier enrichment with mismatch flag.",
             [], m7_t,
             [L("src_lo_member_tier", "member_id", "JNR_EXPIRY", "member_id"), L("src_lo_points_expiry", "member_id", "JNR_EXPIRY", "exp_member_id"),
              L("JNR_EXPIRY", "tier_code", "LKP_OFFERS", "tier_code"), L("LKP_OFFERS", "offer_id", "AGG_OFFERS", "offer_id"),
              L("AGG_OFFERS", "member_id", "WS_TIER_API", "member_id"), L("WS_TIER_API", "api_tier_code", "EXP_MISMATCH", "api_tier_code"),
              L("EXP_MISMATCH", "tier_mismatch", "HB_SUMMARY", "member_id"), L("HB_SUMMARY", "summary_json", "TGT_lo_member_summary", "summary_json")],
             targets=[{"name": "TGT_lo_member_summary", "connection": "UC_LOYALTY", "table": "lo_member_summary", "operation": "Truncate and Insert"}],
             sources=[{"name": "src_lo_member_tier", "connection": "UC_LOYALTY", "table": "lo_member_tier"},
                      {"name": "src_lo_points_expiry", "connection": "UC_LOYALTY", "table": "lo_points_expiry"},
                      {"name": "src_partner_offers", "connection": "UC_LOYALTY", "table": "partner_offers"}])
w(f"{PROJ}/mappings/m_LO_MEMBER_SUMMARY.DTEMPLATE/mapping.json", m7)

# ============================================================ mapping tasks (.MTT): in-out params, runtime env, error handling
def MTT(name, mapping_name, in_out=None, params=None, on_error="Stop", truncate=True):
    return {"@type": "mappingTask", "name": name, "mapping": mapping_name, "projectPath": PROJ, "runtimeEnvironment": "Serverless_Loyalty_Prod",
            "agentGroup": "serverless", "inOutParameters": in_out or [], "inputParameters": params or [],
            "sessionOptions": {"targetTruncate": truncate, "errorHandling": on_error, "stopOnErrorRows": 0},
            "preSQL": [], "postSQL": [], "createdBy": "daphne.koch"}

w(f"{PROJ}/mappingTasks/mt_load_events.MTT", MTT("mt_load_events", "m_LO_EVENTS_FLATTEN",
  in_out=[{"name": "$$LastRunTime", "value": "2026-10-31 00:00:00", "persisted": True}], on_error="Ignore", truncate=False))
w(f"{PROJ}/mappingTasks/mt_member_masked.MTT", MTT("mt_member_masked", "m_LO_MEMBER_MASKED", params=[{"name": "$$AS_OF", "source": "taskflow.p_as_of"}]))
w(f"{PROJ}/mappingTasks/mt_member_scd2.MTT", MTT("mt_member_scd2", "m_LO_MEMBER_SCD2", params=[{"name": "$$AS_OF", "source": "taskflow.p_as_of"}, {"name": "$$DIM_MAX_KEY", "value": "769"}], truncate=False))
w(f"{PROJ}/mappingTasks/mt_points_earn.MTT", MTT("mt_points_earn", "m_LO_POINTS_EARN"))
w(f"{PROJ}/mappingTasks/mt_tier_requal.MTT", MTT("mt_tier_requal", "m_LO_TIER_REQUAL", params=[{"name": "$$AS_OF", "source": "taskflow.p_as_of"}]))
w(f"{PROJ}/mappingTasks/mt_points_expiry.MTT", MTT("mt_points_expiry", "m_LO_POINTS_EXPIRY", params=[{"name": "$$AS_OF", "source": "taskflow.p_as_of"}], on_error="Custom"))
w(f"{PROJ}/mappingTasks/mt_member_summary.MTT", MTT("mt_member_summary", "m_LO_MEMBER_SUMMARY"))

# ============================================================ taskflows (XML)
def step(parent, tag, **attrs):
    el = ET.SubElement(parent, tag)
    for k, v in attrs.items():
        el.set(k, str(v))
    return el

def taskflow_xml(name, inputs, steps_fn):
    root = ET.Element("taskflow", {"name": name, "projectPath": PROJ, "xmlns": "http://www.informatica.com/cloud/taskflow/v2"})
    ins = ET.SubElement(root, "inputParameters")
    for n, v in inputs:
        step(ins, "parameter", name=n, defaultValue=v, type="string")
    steps_fn(root)
    return minidom.parseString(ET.tostring(root)).toprettyxml(indent="  ")

def tf_main(root):
    s = ET.SubElement(root, "steps")
    step(s, "start", id="start")
    step(s, "task", id="mt_load_events", task="mt_load_events", onError="Ignore")
    step(s, "task", id="mt_member_masked", task="mt_member_masked", onError="Stop")
    step(s, "task", id="mt_member_scd2", task="mt_member_scd2", onError="Stop")
    step(s, "decision", id="dec_events_loaded", expression="$mt_load_events.output.Success_Target_Rows > 0",
         trueBranch="mt_points_earn", falseBranch="jump_skip_to_notify")
    step(s, "task", id="mt_points_earn", task="mt_points_earn", onError="Stop")
    step(s, "task", id="mt_points_expiry", task="mt_points_expiry", onError="Custom", customErrorStep="cmd_log_error")
    step(s, "subtaskflow", id="stf_TIER_AND_SUMMARY", taskflow="stf_TIER_AND_SUMMARY", inputMap="p_as_of=$p_as_of", onError="Stop")
    step(s, "wait", id="wt_join_all", waitFor="mt_member_scd2,stf_TIER_AND_SUMMARY,mt_points_expiry")
    step(s, "command", id="cmd_touch_done", command="touch /Volumes/loyalty/landing/done/LO_DAILY.done", onError="Stop")
    step(s, "command", id="cmd_log_error", command="echo 'loyalty daily: expiry failed' >> /Volumes/loyalty/landing/logs/err.log", onError="Ignore")
    step(s, "jump", id="jump_skip_to_notify", target="ntf_done")
    step(s, "notification", id="ntf_done", channel="email", to="loyalty-ops@example.com", template="LO daily finished")
    step(s, "end", id="end")
    fl = ET.SubElement(root, "fileListener")
    fl.set("directory", "/Volumes/loyalty/landing/incoming/events/")
    fl.set("pattern", "loyalty_events_*.json")
    fl.set("triggerOn", "arrival")
    fl.set("onFire", "start")
    ET.SubElement(root, "runtimeEnvironment").text = "Serverless_Loyalty_Prod"

def tf_sub(root):
    s = ET.SubElement(root, "steps")
    step(s, "start", id="start")
    step(s, "task", id="mt_tier_requal", task="mt_tier_requal", onError="Stop", inputMap="p_as_of=$p_as_of")
    step(s, "task", id="mt_member_summary", task="mt_member_summary", onError="Stop")
    step(s, "end", id="end")
    ET.SubElement(root, "runtimeEnvironment").text = "Serverless_Loyalty_Prod"

w(f"{PROJ}/taskflows/tf_LO_LOYALTY_DAILY.TASKFLOW.xml", taskflow_xml("tf_LO_LOYALTY_DAILY", [("p_as_of", "2026-12-07")], tf_main), xml=True)
w(f"{PROJ}/taskflows/stf_TIER_AND_SUMMARY.TASKFLOW.xml", taskflow_xml("stf_TIER_AND_SUMMARY", [("p_as_of", "2026-12-07")], tf_sub), xml=True)

# ============================================================ connections, export manifest
w(f"{PROJ}/connections/connections.json", {"connections": [
    {"name": "ADLS_RAW", "type": "Flat File", "location": "/Volumes/daphnedemos_catalog/mig_cx_infa_03/raw/src"},
    {"name": "UC_LOYALTY", "type": "Databricks", "catalog": "daphnedemos_catalog", "schema": "mig_cx_infa_03"}]})
w(f"{PROJ}/runtimeEnvironments.json", {"runtimeEnvironments": [{"name": "Serverless_Loyalty_Prod", "agentGroup": "serverless", "timeZone": "Europe/Berlin"}]})

manifest_assets = []
for root_dir, _, files in os.walk(os.path.join(SRC, "Explore")):
    for fn in files:
        rel = os.path.relpath(os.path.join(root_dir, fn), SRC)
        manifest_assets.append({"path": rel, "type": fn.split(".")[-1] if "." in fn else "json"})
w("exportMetadata.v2.json", {"exportVersion": "2", "organizationId": ORG_ID, "exportedFrom": "IDMC (reconstructed, see LEARNINGS)",
                              "projects": [{"name": "LOYALTY_PROJ", "folders": ["Loyalty"]}],
                              "assets": sorted(manifest_assets, key=lambda a: a["path"]),
                              "exportOptions": {"includeDependencies": True, "includeConnections": "masked"}})
print("wrote", SRC, "files:", len(manifest_assets) + 1)
