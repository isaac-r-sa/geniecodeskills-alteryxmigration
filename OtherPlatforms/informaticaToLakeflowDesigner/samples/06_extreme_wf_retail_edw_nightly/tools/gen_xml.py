#!/usr/bin/env python3
"""
POWERMART export for the workflow wf_RETAIL_EDW_NIGHTLY: 4 interdependent mappings, a reusable mapplet,
a reusable Expression, a decision gate, an email task and a parameter file.

  s_m_STG_SALES ─┐
                 ├─> dec_DQ_GATE ──TRUE──> s_m_FACT_SALES ──> s_m_AGG_STORE_KPI
  s_m_DIM_CUSTOMER_SCD1 ─┘            └─FALSE─> eml_DQ_FAILED

m_STG_SALES            3 SQs (source filters) -> 3 Expressions (2 timestamp formats, epoch, REG_MATCH/REG_EXTRACT)
                       -> Union (3 groups) -> Joiner MASTER OUTER with order lines (SQL override, overridden again
                       in the session) -> Lookup with range condition + Use Last Value + SQL override ORDER BY
                       -> 4 chained unconnected :LKP calls (FX fallback over weekends/holidays) -> Router with
                       5 overlapping error groups + DEFAULT -> 4 error-target instances + staging target,
                       SETMAXVARIABLE persistent variable
m_DIM_CUSTOMER_SCD1    mapplet MPLT_STD_CUSTOMER (INITCAP, DECODE, REPLACESTR, REG_REPLACE, TO_DATE) -> MD5 hash
                       -> Lookup on the target -> Router INSERT/UPDATE -> Sequence on the insert path only
                       (persisted Current Value) -> 2 Update Strategies -> DIM_CUSTOMER (Update else Insert)
                       + CUSTOMER_PROFILE; reusable EXP_R_AUDIT
m_FACT_SALES           reads STG_SALES_LINE (m_STG_SALES) + DIM_CUSTOMER (m_DIM_CUSTOMER_SCD1) -> Sorter
                       -> Lookup -> Expression with row-order-dependent variable ports (running total,
                       order sequence, previous key) -> Sequence -> FACT_SALES; Aggregator (sorted input,
                       conditional aggregates, MEDIAN, last-row pass-through) -> AGG_CUSTOMER_MONTH;
                       Aggregator -> Rank top 3 -> TOP_PRODUCTS_MONTH
m_AGG_STORE_KPI        reads FACT_SALES (m_FACT_SALES) -> Aggregator by quarter; Normalizer (OCCURS 4, GCID)
                       on wide targets -> Joiner FULL OUTER -> Expression (DECODE(TRUE..)) -> Lookup
                       -> STORE_QUARTER_KPI; Filter -> Rank bottom 2 -> STORE_WATCHLIST
"""
import os
import sys
from xml.sax.saxutils import quoteattr

OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
os.makedirs(OUT, exist_ok=True)

N, S, D = "decimal", "string", "date/time"
SRC = {
    "ORDERS_WEB": [("WEB_ORDER_ID", "number", 10, 0), ("CUSTOMER_NO", "number", 10, 0), ("ORDER_TS_TXT", "varchar2", 25, 0),
                   ("CURRENCY", "varchar2", 3, 0), ("PROMO_CODE", "varchar2", 30, 0), ("ORDER_STATUS", "varchar2", 15, 0)],
    "ORDERS_STORE": [("STORE_ID", "number", 10, 0), ("RECEIPT_NO", "number", 10, 0), ("SALE_DATE", "date", 19, 0),
                     ("CUSTOMER_REF", "varchar2", 12, 0), ("CURRENCY", "varchar2", 3, 0), ("RECEIPT_STATUS", "varchar2", 10, 0)],
    "ORDERS_APP": [("APP_ORDER_ID", "number", 10, 0), ("CUST", "number", 10, 0), ("EPOCH_S", "number", 12, 0),
                   ("CCY", "varchar2", 3, 0), ("IS_TEST", "char", 1, 0)],
    "ORDER_LINES": [("CHANNEL_CD", "varchar2", 5, 0), ("ORDER_NO", "number", 10, 0), ("LINE_NO", "number", 5, 0),
                    ("PRODUCT_ID", "number", 10, 0), ("QTY", "number", 10, 0), ("UNIT_PRICE", "number", 12, 2), ("DISC_PCT", "number", 5, 2)],
    "PRODUCT_VERSIONS": [("PRODUCT_ID", "number", 10, 0), ("VERSION_NO", "number", 3, 0), ("PRODUCT_NAME", "varchar2", 80, 0),
                         ("CATEGORY", "varchar2", 30, 0), ("LIST_PRICE", "number", 12, 2), ("STD_COST", "number", 12, 2),
                         ("VALID_FROM", "date", 19, 0), ("VALID_TO", "date", 19, 0)],
    "FX_RATES": [("FROM_CCY", "varchar2", 3, 0), ("RATE_DATE", "date", 19, 0), ("RATE_TO_EUR", "number", 12, 6)],
    "CUSTOMERS": [("CUST_ID", "number", 10, 0), ("FIRST_NM", "varchar2", 40, 0), ("LAST_NM", "varchar2", 40, 0),
                  ("EMAIL_ADDR", "varchar2", 120, 0), ("COUNTRY_TXT", "varchar2", 20, 0), ("SEGMENT_CD", "varchar2", 10, 0),
                  ("PHONE", "varchar2", 25, 0), ("CREATED_YYYYMMDD", "varchar2", 8, 0)],
    "DIM_CUSTOMER": [("CUSTOMER_SK", "number", 10, 0), ("CUSTOMER_ID", "number", 10, 0), ("EMAIL", "varchar2", 120, 0),
                     ("SEGMENT", "varchar2", 20, 0), ("COUNTRY", "varchar2", 2, 0), ("LAST_UPDATE_DT", "date", 19, 0),
                     ("ETL_BATCH_ID", "varchar2", 30, 0)],
    "STG_SALES_LINE": [("ORDER_KEY", "varchar2", 20, 0), ("CHANNEL", "varchar2", 5, 0), ("ORDER_NO", "number", 10, 0), ("LINE_NO", "number", 5, 0),
                       ("CUSTOMER_ID", "number", 10, 0), ("STORE_ID", "number", 10, 0), ("ORDER_DATE", "date", 19, 0),
                       ("PRODUCT_ID", "number", 10, 0), ("PRODUCT_VERSION", "number", 3, 0), ("PRODUCT_NAME", "varchar2", 80, 0),
                       ("CATEGORY", "varchar2", 30, 0), ("QTY", "number", 10, 0), ("NET_AMOUNT", "number", 14, 2),
                       ("CURRENCY", "varchar2", 3, 0), ("FX_RATE", "number", 12, 6), ("AMOUNT_EUR", "number", 14, 2),
                       ("MARGIN_EUR", "number", 14, 2), ("HIGH_VALUE_FLAG", "char", 1, 0), ("PROMO", "varchar2", 30, 0), ("LOAD_DATE", "date", 19, 0)],
    "FACT_SALES": [("FACT_SK", "number", 12, 0), ("ORDER_KEY", "varchar2", 20, 0), ("LINE_NO", "number", 5, 0), ("CUSTOMER_SK", "number", 10, 0),
                   ("CUSTOMER_ID", "number", 10, 0), ("ORDER_DATE", "date", 19, 0), ("CHANNEL", "varchar2", 5, 0), ("STORE_ID", "number", 10, 0),
                   ("PRODUCT_ID", "number", 10, 0), ("CATEGORY", "varchar2", 30, 0), ("QTY", "number", 10, 0), ("AMOUNT_EUR", "number", 14, 2),
                   ("MARGIN_EUR", "number", 14, 2), ("CUM_SPEND_EUR", "number", 16, 2), ("CUST_ORDER_SEQ", "number", 6, 0),
                   ("LOYALTY_TIER", "varchar2", 6, 0), ("ETL_BATCH_ID", "varchar2", 30, 0)],
    "STORES": [("STORE_ID", "number", 10, 0), ("STORE_NAME", "varchar2", 40, 0), ("REGION", "varchar2", 10, 0)],
    "STORE_TARGETS": [("STORE_ID", "number", 10, 0), ("FISCAL_YEAR", "number", 4, 0), ("TGT_Q1", "number", 12, 2),
                      ("TGT_Q2", "number", 12, 2), ("TGT_Q3", "number", 12, 2), ("TGT_Q4", "number", 12, 2)],
}
PCT = {"number": N, "varchar2": S, "char": S, "date": D}
TGT = {
    "ERR_SALES_LINE": [("ERROR_CODE", "varchar2", 20, 0), ("CHANNEL", "varchar2", 5, 0), ("ORDER_NO", "number", 10, 0), ("LINE_NO", "number", 5, 0),
                       ("PRODUCT_ID", "number", 10, 0), ("LOAD_DATE", "date", 19, 0)],
    "STG_SALES_LINE": SRC["STG_SALES_LINE"],
    "DIM_CUSTOMER": SRC["DIM_CUSTOMER"],
    "CUSTOMER_PROFILE": [("CUSTOMER_ID", "number", 10, 0), ("FULL_NAME", "varchar2", 90, 0), ("PHONE", "varchar2", 20, 0), ("CREATED_DT", "date", 19, 0)],
    "FACT_SALES": SRC["FACT_SALES"],
    "AGG_CUSTOMER_MONTH": [("CUSTOMER_SK", "number", 10, 0), ("CUSTOMER_ID", "number", 10, 0), ("MONTH_KEY", "varchar2", 7, 0),
                           ("REVENUE_EUR", "number", 16, 2), ("ORDERS", "number", 6, 0), ("LINES_WEB", "number", 6, 0),
                           ("HIGH_VALUE_LINES", "number", 6, 0), ("MEDIAN_LINE_EUR", "number", 14, 2), ("TIER_AT_MONTH_END", "varchar2", 6, 0),
                           ("SEGMENT", "varchar2", 20, 0)],
    "TOP_PRODUCTS_MONTH": [("CATEGORY", "varchar2", 30, 0), ("MONTH_KEY", "varchar2", 7, 0), ("PRODUCT_ID", "number", 10, 0),
                           ("REVENUE_EUR", "number", 16, 2), ("QTY", "number", 10, 0), ("RANK_NO", "number", 3, 0)],
    "STORE_QUARTER_KPI": [("STORE_ID", "number", 10, 0), ("STORE_NAME", "varchar2", 40, 0), ("REGION", "varchar2", 10, 0), ("FISCAL_YEAR", "number", 4, 0),
                          ("QUARTER", "number", 1, 0), ("TARGET_EUR", "number", 12, 2), ("ACTUAL_EUR", "number", 16, 2), ("ATTAIN_PCT", "number", 6, 1),
                          ("MARGIN_PCT", "number", 6, 2), ("LINES", "number", 8, 0), ("KPI_STATUS", "varchar2", 10, 0), ("ETL_BATCH_ID", "varchar2", 30, 0)],
    "STORE_WATCHLIST": [("REGION", "varchar2", 10, 0), ("QUARTER", "number", 1, 0), ("STORE_ID", "number", 10, 0), ("ATTAIN_PCT", "number", 6, 1),
                        ("WATCH_RANK", "number", 3, 0)],
}


def a(**kw):
    return " ".join(f"{k}={quoteattr(str(v))}" for k, v in kw.items())


def source(name, db="ERP_PROD"):
    f = "\n".join(f'            <SOURCEFIELD {a(BUSINESSNAME="", DATATYPE=t, DESCRIPTION="", FIELDNUMBER=i + 1, KEYTYPE="NOT A KEY", NAME=n, NULLABLE="NULL", PRECISION=p, SCALE=s)}/>'
                  for i, (n, t, p, s) in enumerate(SRC[name]))
    return f'        <SOURCE {a(BUSINESSNAME="", DATABASETYPE="Oracle", DBDNAME=db, DESCRIPTION="", NAME=name, OBJECTVERSION="1", OWNERNAME="ERP", VERSIONNUMBER="1")}>\n{f}\n        </SOURCE>'


def target(name):
    f = "\n".join(f'            <TARGETFIELD {a(BUSINESSNAME="", DATATYPE=t, DESCRIPTION="", FIELDNUMBER=i + 1, KEYTYPE="PRIMARY KEY" if (name, n) in PKS else "NOT A KEY", NAME=n, NULLABLE="NULL", PRECISION=p, SCALE=s)}/>'
                  for i, (n, t, p, s) in enumerate(TGT[name]))
    return f'        <TARGET {a(BUSINESSNAME="", CONSTRAINT="", DATABASETYPE="Oracle", DESCRIPTION="", NAME=name, OBJECTVERSION="1", TABLEOPTIONS="", VERSIONNUMBER="1")}>\n{f}\n        </TARGET>'


PKS = {("DIM_CUSTOMER", "CUSTOMER_SK"), ("FACT_SALES", "FACT_SK")}


def f(n, pt, dt=S, p=50, s=0, expr=None, **x):
    kw = dict(DATATYPE=dt, DEFAULTVALUE="", DESCRIPTION="", NAME=n, PICTURETEXT="", PORTTYPE=pt, PRECISION=p, SCALE=s)
    if expr is not None:
        kw.update(EXPRESSION=expr, EXPRESSIONTYPE=x.pop("EXPRESSIONTYPE", "GENERAL"))
    kw.update(x)
    return f'            <TRANSFORMFIELD {a(**kw)}/>'


def io(n, dt=S, p=50, s=0, **x): return f(n, "INPUT/OUTPUT", dt, p, s, **x)
def inp(n, dt=S, p=50, s=0, **x): return f(n, "INPUT", dt, p, s, **x)
def out(n, expr, dt=S, p=50, s=0, **x): return f(n, "OUTPUT", dt, p, s, expr=expr, **x)
def var(n, expr, dt=S, p=50, s=0, **x): return f(n, "LOCAL VARIABLE", dt, p, s, expr=expr, **x)


def T(name, ttype, fields, attrs=(), extra="", reusable="NO", desc=""):
    at = "\n".join(f'            <TABLEATTRIBUTE {a(NAME=k, VALUE=v)}/>' for k, v in attrs)
    body = "\n".join(x for x in [extra, "\n".join(fields), at] if x)
    return f'        <TRANSFORMATION {a(DESCRIPTION=desc, NAME=name, OBJECTVERSION="1", REUSABLE=reusable, TYPE=ttype, VERSIONNUMBER="1")}>\n{body}\n        </TRANSFORMATION>'


def SQ(name, src, source_filter="", sql_query="", sorted_ports="0"):
    fields = [io(n, PCT[t], p, s) for n, t, p, s in SRC[src]]
    return T(name, "Source Qualifier", fields, [("Sql Query", sql_query), ("User Defined Join", ""), ("Source Filter", source_filter),
                                               ("Number Of Sorted Ports", sorted_ports), ("Tracing Level", "Normal"), ("Select Distinct", "NO"),
                                               ("Is Partitionable", "NO"), ("Pre SQL", ""), ("Post SQL", "")])


def C(fi, ff, ti, tf, fit="Expression", tit="Expression"):
    return f'            <CONNECTOR {a(FROMFIELD=ff, FROMINSTANCE=fi, FROMINSTANCETYPE=fit, TOFIELD=tf, TOINSTANCE=ti, TOINSTANCETYPE=tit)}/>'


def CS(fi, ti, pairs, fit="Expression", tit="Expression"):
    return [C(fi, x if isinstance(x, str) else x[0], ti, x if isinstance(x, str) else x[1], fit, tit) for x in pairs]


def I(name, tname, ttype, kind="TRANSFORMATION", assoc=None, reusable="NO"):
    inner = f'\n                <ASSOCIATED_SOURCE_INSTANCE {a(NAME=assoc)}/>\n            ' if assoc else ""
    return f'            <INSTANCE {a(DESCRIPTION="", NAME=name, REUSABLE=reusable, TRANSFORMATION_NAME=tname, TRANSFORMATION_TYPE=ttype, TYPE=kind)}>{inner}</INSTANCE>'


def SRCI(src, sq):
    return [I(src, src, "Source Definition", "SOURCE"), I(sq, sq, "Source Qualifier", assoc=src)]


def TGTI(inst, tgt):
    return I(inst, tgt, "Target Definition", "TARGET")


def mapping(name, desc, trans, insts, conns, variables=()):
    v = "\n".join(f'            <MAPPINGVARIABLE {a(AGGFUNCTION=x.get("agg", "MAX"), DATATYPE=x["dt"], DEFAULTVALUE=x.get("default", ""), DESCRIPTION=x.get("desc", ""), ISEXPRESSIONVARIABLE="NO", ISPARAM="YES" if x.get("param", True) else "NO", NAME=x["name"], PRECISION=x.get("p", 10), SCALE="0", USERDEFINED="YES")}/>' for x in variables)
    return (f'        <MAPPING {a(DESCRIPTION=desc, ISVALID="YES", NAME=name, OBJECTVERSION="1", VERSIONNUMBER="1")}>\n'
            + "\n".join(trans) + "\n" + "\n".join(insts) + "\n" + "\n".join(conns) + ("\n" + v if v else "") + "\n            <ERPINFO/>\n        </MAPPING>")


ORD_PORTS = [("CHANNEL", S, 5), ("ORDER_NO", N, 10), ("CUSTOMER_ID", N, 10), ("ORDER_TS", D, 29), ("CURRENCY", S, 3), ("PROMO", S, 30), ("STORE_ID", N, 10)]

# =============================================================================== reusable objects
EXP_R_AUDIT = T("EXP_R_AUDIT", "Expression", [
    inp("IN_LOAD_DATE_TXT", S, 10),
    out("ETL_BATCH_ID", "'NIGHTLY_' || TO_CHAR(TO_DATE(IN_LOAD_DATE_TXT, 'YYYY-MM-DD'), 'YYYYMMDD')", S, 30),
], reusable="YES", desc="Reusable audit columns: batch id from the load date.")

MPLT_CODE = (
    '        <MAPPLET ' + a(DESCRIPTION="Trim/upper a code, default when empty. Nested in MPLT_STD_CUSTOMER and used in m_STG_SALES.", ISVALID="YES", NAME="MPLT_STD_CODE", OBJECTVERSION="1", VERSIONNUMBER="1") + '>\n'
    + T("INPUT_CODE", "Input Transformation", [f("CODE_IN", "OUTPUT", S, 30), f("DEFAULT_IN", "OUTPUT", S, 30)]) + "\n"
    + T("EXP_STD_CODE", "Expression", [inp("CODE_IN", S, 30), inp("DEFAULT_IN", S, 30),
        out("CODE_OUT", "IIF(ISNULL(CODE_IN) OR LTRIM(RTRIM(CODE_IN)) = '', DEFAULT_IN, UPPER(LTRIM(RTRIM(CODE_IN))))", S, 30)]) + "\n"
    + T("OUTPUT_CODE", "Output Transformation", [inp("CODE_OUT", S, 30)]) + "\n"
    + I("INPUT_CODE", "INPUT_CODE", "Input Transformation") + "\n" + I("EXP_STD_CODE", "EXP_STD_CODE", "Expression") + "\n" + I("OUTPUT_CODE", "OUTPUT_CODE", "Output Transformation") + "\n"
    + "\n".join(CS("INPUT_CODE", "EXP_STD_CODE", ["CODE_IN", "DEFAULT_IN"], "Input Transformation")) + "\n"
    + "\n".join(CS("EXP_STD_CODE", "OUTPUT_CODE", ["CODE_OUT"], "Expression", "Output Transformation"))
    + "\n        </MAPPLET>")

MPLT = (
    '        <MAPPLET ' + a(DESCRIPTION="Standardize raw CRM customer attributes (shared by CRM loads).", ISVALID="YES", NAME="MPLT_STD_CUSTOMER", OBJECTVERSION="1", VERSIONNUMBER="1") + '>\n'
    + T("INPUT_CUSTOMER", "Input Transformation", [f(n, "OUTPUT", PCT[t], p, s) for n, t, p, s in SRC["CUSTOMERS"]]) + "\n"
    + T("EXP_STD_CUSTOMER", "Expression", [
        *[inp(n, PCT[t], p, s) for n, t, p, s in SRC["CUSTOMERS"]],
        out("o_CUSTOMER_ID", "CUST_ID", N, 10),
        out("o_FULL_NAME", "INITCAP(LTRIM(RTRIM(FIRST_NM))) || ' ' || INITCAP(LTRIM(RTRIM(LAST_NM)))", S, 90),
        out("o_EMAIL", "LOWER(LTRIM(RTRIM(EMAIL_ADDR)))", S, 120),
        out("o_COUNTRY", "DECODE(UPPER(LTRIM(RTRIM(COUNTRY_TXT))), 'DE', 'DE', 'GERMANY', 'DE', 'AT', 'AT', 'AUSTRIA', 'AT', 'CH', 'CH', 'SCHWEIZ', 'CH', 'NL', 'NL', 'XX')", S, 2),
        out("o_SEGMENT_RAW", "SEGMENT_CD", S, 20), out("o_SEGMENT_DEFAULT", "'UNKNOWN'", S, 20),
        var("v_PHONE_DIGITS", "REG_REPLACE(REPLACESTR(1, PHONE, '+49', '0049-', ''), '[^0-9]', '')", S, 25),
        out("o_PHONE", "IIF(ISNULL(PHONE), NULL, '+49 ' || v_PHONE_DIGITS)", S, 20),
        out("o_CREATED_DT", "TO_DATE(CREATED_YYYYMMDD, 'YYYYMMDD')", D, 29),
    ]) + "\n"
    + T("OUTPUT_CUSTOMER", "Output Transformation", [inp(n, dt, p) for n, dt, p in [("o_CUSTOMER_ID", N, 10), ("o_FULL_NAME", S, 90), ("o_EMAIL", S, 120), ("o_COUNTRY", S, 2), ("o_SEGMENT", S, 20), ("o_PHONE", S, 20), ("o_CREATED_DT", D, 29)]]) + "\n"
    + I("INPUT_CUSTOMER", "INPUT_CUSTOMER", "Input Transformation") + "\n" + I("EXP_STD_CUSTOMER", "EXP_STD_CUSTOMER", "Expression") + "\n"
    + I("OUTPUT_CUSTOMER", "OUTPUT_CUSTOMER", "Output Transformation") + "\n"
    + I("MPLT_STD_CODE_SEG", "MPLT_STD_CODE", "Mapplet", "MAPPLET") + "\n"
    + "\n".join(CS("EXP_STD_CUSTOMER", "MPLT_STD_CODE_SEG", [("o_SEGMENT_RAW", "CODE_IN"), ("o_SEGMENT_DEFAULT", "DEFAULT_IN")], "Expression", "Mapplet")) + "\n"
    + C("MPLT_STD_CODE_SEG", "CODE_OUT", "OUTPUT_CUSTOMER", "o_SEGMENT", "Mapplet", "Output Transformation") + "\n"
    + "\n".join(CS("INPUT_CUSTOMER", "EXP_STD_CUSTOMER", [n for n, *_ in SRC["CUSTOMERS"]], "Input Transformation", "Expression")) + "\n"
    + "\n".join(CS("EXP_STD_CUSTOMER", "OUTPUT_CUSTOMER", ["o_CUSTOMER_ID", "o_FULL_NAME", "o_EMAIL", "o_COUNTRY", "o_PHONE", "o_CREATED_DT"], "Expression", "Output Transformation"))
    + "\n        </MAPPLET>")

# =============================================================================== m_STG_SALES
def exp_align(name, src_cols, exprs, desc):
    return T(name, "Expression", [*[inp(n, PCT[t], p, s) for n, t, p, s in SRC[src_cols]], *exprs], desc=desc)

m1_t = [
    SQ("SQ_ORDERS_WEB", "ORDERS_WEB", source_filter="ORDERS_WEB.ORDER_STATUS <> 'CANCELLED'"),
    SQ("SQ_ORDERS_STORE", "ORDERS_STORE", source_filter="ORDERS_STORE.RECEIPT_STATUS = 'POSTED'"),
    SQ("SQ_ORDERS_APP", "ORDERS_APP", source_filter="ORDERS_APP.IS_TEST = 'N'"),
    SQ("SQ_ORDER_LINES", "ORDER_LINES", sql_query="SELECT ORDER_LINES.CHANNEL_CD, ORDER_LINES.ORDER_NO, ORDER_LINES.LINE_NO, ORDER_LINES.PRODUCT_ID, ORDER_LINES.QTY, ORDER_LINES.UNIT_PRICE, ORDER_LINES.DISC_PCT FROM ORDER_LINES WHERE ORDER_LINES.QTY <> 0"),
    exp_align("EXP_WEB", "ORDERS_WEB", [
        var("v_TS1", "IIF(IS_DATE(ORDER_TS_TXT, 'YYYY-MM-DD HH24:MI:SS'), TO_DATE(ORDER_TS_TXT, 'YYYY-MM-DD HH24:MI:SS'), NULL)", D, 29),
        var("v_TS2", "IIF(IS_DATE(ORDER_TS_TXT, 'DD/MM/YYYY HH24:MI'), TO_DATE(ORDER_TS_TXT, 'DD/MM/YYYY HH24:MI'), NULL)", D, 29),
        out("CHANNEL", "'WEB'", S, 5), out("ORDER_NO", "WEB_ORDER_ID", N, 10), out("CUSTOMER_ID", "CUSTOMER_NO", N, 10),
        out("ORDER_TS", "IIF(ISNULL(v_TS1), v_TS2, v_TS1)", D, 29), out("CURRENCY", "UPPER(LTRIM(RTRIM(CURRENCY)))", S, 3),
        out("PROMO", "IIF(REG_MATCH(PROMO_CODE, '(?i)^promo-.*'), UPPER(REG_EXTRACT(PROMO_CODE, '(?i)^promo-([a-z0-9]+).*', 1)), NULL)", S, 30),
        out("STORE_ID", "NULL", N, 10)], "Web orders: two timestamp formats, promo code parsing."),
    exp_align("EXP_STORE", "ORDERS_STORE", [
        out("CHANNEL", "'STORE'", S, 5), out("ORDER_NO", "RECEIPT_NO", N, 10), out("CUSTOMER_ID", "TO_INTEGER(LTRIM(RTRIM(CUSTOMER_REF)))", N, 10),
        out("ORDER_TS", "SALE_DATE", D, 29), out("CURRENCY", "CURRENCY", S, 3), out("PROMO", "NULL", S, 30), out("STORE_ID", "STORE_ID", N, 10)],
        "Store receipts: customer reference is text with padding."),
    exp_align("EXP_APP", "ORDERS_APP", [
        out("CHANNEL", "'APP'", S, 5), out("ORDER_NO", "APP_ORDER_ID", N, 10), out("CUSTOMER_ID", "CUST", N, 10),
        out("ORDER_TS", "ADD_TO_DATE(TO_DATE('1970-01-01', 'YYYY-MM-DD'), 'SS', EPOCH_S)", D, 29), out("CURRENCY", "CCY", S, 3),
        out("PROMO", "NULL", S, 30), out("STORE_ID", "NULL", N, 10)], "App orders: epoch seconds (UTC) to timestamp."),
    T("UN_ORDERS", "Custom Transformation",
      [f(n + suf, "INPUT", dt, p, GROUP=g) for g, suf in [("WEB", "1"), ("STORE", "2"), ("APP", "3")] for n, dt, p in ORD_PORTS]
      + [f(n, "OUTPUT", dt, p, GROUP="OUTPUT") for n, dt, p in ORD_PORTS],
      [("Language", ""), ("Module Identifier", "pmuniontrans"), ("Function Identifier", "pmunionfunc"), ("Is Active", "YES")],
      extra='            <GROUP NAME="WEB" ORDER="1" TYPE="INPUT"/>\n            <GROUP NAME="STORE" ORDER="2" TYPE="INPUT"/>\n            <GROUP NAME="APP" ORDER="3" TYPE="INPUT"/>\n            <GROUP NAME="OUTPUT" ORDER="4" TYPE="OUTPUT"/>',
      desc="Union transformation: three order feeds."),
    T("JNR_ORDER_LINES", "Joiner", [
        *[f(n, "INPUT/OUTPUT/MASTER", dt, p) for n, dt, p in ORD_PORTS],
        io("CHANNEL_CD", S, 5), io("ORDER_NO1", N, 10), io("LINE_NO", N, 5), io("PRODUCT_ID", N, 10), io("QTY", N, 10), io("UNIT_PRICE", N, 12, 2), io("DISC_PCT", N, 5, 2)],
      [("Join Condition", "CHANNEL = CHANNEL_CD AND ORDER_NO = ORDER_NO1"), ("Join Type", "Master Outer Join"), ("Sorted Input", "NO"), ("Null ordering in master", "Null Is Highest Value"),
       ("Master Sort Order", "Auto"), ("Joiner Data Cache Size", "Auto")],
      desc="Order headers (master) with order lines (detail). Master Outer keeps every line, also orphans."),
    T("EXP_LINE_CALC", "Expression", [
        *[inp(n, dt, p) for n, dt, p in ORD_PORTS], inp("CHANNEL_CD", S, 5), inp("ORDER_NO1", N, 10), inp("LINE_NO", N, 5), inp("PRODUCT_ID", N, 10),
        inp("QTY", N, 10), inp("UNIT_PRICE", N, 12, 2), inp("DISC_PCT", N, 5, 2),
        var("v_GROSS", "QTY * UNIT_PRICE", N, 16, 4),
        out("o_ORDER_DATE", "TRUNC(ORDER_TS)", D, 29),
        out("o_ORDER_KEY", "CHANNEL_CD || '-' || LPAD(TO_CHAR(ORDER_NO1), 8, '0')", S, 20),
        out("o_NET_AMOUNT", "ROUND(v_GROSS * (1 - DISC_PCT), 2)", N, 14, 2),
        out("o_HDR_MISSING", "IIF(ISNULL(ORDER_NO), 1, 0)", N, 1),
        out("o_CHANNEL", "CHANNEL_CD", S, 5), out("o_ORDER_NO", "ORDER_NO1", N, 10), out("o_LINE_NO", "LINE_NO", N, 5), out("o_PRODUCT_ID", "PRODUCT_ID", N, 10),
        out("o_QTY", "QTY", N, 10), out("o_UNIT_PRICE", "UNIT_PRICE", N, 12, 2), out("o_CUSTOMER_ID", "CUSTOMER_ID", N, 10), out("o_STORE_ID", "STORE_ID", N, 10),
        out("o_PROMO", "PROMO", S, 30)], desc="Line amounts, order key, header-missing flag."),
    T("EXP_CCY_PREP", "Expression", [inp("CURRENCY", S, 3), out("o_CCY_RAW", "CURRENCY", S, 3), out("o_CCY_DEFAULT", "'EUR'", S, 3)],
      desc="Feeds MPLT_STD_CODE (default EUR for orphan lines without header)."),
    T("LKP_PRODUCT_VERSION", "Lookup Procedure", [
        f("IN_PRODUCT_ID", "INPUT", N, 10), f("IN_ORDER_DATE", "INPUT", D, 29),
        f("PRODUCT_ID", "LOOKUP", N, 10), f("VERSION_NO", "LOOKUP/OUTPUT", N, 3), f("PRODUCT_NAME", "LOOKUP/OUTPUT", S, 80), f("CATEGORY", "LOOKUP/OUTPUT", S, 30),
        f("STD_COST", "LOOKUP/OUTPUT", N, 12, 2), f("VALID_FROM", "LOOKUP", D, 29), f("VALID_TO", "LOOKUP", D, 29)],
      [("Lookup Sql Override", "SELECT PRODUCT_VERSIONS.VERSION_NO AS VERSION_NO, PRODUCT_VERSIONS.PRODUCT_NAME AS PRODUCT_NAME, PRODUCT_VERSIONS.CATEGORY AS CATEGORY, PRODUCT_VERSIONS.STD_COST AS STD_COST, PRODUCT_VERSIONS.PRODUCT_ID AS PRODUCT_ID, PRODUCT_VERSIONS.VALID_FROM AS VALID_FROM, PRODUCT_VERSIONS.VALID_TO AS VALID_TO FROM PRODUCT_VERSIONS ORDER BY PRODUCT_VERSIONS.PRODUCT_ID, PRODUCT_VERSIONS.VALID_FROM, PRODUCT_VERSIONS.VERSION_NO --"),
       ("Lookup table name", "PRODUCT_VERSIONS"), ("Lookup condition", "PRODUCT_ID = IN_PRODUCT_ID AND VALID_FROM <= IN_ORDER_DATE AND VALID_TO >= IN_ORDER_DATE"),
       ("Lookup policy on multiple match", "Use Last Value"), ("Lookup caching enabled", "YES"), ("Connection Information", "$Source"), ("Lookup source is static", "NO")],
      desc="Effective-dated product version. Versions overlap: Use Last Value in the ORDER BY of the SQL override wins."),
    T("LKP_FX", "Lookup Procedure", [
        f("IN_CCY", "INPUT", S, 3), f("IN_DATE", "INPUT", D, 29), f("FROM_CCY", "LOOKUP", S, 3), f("RATE_DATE", "LOOKUP", D, 29),
        f("RATE_TO_EUR", "LOOKUP/OUTPUT/RETURN", N, 12, 6)],
      [("Lookup table name", "FX_RATES"), ("Lookup condition", "FROM_CCY = IN_CCY AND RATE_DATE = IN_DATE"), ("Lookup policy on multiple match", "Report Error"),
       ("Lookup caching enabled", "YES"), ("Connection Information", "$Source")],
      desc="Unconnected FX lookup, called with fallback dates."),
    T("EXP_FX", "Expression", [
        *[inp(n, dt, p) for n, dt, p in [("o_ORDER_DATE", D, 29), ("o_ORDER_KEY", S, 20), ("o_NET_AMOUNT", N, 14), ("o_CURRENCY", S, 3), ("o_HDR_MISSING", N, 1), ("o_CHANNEL", S, 5),
                                          ("o_ORDER_NO", N, 10), ("o_LINE_NO", N, 5), ("o_PRODUCT_ID", N, 10), ("o_QTY", N, 10), ("o_UNIT_PRICE", N, 12), ("o_CUSTOMER_ID", N, 10),
                                          ("o_STORE_ID", N, 10), ("o_PROMO", S, 30), ("VERSION_NO", N, 3), ("PRODUCT_NAME", S, 80), ("CATEGORY", S, 30), ("STD_COST", N, 12),
                                          ("ORDER_TS", D, 29)]],
        var("v_FX0", "IIF(o_CURRENCY = 'EUR', 1, :LKP.LKP_FX(o_CURRENCY, o_ORDER_DATE))", N, 12, 6),
        var("v_FX1", "IIF(ISNULL(v_FX0), :LKP.LKP_FX(o_CURRENCY, ADD_TO_DATE(o_ORDER_DATE, 'DD', -1)), v_FX0)", N, 12, 6),
        var("v_FX2", "IIF(ISNULL(v_FX1), :LKP.LKP_FX(o_CURRENCY, ADD_TO_DATE(o_ORDER_DATE, 'DD', -2)), v_FX1)", N, 12, 6),
        var("v_FX3", "IIF(ISNULL(v_FX2), :LKP.LKP_FX(o_CURRENCY, ADD_TO_DATE(o_ORDER_DATE, 'DD', -3)), v_FX2)", N, 12, 6),
        var("v_MAXTS", "SETMAXVARIABLE($$LAST_ORDER_TS, ORDER_TS)", D, 29),
        out("o_FX_RATE", "v_FX3", N, 12, 6),
        out("o_AMOUNT_EUR", "ROUND(o_NET_AMOUNT * v_FX3, 2)", N, 14, 2),
        out("o_MARGIN_EUR", "ROUND(ROUND(o_NET_AMOUNT * v_FX3, 2) - o_QTY * STD_COST, 2)", N, 14, 2),
        out("o_HIGH_VALUE", "IIF(ROUND(o_NET_AMOUNT * v_FX3, 2) >= $$HIGH_VALUE_EUR, 'Y', 'N')", S, 1),
        out("o_LOAD_DATE", "TO_DATE($$LOAD_DATE, 'YYYY-MM-DD')", D, 29)], desc="FX conversion with up to three fallback days, margin, high-value flag."),
    T("RTR_DQ", "Router", [
        *[f(n, "INPUT", dt, p, GROUP="INPUT") for n, dt, p in [("o_ORDER_KEY", S, 20), ("o_CHANNEL", S, 5), ("o_ORDER_NO", N, 10), ("o_LINE_NO", N, 5), ("o_CUSTOMER_ID", N, 10),
                                                               ("o_STORE_ID", N, 10), ("o_ORDER_DATE", D, 29), ("o_PRODUCT_ID", N, 10), ("VERSION_NO", N, 3), ("PRODUCT_NAME", S, 80),
                                                               ("CATEGORY", S, 30), ("o_QTY", N, 10), ("o_NET_AMOUNT", N, 14), ("o_CURRENCY", S, 3), ("o_FX_RATE", N, 12),
                                                               ("o_AMOUNT_EUR", N, 14), ("o_MARGIN_EUR", N, 14), ("o_HIGH_VALUE", S, 1), ("o_PROMO", S, 30), ("o_LOAD_DATE", D, 29),
                                                               ("o_HDR_MISSING", N, 1), ("o_UNIT_PRICE", N, 12)]]],
      extra="\n".join([
          '            <GROUP NAME="INPUT" ORDER="1" TYPE="INPUT"/>',
          '            <GROUP DESCRIPTION="" EXPRESSION="o_HDR_MISSING = 1" NAME="ERR_NO_HEADER" ORDER="2" TYPE="OUTPUT"/>',
          '            <GROUP DESCRIPTION="" EXPRESSION="ISNULL(VERSION_NO)" NAME="ERR_NO_PRODUCT" ORDER="3" TYPE="OUTPUT"/>',
          '            <GROUP DESCRIPTION="" EXPRESSION="ISNULL(o_UNIT_PRICE)" NAME="ERR_BAD_PRICE" ORDER="4" TYPE="OUTPUT"/>',
          '            <GROUP DESCRIPTION="" EXPRESSION="o_HDR_MISSING = 0 AND (ISNULL(o_ORDER_DATE) OR ISNULL(o_FX_RATE))" NAME="ERR_DATE_FX" ORDER="5" TYPE="OUTPUT"/>',
          '            <GROUP DESCRIPTION="Valid rows" NAME="DEFAULT1" ORDER="6" TYPE="OUTPUT/DEFAULT"/>']),
      desc="Data-quality router. A line can fail several checks and lands in each error group; DEFAULT = valid."),
    *[T(f"EXP_ERR_{k}", "Expression", [inp("o_CHANNEL", S, 5), inp("o_ORDER_NO", N, 10), inp("o_LINE_NO", N, 5), inp("o_PRODUCT_ID", N, 10), inp("o_LOAD_DATE", D, 29),
                                        out("ERROR_CODE", f"'{k}'", S, 20)]) for k in ("NO_HEADER", "NO_PRODUCT", "BAD_PRICE", "DATE_FX")],
]
m1_i = [*SRCI("ORDERS_WEB", "SQ_ORDERS_WEB"), *SRCI("ORDERS_STORE", "SQ_ORDERS_STORE"), *SRCI("ORDERS_APP", "SQ_ORDERS_APP"), *SRCI("ORDER_LINES", "SQ_ORDER_LINES"),
        I("EXP_WEB", "EXP_WEB", "Expression"), I("EXP_STORE", "EXP_STORE", "Expression"), I("EXP_APP", "EXP_APP", "Expression"),
        I("UN_ORDERS", "UN_ORDERS", "Custom Transformation"), I("JNR_ORDER_LINES", "JNR_ORDER_LINES", "Joiner"), I("EXP_LINE_CALC", "EXP_LINE_CALC", "Expression"), I("EXP_CCY_PREP", "EXP_CCY_PREP", "Expression"), I("MPLT_STD_CODE_CCY", "MPLT_STD_CODE", "Mapplet", "MAPPLET"),
        I("LKP_PRODUCT_VERSION", "LKP_PRODUCT_VERSION", "Lookup Procedure"), I("LKP_FX", "LKP_FX", "Lookup Procedure"), I("EXP_FX", "EXP_FX", "Expression"),
        I("RTR_DQ", "RTR_DQ", "Router"), *[I(f"EXP_ERR_{k}", f"EXP_ERR_{k}", "Expression") for k in ("NO_HEADER", "NO_PRODUCT", "BAD_PRICE", "DATE_FX")],
        TGTI("STG_SALES_LINE", "STG_SALES_LINE"), *[TGTI(f"ERR_SALES_LINE{i}", "ERR_SALES_LINE") for i in range(1, 5)]]
m1_c = (CS("SQ_ORDERS_WEB", "EXP_WEB", [n for n, *_ in SRC["ORDERS_WEB"]], "Source Qualifier")
        + CS("SQ_ORDERS_STORE", "EXP_STORE", [n for n, *_ in SRC["ORDERS_STORE"]], "Source Qualifier")
        + CS("SQ_ORDERS_APP", "EXP_APP", [n for n, *_ in SRC["ORDERS_APP"]], "Source Qualifier")
        + [C(e, n, "UN_ORDERS", n + g, "Expression", "Custom Transformation") for e, g in [("EXP_WEB", "1"), ("EXP_STORE", "2"), ("EXP_APP", "3")] for n, *_ in ORD_PORTS]
        + CS("UN_ORDERS", "JNR_ORDER_LINES", [n for n, *_ in ORD_PORTS], "Custom Transformation", "Joiner")
        + CS("SQ_ORDER_LINES", "JNR_ORDER_LINES", ["CHANNEL_CD", ("ORDER_NO", "ORDER_NO1"), "LINE_NO", "PRODUCT_ID", "QTY", "UNIT_PRICE", "DISC_PCT"], "Source Qualifier", "Joiner")
        + CS("JNR_ORDER_LINES", "EXP_LINE_CALC", [n for n, *_ in ORD_PORTS] + ["CHANNEL_CD", "ORDER_NO1", "LINE_NO", "PRODUCT_ID", "QTY", "UNIT_PRICE", "DISC_PCT"], "Joiner")
        + [C("JNR_ORDER_LINES", "CURRENCY", "EXP_CCY_PREP", "CURRENCY", "Joiner")]
        + CS("EXP_CCY_PREP", "MPLT_STD_CODE_CCY", [("o_CCY_RAW", "CODE_IN"), ("o_CCY_DEFAULT", "DEFAULT_IN")], "Expression", "Mapplet")
        + [C("MPLT_STD_CODE_CCY", "CODE_OUT", "EXP_FX", "o_CURRENCY", "Mapplet")]
        + CS("EXP_LINE_CALC", "LKP_PRODUCT_VERSION", [("o_PRODUCT_ID", "IN_PRODUCT_ID"), ("o_ORDER_DATE", "IN_ORDER_DATE")], "Expression", "Lookup Procedure")
        + CS("LKP_PRODUCT_VERSION", "EXP_FX", ["VERSION_NO", "PRODUCT_NAME", "CATEGORY", "STD_COST"], "Lookup Procedure")
        + CS("EXP_LINE_CALC", "EXP_FX", ["o_ORDER_DATE", "o_ORDER_KEY", "o_NET_AMOUNT", "o_HDR_MISSING", "o_CHANNEL", "o_ORDER_NO", "o_LINE_NO", "o_PRODUCT_ID",
                                         "o_QTY", "o_UNIT_PRICE", "o_CUSTOMER_ID", "o_STORE_ID", "o_PROMO", ("ORDER_TS", "ORDER_TS")])
        + CS("EXP_FX", "RTR_DQ", ["o_ORDER_KEY", "o_CHANNEL", "o_ORDER_NO", "o_LINE_NO", "o_CUSTOMER_ID", "o_STORE_ID", "o_ORDER_DATE", "o_PRODUCT_ID", "VERSION_NO",
                                  "PRODUCT_NAME", "CATEGORY", "o_QTY", "o_NET_AMOUNT", "o_CURRENCY", "o_FX_RATE", "o_AMOUNT_EUR", "o_MARGIN_EUR", "o_HIGH_VALUE", "o_PROMO",
                                  "o_LOAD_DATE", "o_HDR_MISSING", "o_UNIT_PRICE"], "Expression", "Router")
        + [C("RTR_DQ", p + sfx, f"EXP_ERR_{k}", p, "Router", "Expression") for k, sfx in [("NO_HEADER", "1"), ("NO_PRODUCT", "2"), ("BAD_PRICE", "3"), ("DATE_FX", "4")]
           for p in ("o_CHANNEL", "o_ORDER_NO", "o_LINE_NO", "o_PRODUCT_ID", "o_LOAD_DATE")]
        + [C(f"EXP_ERR_{k}", s, f"ERR_SALES_LINE{i}", t, "Expression", "Target Definition") for i, k in enumerate(("NO_HEADER", "NO_PRODUCT", "BAD_PRICE", "DATE_FX"), 1)
           for s, t in [("ERROR_CODE", "ERROR_CODE"), ("o_CHANNEL", "CHANNEL"), ("o_ORDER_NO", "ORDER_NO"), ("o_LINE_NO", "LINE_NO"), ("o_PRODUCT_ID", "PRODUCT_ID"), ("o_LOAD_DATE", "LOAD_DATE")]]
        + CS("RTR_DQ", "STG_SALES_LINE", [(s + "5", t) for s, t in [("o_ORDER_KEY", "ORDER_KEY"), ("o_CHANNEL", "CHANNEL"), ("o_ORDER_NO", "ORDER_NO"), ("o_LINE_NO", "LINE_NO"),
                                                                    ("o_CUSTOMER_ID", "CUSTOMER_ID"), ("o_STORE_ID", "STORE_ID"), ("o_ORDER_DATE", "ORDER_DATE"),
                                                                    ("o_PRODUCT_ID", "PRODUCT_ID"), ("VERSION_NO", "PRODUCT_VERSION"), ("PRODUCT_NAME", "PRODUCT_NAME"),
                                                                    ("CATEGORY", "CATEGORY"), ("o_QTY", "QTY"), ("o_NET_AMOUNT", "NET_AMOUNT"), ("o_CURRENCY", "CURRENCY"),
                                                                    ("o_FX_RATE", "FX_RATE"), ("o_AMOUNT_EUR", "AMOUNT_EUR"), ("o_MARGIN_EUR", "MARGIN_EUR"),
                                                                    ("o_HIGH_VALUE", "HIGH_VALUE_FLAG"), ("o_PROMO", "PROMO"), ("o_LOAD_DATE", "LOAD_DATE")]], "Router", "Target Definition"))
M1 = mapping("m_STG_SALES", "Stage sales lines from web, store and app feeds with product versioning, FX conversion and DQ routing.", m1_t, m1_i, m1_c, [
    dict(name="$$LOAD_DATE", dt="string", p=10, default="2025-12-31"), dict(name="$$HIGH_VALUE_EUR", dt="decimal", default="150"),
    dict(name="$$LAST_ORDER_TS", dt="date/time", param=False, agg="MAX", default="01/01/1900 00:00:00", desc="persistent variable: high-water mark for the next incremental run")])

# =============================================================================== m_DIM_CUSTOMER_SCD1
DIMC = [n for n, *_ in SRC["DIM_CUSTOMER"]]
m2_t = [
    SQ("SQ_CUSTOMERS", "CUSTOMERS", sorted_ports="1"),
    T("EXP_HASH", "Expression", [
        inp("o_CUSTOMER_ID", N, 10), inp("o_EMAIL", S, 120), inp("o_SEGMENT", S, 20), inp("o_COUNTRY", S, 2),
        inp("LKP_CUSTOMER_SK", N, 10), inp("LKP_EMAIL", S, 120), inp("LKP_SEGMENT", S, 20), inp("LKP_COUNTRY", S, 2),
        var("v_NEW_HASH", "MD5(o_EMAIL || '|' || o_SEGMENT || '|' || o_COUNTRY)", S, 32),
        var("v_OLD_HASH", "MD5(LKP_EMAIL || '|' || LKP_SEGMENT || '|' || LKP_COUNTRY)", S, 32),
        out("o_ACTION", "IIF(ISNULL(LKP_CUSTOMER_SK), 'I', IIF(v_NEW_HASH <> v_OLD_HASH, 'U', 'N'))", S, 1)],
      desc="MD5 change detection against the current dimension row (NULLs concatenate as empty strings)."),
    T("LKP_DIM_CUSTOMER", "Lookup Procedure", [
        f("IN_CUSTOMER_ID", "INPUT", N, 10), f("CUSTOMER_ID", "LOOKUP", N, 10), f("CUSTOMER_SK", "LOOKUP/OUTPUT", N, 10),
        f("EMAIL", "LOOKUP/OUTPUT", S, 120), f("SEGMENT", "LOOKUP/OUTPUT", S, 20), f("COUNTRY", "LOOKUP/OUTPUT", S, 2)],
      [("Lookup table name", "DIM_CUSTOMER"), ("Lookup condition", "CUSTOMER_ID = IN_CUSTOMER_ID"), ("Lookup policy on multiple match", "Report Error"),
       ("Connection Information", "$Target"), ("Lookup caching enabled", "YES")], desc="Current dimension row (lookup on the target)."),
    T("RTR_ACTION", "Router", [f(n, "INPUT", dt, p, GROUP="INPUT") for n, dt, p in [("o_CUSTOMER_ID", N, 10), ("o_EMAIL", S, 120), ("o_SEGMENT", S, 20), ("o_COUNTRY", S, 2),
                                                                                      ("LKP_CUSTOMER_SK", N, 10), ("o_ACTION", S, 1)]],
      extra="\n".join(['            <GROUP NAME="INPUT" ORDER="1" TYPE="INPUT"/>',
                       '            <GROUP EXPRESSION="o_ACTION = \'I\'" NAME="INSERT" ORDER="2" TYPE="OUTPUT"/>',
                       '            <GROUP EXPRESSION="o_ACTION = \'U\'" NAME="UPDATE" ORDER="3" TYPE="OUTPUT"/>',
                       '            <GROUP NAME="DEFAULT1" ORDER="4" TYPE="OUTPUT/DEFAULT"/>']), desc="Insert vs update path; DEFAULT (no change) is not connected."),
    T("SEQ_CUSTOMER_SK", "Sequence", [f("NEXTVAL", "OUTPUT", "bigint", 19), f("CURRVAL", "OUTPUT", "bigint", 19)],
      [("Start Value", "1"), ("Increment By", "1"), ("End Value", "9223372036854775807"), ("Current Value", "1421"), ("Cycle", "NO"),
       ("Number of Cached Values", "0"), ("Reset", "NO")], reusable="NO", desc="Connected on the insert path only. Current Value is persisted in the repository."),
    T("EXP_INS", "Expression", [inp("NEXTVAL", "bigint", 19), inp("o_CUSTOMER_ID1", N, 10), inp("o_EMAIL1", S, 120), inp("o_SEGMENT1", S, 20), inp("o_COUNTRY1", S, 2),
                                inp("ETL_BATCH_ID", S, 30), out("o_LOAD_DATE", "TO_DATE($$LOAD_DATE, 'YYYY-MM-DD')", D, 29)]),
    T("EXP_UPD", "Expression", [inp("LKP_CUSTOMER_SK2", N, 10), inp("o_CUSTOMER_ID2", N, 10), inp("o_EMAIL2", S, 120), inp("o_SEGMENT2", S, 20), inp("o_COUNTRY2", S, 2),
                                inp("ETL_BATCH_ID", S, 30), out("o_LOAD_DATE", "TO_DATE($$LOAD_DATE, 'YYYY-MM-DD')", D, 29)]),
    T("UPD_INSERT", "Update Strategy", [io(n, dt, p) for n, dt, p in [("CUSTOMER_SK", N, 10), ("CUSTOMER_ID", N, 10), ("EMAIL", S, 120), ("SEGMENT", S, 20), ("COUNTRY", S, 2), ("LAST_UPDATE_DT", D, 29), ("ETL_BATCH_ID", S, 30)]],
      [("Update Strategy Expression", "DD_INSERT"), ("Forward Rejected Rows", "YES")]),
    T("UPD_UPDATE", "Update Strategy", [io(n, dt, p) for n, dt, p in [("CUSTOMER_SK", N, 10), ("CUSTOMER_ID", N, 10), ("EMAIL", S, 120), ("SEGMENT", S, 20), ("COUNTRY", S, 2), ("LAST_UPDATE_DT", D, 29), ("ETL_BATCH_ID", S, 30)]],
      [("Update Strategy Expression", "DD_UPDATE"), ("Forward Rejected Rows", "YES")]),
]
m2_i = [*SRCI("CUSTOMERS", "SQ_CUSTOMERS"), I("MPLT_STD_CUSTOMER", "MPLT_STD_CUSTOMER", "Mapplet", "MAPPLET"),
        I("EXP_R_AUDIT", "EXP_R_AUDIT", "Expression", reusable="YES"), I("EXP_HASH", "EXP_HASH", "Expression"), I("LKP_DIM_CUSTOMER", "LKP_DIM_CUSTOMER", "Lookup Procedure"),
        I("RTR_ACTION", "RTR_ACTION", "Router"), I("SEQ_CUSTOMER_SK", "SEQ_CUSTOMER_SK", "Sequence"), I("EXP_INS", "EXP_INS", "Expression"), I("EXP_UPD", "EXP_UPD", "Expression"),
        I("UPD_INSERT", "UPD_INSERT", "Update Strategy"), I("UPD_UPDATE", "UPD_UPDATE", "Update Strategy"),
        TGTI("DIM_CUSTOMER_INS", "DIM_CUSTOMER"), TGTI("DIM_CUSTOMER_UPD", "DIM_CUSTOMER"), TGTI("CUSTOMER_PROFILE", "CUSTOMER_PROFILE")]
m2_c = (CS("SQ_CUSTOMERS", "MPLT_STD_CUSTOMER", [n for n, *_ in SRC["CUSTOMERS"]], "Source Qualifier", "Mapplet")
        + CS("MPLT_STD_CUSTOMER", "EXP_HASH", ["o_CUSTOMER_ID", "o_EMAIL", "o_SEGMENT", "o_COUNTRY"], "Mapplet")
        + CS("MPLT_STD_CUSTOMER", "LKP_DIM_CUSTOMER", [("o_CUSTOMER_ID", "IN_CUSTOMER_ID")], "Mapplet", "Lookup Procedure")
        + CS("LKP_DIM_CUSTOMER", "EXP_HASH", [("CUSTOMER_SK", "LKP_CUSTOMER_SK"), ("EMAIL", "LKP_EMAIL"), ("SEGMENT", "LKP_SEGMENT"), ("COUNTRY", "LKP_COUNTRY")], "Lookup Procedure")
        + CS("EXP_HASH", "RTR_ACTION", ["o_CUSTOMER_ID", "o_EMAIL", "o_SEGMENT", "o_COUNTRY", "LKP_CUSTOMER_SK", "o_ACTION"], "Expression", "Router")
        + [C("RTR_ACTION", p + "1", "EXP_INS", p + "1", "Router") for p in ("o_CUSTOMER_ID", "o_EMAIL", "o_SEGMENT", "o_COUNTRY")]
        + [C("SEQ_CUSTOMER_SK", "NEXTVAL", "EXP_INS", "NEXTVAL", "Sequence")]
        + [C("RTR_ACTION", p + "2", "EXP_UPD", p + "2", "Router") for p in ("LKP_CUSTOMER_SK", "o_CUSTOMER_ID", "o_EMAIL", "o_SEGMENT", "o_COUNTRY")]
        + [C("EXP_R_AUDIT", "ETL_BATCH_ID", x, "ETL_BATCH_ID") for x in ("EXP_INS", "EXP_UPD")]
        + CS("EXP_INS", "UPD_INSERT", [("NEXTVAL", "CUSTOMER_SK"), ("o_CUSTOMER_ID1", "CUSTOMER_ID"), ("o_EMAIL1", "EMAIL"), ("o_SEGMENT1", "SEGMENT"), ("o_COUNTRY1", "COUNTRY"),
                                       ("o_LOAD_DATE", "LAST_UPDATE_DT"), "ETL_BATCH_ID"], "Expression", "Update Strategy")
        + CS("EXP_UPD", "UPD_UPDATE", [("LKP_CUSTOMER_SK2", "CUSTOMER_SK"), ("o_CUSTOMER_ID2", "CUSTOMER_ID"), ("o_EMAIL2", "EMAIL"), ("o_SEGMENT2", "SEGMENT"), ("o_COUNTRY2", "COUNTRY"),
                                       ("o_LOAD_DATE", "LAST_UPDATE_DT"), "ETL_BATCH_ID"], "Expression", "Update Strategy")
        + CS("UPD_INSERT", "DIM_CUSTOMER_INS", DIMC, "Update Strategy", "Target Definition") + CS("UPD_UPDATE", "DIM_CUSTOMER_UPD", DIMC, "Update Strategy", "Target Definition")
        + CS("MPLT_STD_CUSTOMER", "CUSTOMER_PROFILE", [("o_CUSTOMER_ID", "CUSTOMER_ID"), ("o_FULL_NAME", "FULL_NAME"), ("o_PHONE", "PHONE"), ("o_CREATED_DT", "CREATED_DT")], "Mapplet", "Target Definition"))
m2_c.append('            <!-- EXP_R_AUDIT.IN_LOAD_DATE_TXT is fed by the mapping parameter $$LOAD_DATE through a default value -->')
M2 = mapping("m_DIM_CUSTOMER_SCD1", "Type-1 customer dimension with insert/update routing and a persisted sequence.", m2_t, m2_i, m2_c,
             [dict(name="$$LOAD_DATE", dt="string", p=10, default="2025-12-31")])

# =============================================================================== m_FACT_SALES
STG = [n for n, *_ in SRC["STG_SALES_LINE"]]
m3_t = [
    SQ("SQ_STG_SALES_LINE", "STG_SALES_LINE"),
    T("SRT_CUST_DATE", "Sorter", [io(n, PCT[t], p, s, ISSORTKEY="YES" if n in ("CUSTOMER_ID", "ORDER_DATE", "ORDER_KEY", "LINE_NO") else "NO", SORTDIRECTION="ASCENDING")
                                   for n, t, p, s in SRC["STG_SALES_LINE"]],
      [("Sorter Cache Size", "Auto"), ("Case Sensitive", "YES"), ("Distinct", "NO"), ("Null Treated Low", "NO")],
      desc="Sort keys in port order: CUSTOMER_ID, ORDER_DATE, ORDER_KEY, LINE_NO."),
    T("LKP_DIM_CUSTOMER", "Lookup Procedure", [f("IN_CUSTOMER_ID", "INPUT", N, 10), f("CUSTOMER_ID", "LOOKUP", N, 10), f("CUSTOMER_SK", "LOOKUP/OUTPUT", N, 10),
                                               f("SEGMENT", "LOOKUP/OUTPUT", S, 20)],
      [("Lookup table name", "DIM_CUSTOMER"), ("Lookup condition", "CUSTOMER_ID = IN_CUSTOMER_ID"), ("Connection Information", "$Source"), ("Lookup caching enabled", "YES")]),
    T("SEQ_FACT_SK", "Sequence", [f("NEXTVAL", "OUTPUT", "bigint", 19), f("CURRVAL", "OUTPUT", "bigint", 19)],
      [("Start Value", "1"), ("Increment By", "1"), ("Current Value", "5000001"), ("Cycle", "NO"), ("Reset", "NO"), ("Number of Cached Values", "0")]),
    T("EXP_RUNNING", "Expression", [
        *[inp(n, PCT[t], p, s) for n, t, p, s in SRC["STG_SALES_LINE"]], inp("LKP_CUSTOMER_SK", N, 10), inp("LKP_SEGMENT", S, 20), inp("NEXTVAL", "bigint", 19),
        var("v_SAME_CUST", "IIF(CUSTOMER_ID = v_PREV_CUST, 1, 0)", "integer", 10),
        var("v_CUM_SPEND", "IIF(v_SAME_CUST = 1, v_CUM_SPEND + AMOUNT_EUR, AMOUNT_EUR)", N, 16, 2),
        var("v_ORDER_SEQ", "IIF(v_SAME_CUST = 1, IIF(ORDER_KEY = v_PREV_ORDER, v_ORDER_SEQ, v_ORDER_SEQ + 1), 1)", "integer", 10),
        var("v_PREV_CUST", "CUSTOMER_ID", N, 10),
        var("v_PREV_ORDER", "ORDER_KEY", S, 20),
        out("o_CUSTOMER_SK", "IIF(ISNULL(LKP_CUSTOMER_SK), -1, LKP_CUSTOMER_SK)", N, 10),
        out("o_SEGMENT", "IIF(ISNULL(LKP_SEGMENT), 'UNKNOWN', LKP_SEGMENT)", S, 20),
        out("o_CUM_SPEND_EUR", "v_CUM_SPEND", N, 16, 2),
        out("o_CUST_ORDER_SEQ", "v_ORDER_SEQ", "integer", 10),
        out("o_LOYALTY_TIER", "DECODE(TRUE, v_CUM_SPEND >= 1500, 'GOLD', v_CUM_SPEND >= 500, 'SILVER', 'BRONZE')", S, 6),
        out("o_MONTH_KEY", "TO_CHAR(ORDER_DATE, 'YYYY-MM')", S, 7),
        out("o_FACT_SK", "NEXTVAL", "bigint", 19)],
      desc="Row-order-dependent variable ports (sorted input): running spend per customer, order sequence, loyalty tier."),
    T("AGG_CUST_MONTH", "Aggregator", [
        io("o_CUSTOMER_SK", N, 10, EXPRESSIONTYPE="GROUPBY"), io("CUSTOMER_ID", N, 10, EXPRESSIONTYPE="GROUPBY"), io("o_MONTH_KEY", S, 7, EXPRESSIONTYPE="GROUPBY"),
        inp("AMOUNT_EUR", N, 14, 2), inp("CHANNEL", S, 5), inp("LINE_NO", N, 5), inp("HIGH_VALUE_FLAG", S, 1), inp("o_CUST_ORDER_SEQ", "integer", 10),
        io("o_LOYALTY_TIER", S, 6), io("o_SEGMENT", S, 20),
        out("REVENUE_EUR", "SUM(AMOUNT_EUR)", N, 16, 2), out("ORDERS", "MAX(o_CUST_ORDER_SEQ) - MIN(o_CUST_ORDER_SEQ) + 1", "integer", 10),
        out("LINES_WEB", "COUNT(LINE_NO, CHANNEL = 'WEB')", "integer", 10), out("HIGH_VALUE_LINES", "SUM(IIF(HIGH_VALUE_FLAG = 'Y', 1, 0))", "integer", 10),
        out("MEDIAN_LINE_EUR", "MEDIAN(AMOUNT_EUR)", N, 14, 2)],
      [("Sorted Input", "YES"), ("Aggregator Data Cache Size", "Auto")],
      desc="Sorted input. o_LOYALTY_TIER and o_SEGMENT are pass-through ports: the last row of each group wins."),
    T("AGG_PROD_MONTH", "Aggregator", [io("CATEGORY", S, 30, EXPRESSIONTYPE="GROUPBY"), io("PRODUCT_ID", N, 10, EXPRESSIONTYPE="GROUPBY"), io("o_MONTH_KEY", S, 7, EXPRESSIONTYPE="GROUPBY"),
                                       inp("AMOUNT_EUR", N, 14, 2), inp("QTY", N, 10), out("REVENUE_EUR", "SUM(AMOUNT_EUR)", N, 16, 2), out("QTY_SUM", "SUM(QTY)", N, 12)],
      [("Sorted Input", "NO")]),
    T("RNK_TOP3", "Rank", [f("RANKINDEX", "OUTPUT", "integer", 10), io("CATEGORY", S, 30, EXPRESSIONTYPE="GROUPBY"), io("o_MONTH_KEY", S, 7, EXPRESSIONTYPE="GROUPBY"),
                           io("PRODUCT_ID", N, 10), f("REVENUE_EUR", "INPUT/OUTPUT/RANK", N, 16, 2), io("QTY_SUM", N, 12)],
      [("Top/Bottom", "Top"), ("Number Of Ranks", "3"), ("Case Sensitive String Comparison", "YES")], desc="Top 3 products by revenue per category and month."),
]
FACT_MAP = [("o_FACT_SK", "FACT_SK"), ("ORDER_KEY", "ORDER_KEY"), ("LINE_NO", "LINE_NO"), ("o_CUSTOMER_SK", "CUSTOMER_SK"), ("CUSTOMER_ID", "CUSTOMER_ID"), ("ORDER_DATE", "ORDER_DATE"),
            ("CHANNEL", "CHANNEL"), ("STORE_ID", "STORE_ID"), ("PRODUCT_ID", "PRODUCT_ID"), ("CATEGORY", "CATEGORY"), ("QTY", "QTY"), ("AMOUNT_EUR", "AMOUNT_EUR"),
            ("MARGIN_EUR", "MARGIN_EUR"), ("o_CUM_SPEND_EUR", "CUM_SPEND_EUR"), ("o_CUST_ORDER_SEQ", "CUST_ORDER_SEQ"), ("o_LOYALTY_TIER", "LOYALTY_TIER")]
m3_i = [*SRCI("STG_SALES_LINE", "SQ_STG_SALES_LINE"), I("SRT_CUST_DATE", "SRT_CUST_DATE", "Sorter"), I("LKP_DIM_CUSTOMER", "LKP_DIM_CUSTOMER", "Lookup Procedure"),
        I("SEQ_FACT_SK", "SEQ_FACT_SK", "Sequence"), I("EXP_RUNNING", "EXP_RUNNING", "Expression"), I("EXP_R_AUDIT", "EXP_R_AUDIT", "Expression", reusable="YES"),
        I("AGG_CUST_MONTH", "AGG_CUST_MONTH", "Aggregator"), I("AGG_PROD_MONTH", "AGG_PROD_MONTH", "Aggregator"), I("RNK_TOP3", "RNK_TOP3", "Rank"),
        TGTI("FACT_SALES", "FACT_SALES"), TGTI("AGG_CUSTOMER_MONTH", "AGG_CUSTOMER_MONTH"), TGTI("TOP_PRODUCTS_MONTH", "TOP_PRODUCTS_MONTH")]
m3_c = (CS("SQ_STG_SALES_LINE", "SRT_CUST_DATE", STG, "Source Qualifier", "Sorter") + CS("SRT_CUST_DATE", "EXP_RUNNING", STG, "Sorter")
        + CS("SRT_CUST_DATE", "LKP_DIM_CUSTOMER", [("CUSTOMER_ID", "IN_CUSTOMER_ID")], "Sorter", "Lookup Procedure")
        + CS("LKP_DIM_CUSTOMER", "EXP_RUNNING", [("CUSTOMER_SK", "LKP_CUSTOMER_SK"), ("SEGMENT", "LKP_SEGMENT")], "Lookup Procedure")
        + [C("SEQ_FACT_SK", "NEXTVAL", "EXP_RUNNING", "NEXTVAL", "Sequence")]
        + CS("EXP_RUNNING", "FACT_SALES", FACT_MAP, "Expression", "Target Definition") + [C("EXP_R_AUDIT", "ETL_BATCH_ID", "FACT_SALES", "ETL_BATCH_ID", "Expression", "Target Definition")]
        + CS("EXP_RUNNING", "AGG_CUST_MONTH", ["o_CUSTOMER_SK", "CUSTOMER_ID", "o_MONTH_KEY", "AMOUNT_EUR", "CHANNEL", "LINE_NO", "HIGH_VALUE_FLAG", "o_CUST_ORDER_SEQ", "o_LOYALTY_TIER", "o_SEGMENT"], "Expression", "Aggregator")
        + CS("AGG_CUST_MONTH", "AGG_CUSTOMER_MONTH", [("o_CUSTOMER_SK", "CUSTOMER_SK"), "CUSTOMER_ID", ("o_MONTH_KEY", "MONTH_KEY"), "REVENUE_EUR", "ORDERS", "LINES_WEB",
                                                      "HIGH_VALUE_LINES", "MEDIAN_LINE_EUR", ("o_LOYALTY_TIER", "TIER_AT_MONTH_END"), ("o_SEGMENT", "SEGMENT")], "Aggregator", "Target Definition")
        + CS("EXP_RUNNING", "AGG_PROD_MONTH", ["CATEGORY", "PRODUCT_ID", "o_MONTH_KEY", "AMOUNT_EUR", "QTY"], "Expression", "Aggregator")
        + CS("AGG_PROD_MONTH", "RNK_TOP3", ["CATEGORY", "o_MONTH_KEY", "PRODUCT_ID", "REVENUE_EUR", "QTY_SUM"], "Aggregator", "Rank")
        + CS("RNK_TOP3", "TOP_PRODUCTS_MONTH", ["CATEGORY", ("o_MONTH_KEY", "MONTH_KEY"), "PRODUCT_ID", "REVENUE_EUR", ("QTY_SUM", "QTY"), ("RANKINDEX", "RANK_NO")], "Rank", "Target Definition"))
M3 = mapping("m_FACT_SALES", "Sales fact with running customer metrics, monthly customer aggregates and top products.", m3_t, m3_i, m3_c,
             [dict(name="$$LOAD_DATE", dt="string", p=10, default="2025-12-31")])

# =============================================================================== m_AGG_STORE_KPI
m4_t = [
    SQ("SQ_FACT_SALES", "FACT_SALES", source_filter="FACT_SALES.CHANNEL = 'STORE'"),
    T("EXP_QTR", "Expression", [inp("STORE_ID", N, 10), inp("ORDER_DATE", D, 29), inp("AMOUNT_EUR", N, 14, 2), inp("MARGIN_EUR", N, 14, 2),
                                out("o_YEAR", "GET_DATE_PART(ORDER_DATE, 'YYYY')", "integer", 10), out("o_QUARTER", "TO_INTEGER(TO_CHAR(ORDER_DATE, 'Q'))", "integer", 10)]),
    T("AGG_STORE_Q", "Aggregator", [io("STORE_ID", N, 10, EXPRESSIONTYPE="GROUPBY"), io("o_YEAR", "integer", 10, EXPRESSIONTYPE="GROUPBY"), io("o_QUARTER", "integer", 10, EXPRESSIONTYPE="GROUPBY"),
                                    inp("AMOUNT_EUR", N, 14, 2), inp("MARGIN_EUR", N, 14, 2),
                                    out("ACTUAL", "SUM(AMOUNT_EUR)", N, 16, 2), out("MARGIN", "SUM(MARGIN_EUR)", N, 16, 2), out("LINES", "COUNT(*)", "integer", 10)]),
    SQ("SQ_STORE_TARGETS", "STORE_TARGETS"),
    T("NRM_TARGETS", "Normalizer", [f("STORE_ID", "INPUT/OUTPUT", N, 10), f("FISCAL_YEAR", "INPUT/OUTPUT", N, 4),
                                    f("TGT_Q", "INPUT/OUTPUT", N, 12, 2, OCCURS="4", LEVEL="0"), f("GK_TGT", "OUTPUT", "bigint", 19), f("GCID_TGT_Q", "OUTPUT", "integer", 10)],
      [("Reset", "NO"), ("Restart", "NO")], desc="TGT_Q1..TGT_Q4 -> one row per quarter; GCID = occurrence 1..4."),
    T("JNR_TGT_ACT", "Joiner", [f("STORE_ID", "INPUT/OUTPUT/MASTER", N, 10), f("o_YEAR", "INPUT/OUTPUT/MASTER", "integer", 10), f("o_QUARTER", "INPUT/OUTPUT/MASTER", "integer", 10),
                                f("ACTUAL", "INPUT/OUTPUT/MASTER", N, 16, 2), f("MARGIN", "INPUT/OUTPUT/MASTER", N, 16, 2), f("LINES", "INPUT/OUTPUT/MASTER", "integer", 10),
                                io("STORE_ID1", N, 10), io("FISCAL_YEAR", N, 4), io("TGT_Q", N, 12, 2), io("GCID_TGT_Q", "integer", 10)],
      [("Join Condition", "STORE_ID = STORE_ID1 AND o_YEAR = FISCAL_YEAR AND o_QUARTER = GCID_TGT_Q"), ("Join Type", "Full Outer Join"), ("Sorted Input", "NO")]),
    T("EXP_KPI", "Expression", [
        *[inp(n, dt, p) for n, dt, p in [("STORE_ID", N, 10), ("o_YEAR", "integer", 10), ("o_QUARTER", "integer", 10), ("ACTUAL", N, 16), ("MARGIN", N, 16), ("LINES", "integer", 10),
                                          ("STORE_ID1", N, 10), ("FISCAL_YEAR", N, 4), ("TGT_Q", N, 12), ("GCID_TGT_Q", "integer", 10)]],
        out("o_STORE_ID", "IIF(ISNULL(STORE_ID), STORE_ID1, STORE_ID)", N, 10), out("o_YEAR_OUT", "IIF(ISNULL(o_YEAR), FISCAL_YEAR, o_YEAR)", "integer", 10),
        out("o_QUARTER_OUT", "IIF(ISNULL(o_QUARTER), GCID_TGT_Q, o_QUARTER)", "integer", 10),
        var("v_ACTUAL", "IIF(ISNULL(ACTUAL), 0, ACTUAL)", N, 16, 2), out("o_ACTUAL", "v_ACTUAL", N, 16, 2),
        out("o_LINES", "IIF(ISNULL(LINES), 0, LINES)", "integer", 10),
        var("v_ATTAIN_RAW", "IIF(ISNULL(TGT_Q) OR TGT_Q = 0, NULL, v_ACTUAL / TGT_Q * 100)", "double", 15),
        out("o_ATTAIN_RAW", "v_ATTAIN_RAW", "double", 15), out("o_ATTAIN_PCT", "ROUND(v_ATTAIN_RAW, 1)", N, 6, 1),
        out("o_MARGIN_PCT", "IIF(v_ACTUAL = 0, 0, ROUND(MARGIN / v_ACTUAL * 100, 2))", N, 6, 2),
        out("o_KPI_STATUS", "DECODE(TRUE, ISNULL(v_ATTAIN_RAW), 'NO TARGET', v_ATTAIN_RAW >= 100, 'ON TRACK', v_ATTAIN_RAW >= 80, 'AT RISK', 'OFF TRACK')", S, 10),
        out("o_TARGET", "TGT_Q", N, 12, 2)], desc="Coalesce full-outer keys, attainment, KPI status."),
    T("LKP_STORES", "Lookup Procedure", [f("IN_STORE_ID", "INPUT", N, 10), f("STORE_ID", "LOOKUP", N, 10), f("STORE_NAME", "LOOKUP/OUTPUT", S, 40), f("REGION", "LOOKUP/OUTPUT", S, 10)],
      [("Lookup table name", "STORES"), ("Lookup condition", "STORE_ID = IN_STORE_ID"), ("Connection Information", "$Source")]),
    T("FIL_HAS_TARGET", "Filter", [io("REGION", S, 10), io("o_QUARTER_OUT", "integer", 10), io("o_STORE_ID", N, 10), io("o_ATTAIN_RAW", "double", 15), io("o_ATTAIN_PCT", N, 6, 1)],
      [("Filter Condition", "NOT ISNULL(o_ATTAIN_RAW)")]),
    T("RNK_BOTTOM2", "Rank", [f("RANKINDEX", "OUTPUT", "integer", 10), io("REGION", S, 10, EXPRESSIONTYPE="GROUPBY"), io("o_QUARTER_OUT", "integer", 10, EXPRESSIONTYPE="GROUPBY"),
                              io("o_STORE_ID", N, 10), f("o_ATTAIN_RAW", "INPUT/OUTPUT/RANK", "double", 15), io("o_ATTAIN_PCT", N, 6, 1)],
      [("Top/Bottom", "Bottom"), ("Number Of Ranks", "2")], desc="Two weakest stores per region and quarter."),
]
m4_i = [*SRCI("FACT_SALES", "SQ_FACT_SALES"), *SRCI("STORE_TARGETS", "SQ_STORE_TARGETS"), I("EXP_QTR", "EXP_QTR", "Expression"), I("AGG_STORE_Q", "AGG_STORE_Q", "Aggregator"),
        I("NRM_TARGETS", "NRM_TARGETS", "Normalizer"), I("JNR_TGT_ACT", "JNR_TGT_ACT", "Joiner"), I("EXP_KPI", "EXP_KPI", "Expression"), I("LKP_STORES", "LKP_STORES", "Lookup Procedure"),
        I("EXP_R_AUDIT", "EXP_R_AUDIT", "Expression", reusable="YES"), I("FIL_HAS_TARGET", "FIL_HAS_TARGET", "Filter"), I("RNK_BOTTOM2", "RNK_BOTTOM2", "Rank"),
        TGTI("STORE_QUARTER_KPI", "STORE_QUARTER_KPI"), TGTI("STORE_WATCHLIST", "STORE_WATCHLIST")]
m4_c = (CS("SQ_FACT_SALES", "EXP_QTR", ["STORE_ID", "ORDER_DATE", "AMOUNT_EUR", "MARGIN_EUR"], "Source Qualifier")
        + CS("EXP_QTR", "AGG_STORE_Q", ["STORE_ID", "o_YEAR", "o_QUARTER", "AMOUNT_EUR", "MARGIN_EUR"], "Expression", "Aggregator")
        + [C("SQ_STORE_TARGETS", n, "NRM_TARGETS", n, "Source Qualifier", "Normalizer") for n in ("STORE_ID", "FISCAL_YEAR")]
        + [C("SQ_STORE_TARGETS", f"TGT_Q{q}", "NRM_TARGETS", f"TGT_Q_in{q}", "Source Qualifier", "Normalizer") for q in range(1, 5)]
        + CS("AGG_STORE_Q", "JNR_TGT_ACT", ["STORE_ID", "o_YEAR", "o_QUARTER", "ACTUAL", "MARGIN", "LINES"], "Aggregator", "Joiner")
        + CS("NRM_TARGETS", "JNR_TGT_ACT", [("STORE_ID", "STORE_ID1"), "FISCAL_YEAR", "TGT_Q", "GCID_TGT_Q"], "Normalizer", "Joiner")
        + CS("JNR_TGT_ACT", "EXP_KPI", ["STORE_ID", "o_YEAR", "o_QUARTER", "ACTUAL", "MARGIN", "LINES", "STORE_ID1", "FISCAL_YEAR", "TGT_Q", "GCID_TGT_Q"], "Joiner")
        + CS("EXP_KPI", "LKP_STORES", [("o_STORE_ID", "IN_STORE_ID")], "Expression", "Lookup Procedure")
        + CS("EXP_KPI", "STORE_QUARTER_KPI", [("o_STORE_ID", "STORE_ID"), ("o_YEAR_OUT", "FISCAL_YEAR"), ("o_QUARTER_OUT", "QUARTER"), ("o_TARGET", "TARGET_EUR"), ("o_ACTUAL", "ACTUAL_EUR"),
                                               ("o_ATTAIN_PCT", "ATTAIN_PCT"), ("o_MARGIN_PCT", "MARGIN_PCT"), ("o_LINES", "LINES"), ("o_KPI_STATUS", "KPI_STATUS")], "Expression", "Target Definition")
        + CS("LKP_STORES", "STORE_QUARTER_KPI", ["STORE_NAME", "REGION"], "Lookup Procedure", "Target Definition")
        + [C("EXP_R_AUDIT", "ETL_BATCH_ID", "STORE_QUARTER_KPI", "ETL_BATCH_ID", "Expression", "Target Definition")]
        + [C("LKP_STORES", "REGION", "FIL_HAS_TARGET", "REGION", "Lookup Procedure", "Filter")]
        + CS("EXP_KPI", "FIL_HAS_TARGET", ["o_QUARTER_OUT", "o_STORE_ID", "o_ATTAIN_RAW", "o_ATTAIN_PCT"], "Expression", "Filter")
        + CS("FIL_HAS_TARGET", "RNK_BOTTOM2", ["REGION", "o_QUARTER_OUT", "o_STORE_ID", "o_ATTAIN_RAW", "o_ATTAIN_PCT"], "Filter", "Rank")
        + CS("RNK_BOTTOM2", "STORE_WATCHLIST", ["REGION", ("o_QUARTER_OUT", "QUARTER"), ("o_STORE_ID", "STORE_ID"), ("o_ATTAIN_PCT", "ATTAIN_PCT"), ("RANKINDEX", "WATCH_RANK")], "Rank", "Target Definition"))
M4 = mapping("m_AGG_STORE_KPI", "Quarterly store KPIs against normalized targets plus a bottom-2 watchlist per region.", m4_t, m4_i, m4_c,
             [dict(name="$$LOAD_DATE", dt="string", p=10, default="2025-12-31")])


# =============================================================================== workflow
def sess(name, mapping, attrs, overrides=(), reusable="NO"):
    at = "\n".join(f'                <ATTRIBUTE {a(NAME=k, VALUE=v)}/>' for k, v in attrs)
    ov = "\n".join(f'                <SESSTRANSFORMATIONINST {a(ISREPARTITIONPOINT="NO", PIPELINE="1", SINSTANCENAME=i, STAGE="1", TRANSFORMATIONNAME=i, TRANSFORMATIONTYPE=t)}>\n'
                   + "\n".join(f'                    <ATTRIBUTE {a(NAME=k, VALUE=v)}/>' for k, v in kv) + '\n                </SESSTRANSFORMATIONINST>' for i, t, kv in overrides)
    ind = "        " if reusable == "YES" else "            "
    return f'{ind}<SESSION {a(DESCRIPTION="", ISVALID="YES", MAPPINGNAME=mapping, NAME=name, REUSABLE=reusable, SORTORDER="Binary", VERSIONNUMBER="1")}>\n{ov}\n{at}\n{ind}</SESSION>'


def ti(name, ttype, extra=(), taskname=None, reusable="NO"):
    at = "".join(f'\n                <ATTRIBUTE {a(NAME=k, VALUE=v)}/>' for k, v in extra)
    return f'            <TASKINSTANCE {a(DESCRIPTION="", FAIL_PARENT_IF_INSTANCE_FAILS="YES", ISENABLED="YES", NAME=name, REUSABLE=reusable, TASKNAME=taskname or name, TASKTYPE=ttype, TREAT_INPUTLINK_AS="AND")}>{at}\n            </TASKINSTANCE>'


def link(fr, to, cond=""):
    return f'            <WORKFLOWLINK {a(CONDITION=cond, FROMTASK=fr, TOTASK=to)}/>'


def container(kind, name, body, desc="", attrs=()):
    at = "".join(f'\n            <ATTRIBUTE {a(NAME=k, VALUE=v)}/>' for k, v in attrs)
    extra = dict(REUSABLE_SCHEDULER="NO", SCHEDULERNAME="sch_DAILY_0230", SERVERNAME="IS_RETAIL", SUSPEND_ON_ERROR="NO") if kind == "WORKFLOW" else {}
    return f'        <{kind} {a(DESCRIPTION=desc, ISENABLED="YES", ISVALID="YES", NAME=name, REUSABLE="YES" if kind == "WORKLET" else "NO", VERSIONNUMBER="1", **extra)}>{at}\n' + "\n".join(body) + f'\n        </{kind}>'


STG_OV = [("SQ_ORDER_LINES", "Source Qualifier", [("Sql Query", "SELECT ORDER_LINES.CHANNEL_CD, ORDER_LINES.ORDER_NO, ORDER_LINES.LINE_NO, ORDER_LINES.PRODUCT_ID, ORDER_LINES.QTY, ORDER_LINES.UNIT_PRICE, ORDER_LINES.DISC_PCT FROM ORDER_LINES WHERE ORDER_LINES.QTY > 0")])]
DIM_OV = [("DIM_CUSTOMER_INS", "Target Definition", [("Insert", "YES"), ("Update as Update", "NO"), ("Update else Insert", "YES"), ("Delete", "NO"), ("Truncate target table option", "NO")]),
          ("DIM_CUSTOMER_UPD", "Target Definition", [("Insert", "NO"), ("Update as Update", "YES"), ("Update else Insert", "NO"), ("Delete", "NO"), ("Truncate target table option", "NO")]),
          ("CUSTOMER_PROFILE", "Target Definition", [("Truncate target table option", "YES")])]

# reusable session (folder level): used by the nested worklet AND by the monthly workflow
S_KPI = sess("s_m_AGG_STORE_KPI", "m_AGG_STORE_KPI", [("Treat source rows as", "Insert"), ("Enable high precision", "YES"), ("Truncate target table option", "YES"),
                                                    ("On Success E-mail User", "edw-support@retail.example")], reusable="YES")

# worklet 1: stage + dimension in parallel, own worklet variable
WKLT_STAGE = container("WORKLET", "wklt_STAGE_AND_DIMS", [
    '            <WORKFLOWVARIABLE DATATYPE="string" DEFAULTVALUE="" DESCRIPTION="load date handed down by the parent" ISNULL="NO" ISPERSISTENT="NO" NAME="$$WKLT_LOAD_DATE" USERDEFINED="YES"/>',
    sess("s_m_STG_SALES", "m_STG_SALES", [("Treat source rows as", "Insert"), ("Enable high precision", "YES"), ("Commit Interval", "10000"),
                                          ("Pre SQL", "TRUNCATE TABLE ERR_SALES_LINE"), ("Truncate target table option", "YES")], STG_OV),
    sess("s_m_DIM_CUSTOMER_SCD1", "m_DIM_CUSTOMER_SCD1", [("Treat source rows as", "Data driven"), ("Enable high precision", "YES")], DIM_OV),
    ti("Start", "Start"), ti("s_m_STG_SALES", "Session"), ti("s_m_DIM_CUSTOMER_SCD1", "Session"),
    link("Start", "s_m_STG_SALES"), link("Start", "s_m_DIM_CUSTOMER_SCD1")], "Staging and dimensions, run in parallel.")

# nested worklet: marts (reusable KPI session) inside the facts worklet
WKLT_MARTS = container("WORKLET", "wklt_MARTS", [ti("Start", "Start"), ti("s_m_AGG_STORE_KPI", "Session", reusable="YES"),
                                                 link("Start", "s_m_AGG_STORE_KPI")], "Data marts on top of the fact (nested in wklt_FACTS).")
WKLT_FACTS = container("WORKLET", "wklt_FACTS", [
    sess("s_m_FACT_SALES", "m_FACT_SALES", [("Treat source rows as", "Insert"), ("Enable high precision", "YES"), ("Truncate target table option", "YES"),
                                            ("Post SQL", "BEGIN DBMS_STATS.GATHER_TABLE_STATS('EDW','FACT_SALES'); END;")]),
    ti("Start", "Start"), ti("s_m_FACT_SALES", "Session"), ti("wklt_MARTS", "Worklet", reusable="YES"),
    link("Start", "s_m_FACT_SALES"), link("s_m_FACT_SALES", "wklt_MARTS", "$s_m_FACT_SALES.PrevTaskStatus = SUCCEEDED")], "Fact load, then the nested marts worklet.")

WF = container("WORKFLOW", "wf_RETAIL_EDW_NIGHTLY", [
    '            <SCHEDULER NAME="sch_DAILY_0230" REUSABLE="NO"><SCHEDULEINFO SCHEDULETYPE="CUSTOMIZED"><STARTTIME STARTDATE="01/01/2025" STARTTIME="02:30:00"/><SCHEDULEOPTIONS><RECURRING DAYS="1"/></SCHEDULEOPTIONS></SCHEDULEINFO></SCHEDULER>',
    ti("Start", "Start"),
    ti("evt_WAIT_ERP_EXTRACT", "Event Wait", [("File Watch Name", "$PMRootDir/indicators/erp_extract.done"), ("Delete Filewatch File", "YES")]),
    ti("wklt_STAGE_AND_DIMS", "Worklet", [("Parameter: $$WKLT_LOAD_DATE", "$$LOAD_DATE")], reusable="YES"),
    ti("dec_DQ_GATE", "Decision", [("Decision Name", "$wklt_STAGE_AND_DIMS.Status = SUCCEEDED AND $s_m_STG_SALES.TgtFailedRows = 0")]),
    ti("wklt_FACTS", "Worklet", reusable="YES"),
    ti("cmd_TOUCH_DONE", "Command", [("Command", "touch $PMRootDir/indicators/edw_nightly.done")]),
    ti("eml_DQ_FAILED", "Email", [("Email User Name", "edw-support@retail.example"), ("Email Subject", "wf_RETAIL_EDW_NIGHTLY: DQ gate failed, fact load skipped")]),
    link("Start", "evt_WAIT_ERP_EXTRACT"), link("evt_WAIT_ERP_EXTRACT", "wklt_STAGE_AND_DIMS"),
    link("wklt_STAGE_AND_DIMS", "dec_DQ_GATE", "$wklt_STAGE_AND_DIMS.PrevTaskStatus = SUCCEEDED"),
    link("dec_DQ_GATE", "wklt_FACTS", "$dec_DQ_GATE.Condition = TRUE"), link("dec_DQ_GATE", "eml_DQ_FAILED", "$dec_DQ_GATE.Condition = FALSE"),
    link("wklt_FACTS", "cmd_TOUCH_DONE", "$wklt_FACTS.PrevTaskStatus = SUCCEEDED")],
    "Nightly retail EDW load", [("Parameter Filename", "$PMRootDir/params/wf_RETAIL_EDW_NIGHTLY.par")])

# second workflow: depends on the nightly one through the indicator file, re-uses the KPI session
WF2 = container("WORKFLOW", "wf_RETAIL_MONTH_CLOSE", [
    ti("Start", "Start"),
    ti("evt_WAIT_NIGHTLY", "Event Wait", [("File Watch Name", "$PMRootDir/indicators/edw_nightly.done"), ("Delete Filewatch File", "NO")]),
    ti("s_m_AGG_STORE_KPI", "Session", reusable="YES"),
    ti("asg_SET_CLOSE_FLAG", "Assignment", [("Assignment", "$$MONTH_CLOSED = 'Y'")]),
    link("Start", "evt_WAIT_NIGHTLY"), link("evt_WAIT_NIGHTLY", "s_m_AGG_STORE_KPI"),
    link("s_m_AGG_STORE_KPI", "asg_SET_CLOSE_FLAG", "$s_m_AGG_STORE_KPI.Status = SUCCEEDED"),
    '            <WORKFLOWVARIABLE DATATYPE="string" DEFAULTVALUE="N" DESCRIPTION="" ISNULL="NO" ISPERSISTENT="YES" NAME="$$MONTH_CLOSED" USERDEFINED="YES"/>'],
    "Month-close KPI refresh; waits for the nightly load.", [("Parameter Filename", "$PMRootDir/params/wf_RETAIL_EDW_NIGHTLY.par")])


def shortcut(name, otype, folder="EDW_SHARED"):
    return f'        <SHORTCUT {a(COMMENTS="", DBDNAME="", FOLDERNAME=folder, NAME=name, OBJECTSUBTYPE="Expression" if otype == "TRANSFORMATION" else "", OBJECTTYPE=otype, REFERENCETYPE="LOCAL", REFOBJECTNAME=name, REPOSITORYNAME="REP_RETAIL_PRD", VERSIONNUMBER="1")}/>'


def FOLDER(name, desc, shared, items):
    return (f'    <FOLDER {a(NAME=name, GROUP="", OWNER="infa_admin", SHARED="SHARED" if shared else "NOTSHARED", DESCRIPTION=desc, PERMISSIONS="rwx---r--", UUID="0b7a1f9e-7d2c-4f1b-9a6c-5d8e2f3a4b1" + ("1" if shared else "0"))}>\n'
            + "\n".join(items) + '\n    </FOLDER>')


SHARED = FOLDER("EDW_SHARED", "Shared reusable objects (mapplets, reusable transformations)", True, [source("CUSTOMERS"), EXP_R_AUDIT, MPLT_CODE, MPLT])
RETAIL = FOLDER("EDW_RETAIL", "Retail EDW nightly", False,
                [source(x) for x in ["ORDERS_WEB", "ORDERS_STORE", "ORDERS_APP", "ORDER_LINES", "PRODUCT_VERSIONS", "FX_RATES", "DIM_CUSTOMER", "STG_SALES_LINE", "FACT_SALES", "STORES", "STORE_TARGETS"]]
                + [shortcut("CUSTOMERS", "SOURCE"), shortcut("EXP_R_AUDIT", "TRANSFORMATION"), shortcut("MPLT_STD_CODE", "MAPPLET"), shortcut("MPLT_STD_CUSTOMER", "MAPPLET")]
                + [target(t) for t in TGT] + [M1, M2, M3, M4, S_KPI, WKLT_STAGE, WKLT_MARTS, WKLT_FACTS, WF, WF2])
xml = ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE POWERMART SYSTEM "powrmart.dtd">\n'
       '<POWERMART CREATION_DATE="11/21/2026 09:14:55" REPOSITORY_VERSION="187.96">\n'
       '<REPOSITORY NAME="REP_RETAIL_PRD" VERSION="187" CODEPAGE="UTF-8" DATABASETYPE="Oracle">\n'
       + SHARED + "\n" + RETAIL + '\n</REPOSITORY>\n</POWERMART>\n')
open(os.path.join(OUT, "wf_RETAIL_EDW_NIGHTLY.xml"), "w").write(xml)
open(os.path.join(OUT, "wf_RETAIL_EDW_NIGHTLY.par"), "w").write(
    "[EDW_RETAIL.WF:wf_RETAIL_EDW_NIGHTLY]\n$$LOAD_DATE=2025-12-31\n$$HIGH_VALUE_EUR=150\n"
    "[EDW_RETAIL.WF:wf_RETAIL_EDW_NIGHTLY.WT:wklt_STAGE_AND_DIMS.ST:s_m_STG_SALES]\n$DBConnection_SRC=ORA_ERP_PRD\n$DBConnection_TGT=ORA_EDW_PRD\n"
    "[EDW_RETAIL.WF:wf_RETAIL_MONTH_CLOSE]\n$$LOAD_DATE=2025-12-31\n")
print("wrote", os.path.join(OUT, "wf_RETAIL_EDW_NIGHTLY.xml"), len(xml), "bytes")
