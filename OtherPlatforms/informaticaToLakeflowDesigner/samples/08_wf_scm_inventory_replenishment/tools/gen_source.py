#!/usr/bin/env python3
"""Writes ../source/wf_SCM_INVENTORY_REPLENISHMENT.xml (POWERMART export, repository REP_SCM_PRD, folders SCM_SHARED
(shared) and SCM_REPLEN) and ../source/wf_SCM_INVENTORY_REPLENISHMENT.par (parameter file).
Six mappings, six sessions (one reusable), three worklet levels, Decision / Event Raise+Wait / Command / Email / Timer."""
import os
from xml.sax.saxutils import quoteattr as Q
HERE = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.join(HERE, "..", "source")
os.makedirs(SRC_DIR, exist_ok=True)


def a(**kw):
    return " ".join(f"{k}={Q(str(v))}" for k, v in kw.items() if v is not None)


def TF(name, ptype, dtype="string", prec=50, scale=0, expr=None, default=None, etype="GENERAL"):
    e = f" EXPRESSION={Q(expr)} EXPRESSIONTYPE={Q(etype)}" if expr is not None else ""
    d = f" DEFAULTVALUE={Q(default)}" if default is not None else ' DEFAULTVALUE=""'
    return f'<TRANSFORMFIELD NAME={Q(name)} DATATYPE={Q(dtype)} PRECISION="{prec}" SCALE="{scale}"{d} PORTTYPE={Q(ptype)}{e}/>'


def TRANS(name, ttype, fields, attrs=(), desc="", reusable="NO", groups=""):
    at = "".join(f'<TABLEATTRIBUTE NAME={Q(k)} VALUE={Q(v)}/>' for k, v in attrs)
    return (f'<TRANSFORMATION DESCRIPTION={Q(desc)} NAME={Q(name)} OBJECTVERSION="1" REUSABLE={Q(reusable)} '
            f'TYPE={Q(ttype)} VERSIONNUMBER="1">\n' + "\n".join(fields) + f"\n{at}{groups}</TRANSFORMATION>")


def INST(name, tname, ttype, kind="TRANSFORMATION", reusable="NO", fromshortcut=False):
    return (f'<INSTANCE NAME={Q(name)} TRANSFORMATION_NAME={Q(tname)} TRANSFORMATION_TYPE={Q(ttype)} '
            f'TYPE={Q(kind)} REUSABLE={Q(reusable)}/>')


def CONN(fi, ti, fields):
    return "\n".join(f'<CONNECTOR FROMFIELD={Q(f)} FROMINSTANCE={Q(fi)} FROMINSTANCETYPE="Source Qualifier" '
                     f'TOFIELD={Q(f)} TOINSTANCE={Q(ti)} TOINSTANCETYPE="Expression"/>' for f in fields)


def chain(names, fields_by):
    out = []
    for x, y in zip(names, names[1:]):
        out.append(CONN(x, y, fields_by.get(x, ["*"])))
    return out


# ------------------------------------------------------------------ fields
def IN(n, dt="string", p=50, s=0): return TF(n, "INPUT", dt, p, s)
def OUT(n, e, dt="string", p=50, s=0): return TF(n, "OUTPUT", dt, p, s, expr=e)
def IO(n, dt="string", p=50, s=0): return TF(n, "INPUT/OUTPUT", dt, p, s)
def VAR(n, e, dt="string", p=50, s=0): return TF(n, "LOCAL VARIABLE", dt, p, s, expr=e)
def PT(n, dt="string", p=50, s=0): return TF(n, "OUTPUT", dt, p, s)
def PASS(n, dt="string", p=50, s=0): return TF(n, "INPUT/OUTPUT", dt, p, s)


# ================================================================== SCM_SHARED (shared folder)
SHARED_SOURCES = []
src_dim_supplier = (
    '<SOURCE BUSINESSNAME="" DATABASETYPE="Oracle" DBDNAME="ORA_SCM_PRD" DESCRIPTION="SCD2 supplier master (valid_from/valid_to)" '
    'NAME="DIM_SUPPLIER" OBJECTVERSION="1" OWNERNAME="SCM_DW" VERSIONNUMBER="1">'
    + "".join(f'<SOURCEFIELD BUSINESSNAME="" DATATYPE="{t}" DESCRIPTION="" FIELDNUMBER="{i}" KEYTYPE="{k}" NAME="{n}" NULLABLE="NULL" PRECISION="{p}" SCALE="0"/>'
              for i, (n, t, p, k) in enumerate([("SUPPLIER_CODE", "varchar2", 20, "PRIMARY KEY"), ("VALID_FROM", "date", 19, "PRIMARY KEY"),
                                                ("SUPPLIER_NAME", "varchar2", 80, "NOT A KEY"), ("SUPPLIER_TIER", "char", 1, "NOT A KEY"),
                                                ("VALID_TO", "date", 19, "NOT A KEY"), ("VERSION_NO", "number", 3, "NOT A KEY")], 1))
    + "</SOURCE>")
EXP_R_TRIM = TRANS("EXP_R_TRIM_UPPER", "Expression", [
    IN("IN_CODE"), OUT("OUT_CODE_CLEAN", "UPPER(LTRIM(RTRIM(IN_CODE)))")],
    desc="Reusable: trim and upper-case a business code (supplier, SKU, category).", reusable="YES")
SHARED_FOLDER = (f'<FOLDER NAME="SCM_SHARED" GROUP="" OWNER="scm_admin" SHARED="SHARED" DESCRIPTION="Shared reusable objects" '
                 f'PERMISSIONS="rwx---r--" UUID="7c1e0a22-0b1d-4a8e-9e3f-2d5b6a7c8d90">\n{src_dim_supplier}\n{EXP_R_TRIM}\n</FOLDER>')

# ================================================================== SCM_REPLEN sources / targets
def src_flat(name, cols):
    return ('<SOURCE BUSINESSNAME="" DATABASETYPE="Flat File" DBDNAME="" DESCRIPTION="Supplier product feed (CSV, header row)" '
            f'NAME={Q(name)} OBJECTVERSION="1" OWNERNAME="" VERSIONNUMBER="1">'
            + "".join(f'<SOURCEFIELD BUSINESSNAME="" DATATYPE="string" DESCRIPTION="" FIELDNUMBER="{i}" KEYTYPE="NOT A KEY" NAME={Q(c)} NULLABLE="NULL" PRECISION="200" SCALE="0"/>'
                      for i, c in enumerate(cols, 1)) + "</SOURCE>")


def src_ora(name, cols, owner="SCM_DW"):
    return (f'<SOURCE BUSINESSNAME="" DATABASETYPE="Oracle" DBDNAME="ORA_SCM_PRD" DESCRIPTION="" NAME={Q(name)} '
            f'OBJECTVERSION="1" OWNERNAME={Q(owner)} VERSIONNUMBER="1">'
            + "".join(f'<SOURCEFIELD BUSINESSNAME="" DATATYPE="{t}" DESCRIPTION="" FIELDNUMBER="{i}" KEYTYPE="NOT A KEY" NAME={Q(c)} NULLABLE="NULL" PRECISION="{p}" SCALE="{s}"/>'
                      for i, (c, t, p, s) in enumerate(cols, 1)) + "</SOURCE>")


SRC_PRODUCT_FEED = src_flat("PRODUCT_FEED", ["feed_seq", "sku_raw", "product_name_raw", "category_raw", "brand_raw",
                                            "unit_cost_raw", "upc_raw", "status_raw"])
SRC_ASN_RAW = src_flat("ASN_XML_RAW", ["asn_file_name", "xml_doc"])
SRC_INV = src_ora("INV_SNAPSHOT_STAGE", [("SNAPSHOT_DATE", "date", 19, 0), ("SKU_KEY", "varchar2", 20, 0), ("LOC_CODE", "char", 4, 0),
                                         ("ON_HAND_QTY", "number", 12, 0), ("ON_ORDER_QTY", "number", 12, 0), ("BATCH_ID", "varchar2", 30, 0)])
SRC_LOC = src_ora("LOC_MASTER", [("LOC_CODE", "char", 4, 0), ("LOC_NAME", "varchar2", 80, 0), ("LOC_REGION", "varchar2", 40, 0),
                                 ("LOC_TYPE", "varchar2", 10, 0), ("ACTIVE_FLAG", "char", 1, 0), ("EFFECTIVE_FROM", "date", 19, 0)])
SRC_LEAD = src_ora("LEAD_TIME_MASTER", [("SKU_KEY", "varchar2", 20, 0), ("LEAD_DAYS", "number", 3, 0), ("SAFETY_DAYS", "number", 3, 0)])
SRC_DIM_PRODUCT = src_ora("DIM_PRODUCT", [("PRODUCT_KEY", "varchar2", 20, 0), ("PRODUCT_NAME", "varchar2", 120, 0), ("CATEGORY", "varchar2", 30, 0),
                                          ("BRAND", "varchar2", 40, 0), ("UNIT_COST", "number", 10, 2), ("UPC", "varchar2", 14, 0),
                                          ("STATUS", "varchar2", 20, 0), ("LAST_FEED_SEQ", "number", 10, 0)])
SRC_STG_ASN = src_ora("STG_ASN_LINE", [("ASN_NO", "varchar2", 20, 0), ("LINE_NO", "number", 4, 0), ("SUPPLIER_CODE", "varchar2", 20, 0),
                                       ("LOC_CODE", "char", 4, 0), ("SHIP_DATE", "date", 19, 0), ("SHIP_TS", "date", 19, 0),
                                       ("RECEIPT_TS", "date", 19, 0), ("SKU_KEY", "varchar2", 20, 0), ("QTY", "number", 8, 0), ("UNIT_CODE", "varchar2", 4, 0)])
SRC_INV_DOS = src_ora("INV_DOS_OOS", [("SKU_KEY", "varchar2", 20, 0), ("LOC_CODE", "char", 4, 0), ("SNAPSHOT_DATE", "date", 19, 0),
                                      ("ON_HAND_QTY", "number", 12, 0), ("CONSUMED_QTY", "number", 12, 0), ("DAYS_OF_SUPPLY", "number", 12, 2),
                                      ("OOS_STREAK", "number", 5, 0)])

def tgt(name, cols, desc=""):
    return (f'<TARGET BUSINESSNAME="" CONSTRAINT="" DATABASETYPE="Oracle" DESCRIPTION={Q(desc)} NAME={Q(name)} OBJECTVERSION="1" '
            f'TABLEOPTIONS="" VERSIONNUMBER="1">'
            + "".join(f'<TARGETFIELD BUSINESSNAME="" DATATYPE="{t}" DESCRIPTION="" FIELDNUMBER="{i}" KEYTYPE="NOT A KEY" NAME={Q(c)} NULLABLE="NULL" PRECISION="{p}" SCALE="{s}"/>'
                      for i, (c, t, p, s) in enumerate(cols, 1)) + "</TARGET>")

TGT_PRODUCT = tgt("DIM_PRODUCT", [("PRODUCT_KEY", "varchar2", 20, 0), ("PRODUCT_NAME", "varchar2", 120, 0), ("CATEGORY", "varchar2", 30, 0),
                                  ("BRAND", "varchar2", 40, 0), ("UNIT_COST", "number", 10, 2), ("UPC", "varchar2", 14, 0),
                                  ("STATUS", "varchar2", 20, 0), ("LAST_FEED_SEQ", "number", 10, 0)], "Product master (merge by key)")
TGT_PRODUCT_REJ = tgt("DIM_PRODUCT_REJECT", [("FEED_SEQ", "number", 10, 0), ("SKU_RAW", "varchar2", 40, 0), ("PRODUCT_NAME_RAW", "varchar2", 200, 0),
                                             ("CATEGORY_RAW", "varchar2", 40, 0), ("BRAND_RAW", "varchar2", 60, 0), ("UNIT_COST_RAW", "varchar2", 20, 0),
                                             ("UPC_RAW", "varchar2", 30, 0), ("STATUS_RAW", "varchar2", 30, 0), ("REJECT_REASON", "varchar2", 30, 0)])
TGT_STG_ASN = tgt("STG_ASN_LINE", [("ASN_NO", "varchar2", 20, 0), ("LINE_NO", "number", 4, 0), ("SUPPLIER_CODE", "varchar2", 20, 0), ("LOC_CODE", "char", 4, 0),
                                   ("SHIP_DATE", "date", 19, 0), ("SHIP_TS", "date", 19, 0), ("RECEIPT_TS", "date", 19, 0), ("SKU_KEY", "varchar2", 20, 0),
                                   ("QTY", "number", 8, 0), ("UNIT_CODE", "varchar2", 4, 0)])
TGT_ASN_REJ = tgt("ASN_REJECT", [("ASN_NO", "varchar2", 20, 0), ("LINE_NO", "number", 4, 0), ("SKU_RAW", "varchar2", 40, 0), ("QTY_RAW", "varchar2", 20, 0),
                                 ("SHIP_DATE_RAW", "varchar2", 20, 0), ("REJECT_REASON", "varchar2", 30, 0)])
TGT_ASN_ENRICH = tgt("ASN_LINE_ENRICHED", [("ASN_NO", "varchar2", 20, 0), ("LINE_NO", "number", 4, 0), ("SUPPLIER_CODE", "varchar2", 20, 0),
                                           ("SUPPLIER_NAME", "varchar2", 80, 0), ("SUPPLIER_TIER", "char", 1, 0), ("LOC_CODE", "char", 4, 0),
                                           ("LOC_REGION", "varchar2", 40, 0), ("LOC_TYPE", "varchar2", 10, 0), ("SHIP_DATE", "date", 19, 0),
                                           ("SKU_KEY", "varchar2", 20, 0), ("QTY", "number", 8, 0), ("UNIT_CODE", "varchar2", 4, 0),
                                           ("LEAD_HOURS", "number", 10, 2), ("NEXT_REVIEW_DT", "date", 19, 0)])
TGT_DELTA = tgt("INV_DELTA_DAILY", [("SKU_KEY", "varchar2", 20, 0), ("LOC_CODE", "char", 4, 0), ("PRODUCT_NAME", "varchar2", 120, 0),
                                    ("YEST_QTY", "number", 12, 0), ("TODAY_QTY", "number", 12, 0), ("DELTA_QTY", "number", 12, 0),
                                    ("MISSING_TODAY_FLAG", "char", 1, 0)])
TGT_DOS = tgt("INV_DOS_OOS", [("SKU_KEY", "varchar2", 20, 0), ("LOC_CODE", "char", 4, 0), ("SNAPSHOT_DATE", "date", 19, 0), ("ON_HAND_QTY", "number", 12, 0),
                              ("CONSUMED_QTY", "number", 12, 0), ("DAYS_OF_SUPPLY", "number", 12, 2), ("OOS_STREAK", "number", 5, 0)])
TGT_KPI = tgt("STORE_REPLEN_KPI", [("LOC_CODE", "char", 4, 0), ("N_SKUS", "number", 8, 0), ("OOS_SKUS", "number", 8, 0), ("OOS_SKUS_GT2", "number", 8, 0),
                                   ("MEDIAN_DOS", "number", 12, 2), ("P90_DOS", "number", 12, 2), ("FIRST_SKU", "varchar2", 20, 0),
                                   ("LAST_SKU", "varchar2", 20, 0), ("MAX_OOS_STREAK", "number", 5, 0)])
TGT_RANK = tgt("STORE_SKU_RANK", [("LOC_CODE", "char", 4, 0), ("RANK_KIND", "varchar2", 20, 0), ("RANK_INDEX", "number", 4, 0), ("SKU_KEY", "varchar2", 20, 0),
                                  ("OOS_STREAK", "number", 5, 0), ("DAYS_OF_SUPPLY", "number", 12, 2)])
TGT_ROP = tgt("REORDER_POINT", [("SKU_KEY", "varchar2", 20, 0), ("LOC_CODE", "char", 4, 0), ("SNAPSHOT_DATE", "date", 19, 0), ("DAILY_DEMAND", "number", 12, 0),
                                ("LEAD_DAYS", "number", 3, 0), ("SAFETY_DAYS", "number", 3, 0), ("REORDER_POINT", "number", 12, 0),
                                ("DOS_1DP", "number", 12, 1), ("MONTH_START", "date", 19, 0), ("NEXT_REVIEW_DT", "date", 19, 0)])
TGT_ROP_REJ = tgt("REORDER_POINT_REJECT", [("SKU_KEY", "varchar2", 20, 0), ("LOC_CODE", "char", 4, 0), ("SNAPSHOT_DATE", "date", 19, 0), ("REJECT_REASON", "varchar2", 30, 0)])
TGT_DIM_REJ_NOTE = ""

# ================================================================== mapping M1 m_ASN_XML_LOAD
M1_T = [
    TRANS("XML_PARSER_ASN", "XML Parser", [IN("XML_DOC", "text", 4000), OUT("ASN_NO", "Header/AsnNo"), OUT("SUPPLIER_CODE", "Header/SupplierCode"),
                                             OUT("LOC_CODE_TXT", "Header/LocCode"), OUT("SHIP_DATE_TXT", "Header/ShipDate"),
                                             OUT("SHIP_TS_TXT", "Header/ShipTs"), OUT("RECEIPT_TS_TXT", "Header/ReceiptTs"),
                                             OUT("LINE_SKU_TXT", "Lines/Line/Sku"), OUT("LINE_QTY_TXT", "Lines/Line/Qty"),
                                             OUT("LINE_UNIT_TXT", "Lines/Line/UnitCode")],
          desc="Parses the supplier ASN XML document (Header and Lines/Line groups, one output row per Line)."),
    TRANS("EXP_ASN_HEADER", "Expression", [IN("ASN_NO"), IN("SUPPLIER_CODE"), IN("LOC_CODE_TXT"), IN("SHIP_DATE_TXT"), IN("SHIP_TS_TXT"),
                                           IN("RECEIPT_TS_TXT"), IN("LINE_SKU_TXT"), IN("LINE_QTY_TXT"), IN("LINE_UNIT_TXT"),
                                           OUT("O_ASN_NO", "LTRIM(RTRIM(ASN_NO))", "string", 20),
                                           OUT("O_SUPPLIER_CODE", "UPPER(LTRIM(RTRIM(SUPPLIER_CODE)))", "string", 20),
                                           OUT("O_LOC_CODE", "LPAD(LTRIM(RTRIM(LOC_CODE_TXT)), 4, '0')", "string", 4),
                                           OUT("O_SHIP_DATE", "IIF(IS_DATE(LTRIM(RTRIM(SHIP_DATE_TXT)), 'YYYY-MM-DD'), TO_DATE(LTRIM(RTRIM(SHIP_DATE_TXT)), 'YYYY-MM-DD'), IIF(IS_DATE(LTRIM(RTRIM(SHIP_DATE_TXT)), 'DD/MM/YYYY'), TO_DATE(LTRIM(RTRIM(SHIP_DATE_TXT)), 'DD/MM/YYYY'), TO_DATE(LTRIM(RTRIM(SHIP_DATE_TXT)), 'YYYYMMDD')))", "date", 19),
                                           OUT("O_SHIP_TS", "TO_DATE(SHIP_TS_TXT, 'YYYY-MM-DD HH24:MI:SS')", "date", 19),
                                           OUT("O_RECEIPT_TS", "TO_DATE(RECEIPT_TS_TXT, 'YYYY-MM-DD HH24:MI:SS')", "date", 19),
                                           OUT("O_SKU_RAW", "LINE_SKU_TXT", "string", 40), OUT("O_QTY_RAW", "LINE_QTY_TXT", "string", 20),
                                           OUT("O_UNIT_CODE", "IIF(ISNULL(LTRIM(RTRIM(LINE_UNIT_TXT))) OR LTRIM(RTRIM(LINE_UNIT_TXT)) = '', 'EA', UPPER(LTRIM(RTRIM(LINE_UNIT_TXT))))", "string", 4)],
          desc="EXP_ASN_HEADER: trim, supplier upper, LPAD location to 4, three ship-date formats, timestamps."),
    TRANS("EXP_ASN_LINE_CHECK", "Expression", [IN("O_SKU_RAW"), IN("O_QTY_RAW"), IN("O_SHIP_DATE"), IN("O_ASN_NO"), IN("O_UNIT_CODE"),
                                               IN("O_SUPPLIER_CODE"), IN("O_LOC_CODE"), IN("O_SHIP_TS"), IN("O_RECEIPT_TS"),
                                               VAR("V_SKU_CLEAN", "UPPER(REPLACECHR(0, LTRIM(RTRIM(O_SKU_RAW)), '_', '-'))", "string", 20),
                                               VAR("V_QTY_IS_NUM", "IS_NUMBER(O_QTY_RAW)", "string", 1),
                                               VAR("v_LINE_NO", "IIF(O_ASN_NO = v_LAST_ASN, v_LINE_NO + 1, 1)", "number", 4),
                                               VAR("v_LAST_ASN", "O_ASN_NO", "string", 20),
                                               OUT("O_LINE_NO", "v_LINE_NO", "number", 4),
                                               OUT("O_SKU_KEY", "V_SKU_CLEAN", "string", 20),
                                               OUT("O_SKU_OK", "IIF(REG_MATCH(V_SKU_CLEAN, 'SKU-[0-9]{5}'), 'Y', 'N')", "string", 1),
                                               OUT("O_QTY", "IIF(V_QTY_IS_NUM, TO_INTEGER(O_QTY_RAW), -1)", "number", 8),
                                               OUT("O_REJECT_REASON", "IIF(ISNULL(O_SHIP_DATE), 'BAD_SHIP_DATE', IIF(REG_MATCH(V_SKU_CLEAN, 'SKU-[0-9]{5}') = 0, 'BAD_SKU', IIF(NOT V_QTY_IS_NUM OR TO_INTEGER(O_QTY_RAW) <= 0, 'BAD_QTY', NULL)))", "string", 30)],
          desc="v_LINE_NO: row-order variable port (document order within an ASN). Line-level validation: SKU via REG_MATCH (whole string), REPLACECHR underscores, IS_NUMBER on qty; reject reason priority: ship date, SKU, qty."),
    TRANS("UPD_ASN_LINE", "Update Strategy", [IN("O_ASN_NO"), IN("O_LINE_NO", "number", 4), IN("O_SUPPLIER_CODE"), IN("O_LOC_CODE"), IN("O_SHIP_DATE"),
                                             IN("O_SHIP_TS"), IN("O_RECEIPT_TS"), IN("O_SKU_KEY"), IN("O_QTY"), IN("O_UNIT_CODE"),
                                             IN("O_SKU_RAW"), IN("O_QTY_RAW"), IN("O_REJECT_REASON"),
                                             OUT("UPDATE_STRATEGY", "IIF(ISNULL(O_REJECT_REASON), DD_INSERT, DD_REJECT)", "number", 2)],
          attrs=[("Update Strategy Expression", "IIF(ISNULL(O_REJECT_REASON), DD_INSERT, DD_REJECT)"), ("Forward Rejected Rows", "YES")],
          desc="DD_REJECT invalid lines and forward them to ASN_REJECT (Forward Rejected Rows = YES)."),
]
# Sequence of M1 pipeline: source -> parser -> header -> line check -> joiner (header to lines is implicit in the parser groups) -> update strategy
M1_SOURCE = [SRC_ASN_RAW]
M1_INSTS = [INST("SRC_ASN_XML_RAW", "ASN_XML_RAW", "Source Definition", "SOURCE"), INST("XML_PARSER_ASN", "XML_PARSER_ASN", "XML Parser"),
            INST("EXP_ASN_HEADER", "EXP_ASN_HEADER", "Expression"), INST("EXP_ASN_LINE_CHECK", "EXP_ASN_LINE_CHECK", "Expression"),
            INST("UPD_ASN_LINE", "UPD_ASN_LINE", "Update Strategy"), INST("TGT_STG_ASN_LINE", "STG_ASN_LINE", "Target Definition", "TARGET"),
            INST("TGT_ASN_REJECT", "ASN_REJECT", "Target Definition", "TARGET")]

# ================================================================== mapping M2 m_PRODUCT_DYN_CACHE
M2_T = [
    TRANS("EXP_NORMALIZE", "Expression", [IN("FEED_SEQ", "number", 10), IN("SKU_RAW"), IN("PRODUCT_NAME_RAW"), IN("CATEGORY_RAW"), IN("BRAND_RAW"),
                                          IN("UNIT_COST_RAW"), IN("UPC_RAW"), IN("STATUS_RAW"),
                                          OUT("O_PRODUCT_KEY", "UPPER(LTRIM(RTRIM(SKU_RAW)))", "string", 20),
                                          OUT("O_PRODUCT_NAME", "LTRIM(RTRIM(PRODUCT_NAME_RAW))", "string", 120),
                                          OUT("O_CATEGORY", "UPPER(LTRIM(RTRIM(CATEGORY_RAW)))", "string", 30),
                                          OUT("O_BRAND", "IIF(ISNULL(LTRIM(RTRIM(BRAND_RAW))) OR LTRIM(RTRIM(BRAND_RAW)) = '', 'UNBRANDED', UPPER(LTRIM(RTRIM(BRAND_RAW))))", "string", 40),
                                          OUT("O_UNIT_COST", "ROUND(TO_DECIMAL(LTRIM(RTRIM(UNIT_COST_RAW)), 12, 4), 2)", "decimal", 10, 2),
                                          OUT("O_UPC", "LTRIM(RTRIM(UPC_RAW))", "string", 14),
                                          OUT("O_STATUS", "DECODE(UPPER(LTRIM(RTRIM(STATUS_RAW))), 'ACTIVE', 'ACTIVE', 'DISC', 'DISCONTINUED', 'SUSPENDED', 'SUSPENDED', 'UNKNOWN')", "string", 20),
                                          OUT("O_REJECT_REASON", "IIF(NOT REG_MATCH(UPPER(LTRIM(RTRIM(SKU_RAW))), 'SKU-[0-9]{5}'), 'BAD_SKU', IIF(NOT REG_MATCH(LTRIM(RTRIM(UPC_RAW)), '[0-9]{12,13}'), 'BAD_UPC', IIF(NOT IS_NUMBER(UNIT_COST_RAW) OR TO_DECIMAL(UNIT_COST_RAW, 12, 4) < 0, 'BAD_COST', NULL))))", "string", 30)],
          desc="Normalize product keys (trim, upper), default brand UNBRANDED, cost ROUND 2, status DECODE, reject reason."),
    TRANS("FIL_VALID_PRODUCT", "Filter", [IN("FEED_SEQ", "number", 10), IN("O_PRODUCT_KEY", "string", 20), PASS("O_REJECT_REASON", "string", 30)],
          attrs=[("Filter Condition", "ISNULL(O_REJECT_REASON)")], desc="Invalid rows go to DIM_PRODUCT_REJECT (excluded)."),
    TRANS("LKP_DIM_PRODUCT", "Lookup Procedure", [IN("IN_PRODUCT_KEY", "string", 20), IN("IN_PRODUCT_NAME", "string", 120), IN("IN_CATEGORY", "string", 30),
                                                  IN("IN_BRAND", "string", 40), IN("IN_UNIT_COST", "decimal", 10, 2), IN("IN_UPC", "string", 14),
                                                  IN("IN_STATUS", "string", 20), IN("IN_FEED_SEQ", "number", 10),
                                                  TF("PRODUCT_KEY", "LOOKUP", "string", 20), TF("PRODUCT_NAME", "LOOKUP", "string", 120),
                                                  TF("CATEGORY", "LOOKUP", "string", 30), TF("BRAND", "LOOKUP", "string", 40),
                                                  TF("UNIT_COST", "LOOKUP", "decimal", 10, 2), TF("UPC", "LOOKUP", "string", 14),
                                                  TF("STATUS", "LOOKUP", "string", 20), TF("LAST_FEED_SEQ", "LOOKUP", "number", 10),
                                                  OUT("NEWLOOKUPROW", "NEWLOOKUPROW", "number", 1)],
          attrs=[("Lookup table name", "DIM_PRODUCT"), ("Lookup policy on multiple match", "Use First Value"),
                 ("Dynamic Lookup Cache", "YES"), ("Output Old Value On Update", "NO"), ("Insert Else Update", "YES"),
                 ("Update Else Insert", "NO"), ("Lookup condition", "PRODUCT_KEY = IN_PRODUCT_KEY"),
                 ("Ignore in comparison", "LAST_FEED_SEQ"), ("Lookup Cache Persistent", "NO")],
          desc="Dynamic lookup cache on DIM_PRODUCT. Rows inserted or updated during the run are visible to later rows (insert new rows within the same load). NEWLOOKUPROW: 0 no change, 1 insert, 2 update."),
    TRANS("RTR_PRODUCT_CHANGES", "Router", [IN("PRODUCT_KEY", "string", 20), IN("NEWLOOKUPROW", "number", 1)],
          attrs=[("INSERT group", "NEWLOOKUPROW = 1"), ("UPDATE group", "NEWLOOKUPROW = 2"), ("OUTPUT/DEFAULT", "NEWLOOKUPROW = 0 (no change, dropped)")],
          desc="Route dynamic cache actions: INSERT (1), UPDATE (2), DEFAULT (0)."),
    TRANS("UPD_PRODUCT", "Update Strategy", [IN("PRODUCT_KEY", "string", 20), OUT("UPDATE_STRATEGY", "IIF(NEWLOOKUPROW = 1, DD_INSERT, DD_UPDATE)", "number", 2)],
          attrs=[("Update Strategy Expression", "IIF(NEWLOOKUPROW = 1, DD_INSERT, DD_UPDATE)")], desc="DD_INSERT for new keys, DD_UPDATE for changed keys."),
]
M2_INSTS = [INST("SRC_PRODUCT_FEED", "PRODUCT_FEED", "Source Definition", "SOURCE"), INST("EXP_NORMALIZE", "EXP_NORMALIZE", "Expression"),
            INST("FIL_VALID_PRODUCT", "FIL_VALID_PRODUCT", "Filter"), INST("LKP_DIM_PRODUCT", "LKP_DIM_PRODUCT", "Lookup Procedure"),
            INST("RTR_PRODUCT_CHANGES", "RTR_PRODUCT_CHANGES", "Router"), INST("UPD_PRODUCT", "UPD_PRODUCT", "Update Strategy"),
            INST("TGT_DIM_PRODUCT", "DIM_PRODUCT", "Target Definition", "TARGET"), INST("TGT_DIM_PRODUCT_REJECT", "DIM_PRODUCT_REJECT", "Target Definition", "TARGET")]

# ================================================================== mapping M3 m_ASN_ENRICH
M3_T = [
    TRANS("EXP_ENRICH", "Expression", [IN("ASN_NO"), IN("LINE_NO", "number", 4), IN("SUPPLIER_CODE", "string", 20), IN("LOC_CODE", "string", 4),
                                       IN("SHIP_DATE", "date", 19), IN("SHIP_TS", "date", 19), IN("RECEIPT_TS", "date", 19), IN("SKU_KEY", "string", 20),
                                       IN("QTY", "number", 8), IN("UNIT_CODE", "string", 4),
                                       OUT("O_LEAD_HOURS", "ROUND(DATE_DIFF(RECEIPT_TS, SHIP_TS, 'HH'), 2)", "decimal", 10, 2),
                                       OUT("O_NEXT_REVIEW_DT", "ADD_TO_DATE(SHIP_DATE, 'MM', 1)", "date", 19),
                                       OUT("O_ASN_SEQ", "REG_EXTRACT(ASN_NO, 'ASN-[0-9]{4}-([0-9]{6})', 1)", "string", 6)],
          desc="DATE_DIFF in hours (rounded 2 dp), ADD_TO_DATE one month for the next review date, REG_EXTRACT the 6-digit ASN sequence (whole string)."),
    TRANS("LKP_SUPPLIER_SCD", "Lookup Procedure", [IN("IN_SUPPLIER_CODE", "string", 20), IN("IN_SHIP_DATE", "date", 19), IN("IN_ASN_NO", "string", 20),
                                                   IN("IN_LINE_NO", "number", 4),
                                                   TF("SUPPLIER_NAME", "LOOKUP", "string", 80), TF("SUPPLIER_TIER", "LOOKUP", "string", 1),
                                                   TF("VALID_FROM", "LOOKUP", "date", 19), TF("VALID_TO", "LOOKUP", "date", 19)],
          attrs=[("Lookup table name", "DIM_SUPPLIER"), ("Lookup condition", "SUPPLIER_CODE = IN_SUPPLIER_CODE AND VALID_FROM <= IN_SHIP_DATE AND VALID_TO >= IN_SHIP_DATE"),
                 ("Lookup policy on multiple match", "Use First Value"), ("Lookup Source Filter", ""), ("Lookup Sql Override", "")],
          desc="Range lookup on the SCD2 supplier table. Overlapping versions: Use First Value (cache order SUPPLIER_CODE, VALID_FROM ASC)."),
    TRANS("LKP_LOCATION", "Lookup Procedure", [IN("IN_LOC_CODE", "string", 4), TF("LOC_REGION", "LOOKUP", "string", 40), TF("LOC_TYPE", "LOOKUP", "string", 10)],
          attrs=[("Lookup table name", "LOC_MASTER"), ("Lookup policy on multiple match", "Use First Value"),
                 ("Lookup Sql Override", "SELECT LOC_MASTER.LOC_CODE AS LOC_CODE, LOC_MASTER.LOC_REGION AS LOC_REGION, LOC_MASTER.LOC_TYPE AS LOC_TYPE "
                                         "FROM LOC_MASTER WHERE LOC_MASTER.ACTIVE_FLAG = 'Y' ORDER BY LOC_MASTER.LOC_CODE, LOC_MASTER.EFFECTIVE_FROM DESC")],
          desc="SQL override: only active locations, newest effective row first (Use First Value)."),
]
M3_INSTS = [INST("SRC_STG_ASN_LINE", "STG_ASN_LINE", "Source Definition", "SOURCE"), INST("EXP_ENRICH", "EXP_ENRICH", "Expression"),
            INST("LKP_SUPPLIER_SCD", "LKP_SUPPLIER_SCD", "Lookup Procedure"), INST("EXP_R_TRIM_UPPER", "EXP_R_TRIM_UPPER", "Expression", reusable="NO"),
            INST("LKP_LOCATION", "LKP_LOCATION", "Lookup Procedure"), INST("TGT_ASN_LINE_ENRICHED", "ASN_LINE_ENRICHED", "Target Definition", "TARGET")]

# ================================================================== mapping M4 m_INV_SNAPSHOT_DELTA_DOS
M4_T = [
    TRANS("SRT_DISTINCT_SNAPSHOT", "Sorter", [IN("SNAPSHOT_DATE", "date", 19), IN("SKU_KEY", "string", 20), IN("LOC_CODE", "string", 4),
                                              IN("ON_HAND_QTY", "number", 12), IN("ON_ORDER_QTY", "number", 12), IN("BATCH_ID", "string", 30)],
          attrs=[("Sorter Distinct", "YES"), ("Case Sensitive String Comparison", "YES"), ("Sorter Cache Size", "8388608")],
          desc="Sorter Distinct on all ports: removes exact duplicate extract rows."),
    TRANS("FIL_YESTERDAY", "Filter", [IN("SNAPSHOT_DATE", "date", 19)], attrs=[("Filter Condition", "SNAPSHOT_DATE = ADD_TO_DATE(TO_DATE($$LOAD_DATE,'YYYY-MM-DD'), 'DD', -1)")]),
    TRANS("FIL_TODAY", "Filter", [IN("SNAPSHOT_DATE", "date", 19)], attrs=[("Filter Condition", "SNAPSHOT_DATE = TO_DATE($$LOAD_DATE,'YYYY-MM-DD')")]),
    TRANS("SRT_YESTERDAY", "Sorter", [IN("SKU_KEY", "string", 20), IN("LOC_CODE", "string", 4), IN("ON_HAND_QTY", "number", 12)],
          attrs=[("Sorted Ports", "2")], desc="Sorted input for JNR_TODAY_VS_YESTERDAY (master)."),
    TRANS("SRT_TODAY", "Sorter", [IN("SKU_KEY", "string", 20), IN("LOC_CODE", "string", 4), IN("ON_HAND_QTY", "number", 12)],
          attrs=[("Sorted Ports", "2")], desc="Sorted input (detail)."),
    TRANS("JNR_TODAY_VS_YESTERDAY", "Joiner", [IN("SKU_KEY_M", "string", 20), IN("LOC_CODE_M", "string", 4), IN("YEST_QTY", "number", 12),
                                               IN("SKU_KEY_D", "string", 20), IN("LOC_CODE_D", "string", 4), IN("TODAY_QTY", "number", 12)],
          attrs=[("Join Type", "Detail Outer Join"), ("Sorted Input", "YES"), ("Join Condition", "SKU_KEY_M = SKU_KEY_D AND LOC_CODE_M = LOC_CODE_D")],
          desc="Joiner, Sorted Input, Detail Outer: master = yesterday, so every yesterday row is kept (today NULL when missing)."),
    TRANS("JNR_PRODUCT_MASTER_OUTER", "Joiner", [IN("PRODUCT_KEY", "string", 20), IN("PRODUCT_NAME", "string", 120), IN("SKU_KEY", "string", 20),
                                                 IN("LOC_CODE", "string", 4), IN("YEST_QTY", "number", 12), IN("TODAY_QTY", "number", 12)],
          attrs=[("Join Type", "Master Outer Join"), ("Join Condition", "PRODUCT_KEY = SKU_KEY")],
          desc="Joiner Master Outer: master = DIM_PRODUCT, detail = the delta rows, so every delta row is kept."),
    TRANS("EXP_DELTA", "Expression", [IN("SKU_KEY"), IN("LOC_CODE"), IN("PRODUCT_NAME"), IN("YEST_QTY", "number", 12), IN("TODAY_QTY", "number", 12),
                                      OUT("O_DELTA_QTY", "IIF(ISNULL(TODAY_QTY), 0, TODAY_QTY) - YEST_QTY", "number", 12),
                                      OUT("O_MISSING_TODAY", "IIF(ISNULL(TODAY_QTY), 'Y', 'N')", "string", 1)]),
    TRANS("SRT_HISTORY", "Sorter", [IN("SKU_KEY", "string", 20), IN("LOC_CODE", "string", 4), IN("SNAPSHOT_DATE", "date", 19), IN("ON_HAND_QTY", "number", 12)],
          attrs=[("Sorted Ports", "3")], desc="Pipeline C: full history sorted by SKU, location, snapshot date (order for the variable ports)."),
    TRANS("EXP_DOS_VARIABLES", "Expression", [IN("SKU_KEY"), IN("LOC_CODE"), IN("SNAPSHOT_DATE"), IN("ON_HAND_QTY", "number", 12),
                                              VAR("V_SAME_KEY", "IIF(SKU_KEY || LOC_CODE = v_PREV_KEY, 1, 0)", "number", 1),
                                              VAR("V_CONSUMED", "IIF(V_SAME_KEY = 1 AND v_PREV_QTY > ON_HAND_QTY, v_PREV_QTY - ON_HAND_QTY, 0)", "number", 12),
                                              VAR("V_OOS_STREAK", "IIF(ON_HAND_QTY <= 0, IIF(V_SAME_KEY = 1 AND v_PREV_QTY <= 0, v_OOS_STREAK + 1, 1), 0)", "number", 5),
                                              VAR("v_PREV_KEY", "SKU_KEY || LOC_CODE", "string", 30),
                                              VAR("v_PREV_QTY", "ON_HAND_QTY", "number", 12),
                                              OUT("O_CONSUMED_QTY", "V_CONSUMED", "number", 12),
                                              OUT("O_DAYS_OF_SUPPLY", "IIF(V_CONSUMED > 0, ROUND(ON_HAND_QTY / V_CONSUMED, 2), NULL)", "decimal", 12, 2),
                                              OUT("O_OOS_STREAK", "V_OOS_STREAK", "number", 5)],
          desc="Variable ports with state across rows: previous snapshot per SKU+location; OOS streak resets when stock > 0."),
]
M4_INSTS = [INST("SRC_INV_SNAPSHOT_STAGE", "INV_SNAPSHOT_STAGE", "Source Definition", "SOURCE"),
            INST("SRT_DISTINCT_SNAPSHOT", "SRT_DISTINCT_SNAPSHOT", "Sorter"), INST("FIL_YESTERDAY", "FIL_YESTERDAY", "Filter"),
            INST("FIL_TODAY", "FIL_TODAY", "Filter"), INST("SRT_YESTERDAY", "SRT_YESTERDAY", "Sorter"), INST("SRT_TODAY", "SRT_TODAY", "Sorter"),
            INST("JNR_TODAY_VS_YESTERDAY", "JNR_TODAY_VS_YESTERDAY", "Joiner"), INST("SRC_DIM_PRODUCT", "DIM_PRODUCT", "Source Definition", "SOURCE"),
            INST("JNR_PRODUCT_MASTER_OUTER", "JNR_PRODUCT_MASTER_OUTER", "Joiner"), INST("EXP_DELTA", "EXP_DELTA", "Expression"),
            INST("TGT_INV_DELTA_DAILY", "INV_DELTA_DAILY", "Target Definition", "TARGET"), INST("SRT_HISTORY", "SRT_HISTORY", "Sorter"),
            INST("EXP_DOS_VARIABLES", "EXP_DOS_VARIABLES", "Expression"), INST("TGT_INV_DOS_OOS", "INV_DOS_OOS", "Target Definition", "TARGET")]

# ================================================================== mapping M5 m_STORE_REPLEN_KPI
M5_T = [
    TRANS("FIL_TODAY_SCOPE", "Filter", [IN("SKU_KEY", "string", 20), IN("LOC_CODE", "string", 4), IN("SNAPSHOT_DATE", "date", 19),
                                        IN("ON_HAND_QTY", "number", 12), IN("DAYS_OF_SUPPLY", "decimal", 12, 2), IN("OOS_STREAK", "number", 5)],
          attrs=[("Filter Condition", "SNAPSHOT_DATE = TO_DATE($$LOAD_DATE,'YYYY-MM-DD') AND ($$STORE_SCOPE = 'ALL' OR SUBSTR(LOC_CODE,1,2) = $$STORE_SCOPE)")],
          desc="$$STORE_SCOPE is a worklet variable passed in as a session parameter."),
    TRANS("SRT_LOC_SKU", "Sorter", [IN("LOC_CODE", "string", 4), IN("SKU_KEY", "string", 20), IN("ON_HAND_QTY", "number", 12),
                                    IN("DAYS_OF_SUPPLY", "decimal", 12, 2), IN("OOS_STREAK", "number", 5)],
          attrs=[("Sorted Ports", "2")]),
    TRANS("AGG_STORE_KPI", "Aggregator", [IN("LOC_CODE", "string", 4), IN("SKU_KEY", "string", 20), IN("ON_HAND_QTY", "number", 12),
                                          IN("DAYS_OF_SUPPLY", "decimal", 12, 2), IN("OOS_STREAK", "number", 5),
                                          OUT("N_SKUS", "COUNT(SKU_KEY)", "number", 8), OUT("OOS_SKUS", "SUM(IIF(ON_HAND_QTY <= 0, 1, 0))", "number", 8),
                                          OUT("OOS_SKUS_GT2", "COUNT(SKU_KEY, OOS_STREAK > 2)", "number", 8),
                                          OUT("MEDIAN_DOS", "MEDIAN(DAYS_OF_SUPPLY)", "decimal", 12, 9),
                                          OUT("P90_DOS", "PERCENTILE(DAYS_OF_SUPPLY, 90)", "decimal", 12, 9),
                                          OUT("FIRST_SKU", "FIRST(SKU_KEY)", "string", 20), OUT("LAST_SKU", "LAST(SKU_KEY)", "string", 20),
                                          OUT("MAX_OOS_STREAK", "MAX(OOS_STREAK)", "number", 5)],
          attrs=[("Sorted Input", "YES")], desc="Sorted Aggregator: conditional aggregates, MEDIAN, PERCENTILE, FIRST/LAST."),
    TRANS("EXP_KPI_ROUND", "Expression", [IN("LOC_CODE"), IN("N_SKUS", "number", 8), IN("OOS_SKUS", "number", 8), IN("OOS_SKUS_GT2", "number", 8),
                                          IN("MEDIAN_DOS", "decimal", 12, 9), IN("P90_DOS", "decimal", 12, 9), IN("FIRST_SKU"), IN("LAST_SKU"),
                                          IN("MAX_OOS_STREAK", "number", 5),
                                          OUT("O_MEDIAN_DOS", "ROUND(MEDIAN_DOS, 2)", "decimal", 12, 2), OUT("O_P90_DOS", "ROUND(P90_DOS, 2)", "decimal", 12, 2)]),
    TRANS("RNK_TOP_OOS_STREAK", "Rank", [IN("LOC_CODE", "string", 4), IN("SKU_KEY", "string", 20), IN("OOS_STREAK", "number", 5),
                                         IN("DAYS_OF_SUPPLY", "decimal", 12, 2), OUT("RANKINDEX", "", "number", 4)],
          attrs=[("Top/Bottom", "Top"), ("Number of Ranks", "3"), ("Rank Port", "OOS_STREAK"), ("Group By", "LOC_CODE")],
          desc="Rank top 3 by OOS streak per location (ties share a RANKINDEX)."),
    TRANS("RNK_BOTTOM_DOS", "Rank", [IN("LOC_CODE", "string", 4), IN("SKU_KEY", "string", 20), IN("OOS_STREAK", "number", 5),
                                     IN("DAYS_OF_SUPPLY", "decimal", 12, 2), OUT("RANKINDEX", "", "number", 4)],
          attrs=[("Top/Bottom", "Bottom"), ("Number of Ranks", "2"), ("Rank Port", "DAYS_OF_SUPPLY"), ("Group By", "LOC_CODE")],
          desc="Rank bottom 2 by days of supply per location (non-null only, ties)."),
    TRANS("UNN_RANKS", "Union Transformation", [IN("LOC_CODE"), IN("RANK_KIND"), IN("RANK_INDEX"), IN("SKU_KEY"), IN("OOS_STREAK"), IN("DAYS_OF_SUPPLY")],
          attrs=[("Union groups", "2")]),
]
M5_INSTS = [INST("SRC_INV_DOS_OOS", "INV_DOS_OOS", "Source Definition", "SOURCE"), INST("FIL_TODAY_SCOPE", "FIL_TODAY_SCOPE", "Filter"),
            INST("SRT_LOC_SKU", "SRT_LOC_SKU", "Sorter"), INST("AGG_STORE_KPI", "AGG_STORE_KPI", "Aggregator"),
            INST("EXP_KPI_ROUND", "EXP_KPI_ROUND", "Expression"), INST("TGT_STORE_REPLEN_KPI", "STORE_REPLEN_KPI", "Target Definition", "TARGET"),
            INST("RNK_TOP_OOS_STREAK", "RNK_TOP_OOS_STREAK", "Rank"), INST("RNK_BOTTOM_DOS", "RNK_BOTTOM_DOS", "Rank"),
            INST("UNN_RANKS", "UNN_RANKS", "Union Transformation"), INST("TGT_STORE_SKU_RANK", "STORE_SKU_RANK", "Target Definition", "TARGET")]

# ================================================================== mapping M6 m_REORDER_POINT_SP
M6_T = [
    TRANS("LKP_LEAD_TIME", "Lookup Procedure", [IN("IN_SKU_KEY", "string", 20), TF("LEAD_DAYS", "LOOKUP", "number", 3), TF("SAFETY_DAYS", "LOOKUP", "number", 3)],
          attrs=[("Lookup table name", "LEAD_TIME_MASTER"), ("Lookup condition", "SKU_KEY = IN_SKU_KEY"), ("Lookup policy on multiple match", "Use First Value")]),
    TRANS("SP_CALC_REORDER_POINT", "Stored Procedure", [IN("DAILY_DEMAND", "number", 12), IN("LEAD_DAYS", "number", 3), IN("SAFETY_DAYS", "number", 3),
                                                       OUT("REORDER_POINT", "", "number", 12)],
          attrs=[("Stored Procedure Name", "SCM_PKG.SP_CALC_REORDER_POINT"), ("Connection Information", "ORA_SCM_PRD"),
                 ("Call Text", "SCM_PKG.SP_CALC_REORDER_POINT(:daily_demand, :lead_days, :safety_days, :rop)"),
                 ("Stored Procedure Type", "Normal"), ("Execution Order", "1")],
          desc="Connected Stored Procedure transformation: reorder point = CEIL(daily demand * (lead + safety days))."),
    TRANS("EXP_REORDER", "Expression", [IN("SKU_KEY"), IN("LOC_CODE"), IN("SNAPSHOT_DATE", "date", 19), IN("DAILY_DEMAND", "number", 12),
                                        IN("LEAD_DAYS", "number", 3), IN("SAFETY_DAYS", "number", 3), IN("REORDER_POINT", "number", 12),
                                        IN("DAYS_OF_SUPPLY", "decimal", 12, 2),
                                        OUT("O_DOS_1DP", "TRUNC(DAYS_OF_SUPPLY, 1)", "decimal", 12, 1),
                                        OUT("O_MONTH_START", "TRUNC(SNAPSHOT_DATE, 'MM')", "date", 19),
                                        OUT("O_NEXT_REVIEW_DT", "ADD_TO_DATE(SNAPSHOT_DATE, 'MM', 1)", "date", 19)],
          desc="TRUNC on numbers and dates, ADD_TO_DATE 'MM'."),
    TRANS("UPD_REORDER", "Update Strategy", [IN("LEAD_DAYS", "number", 3), OUT("UPDATE_STRATEGY", "IIF(ISNULL(LEAD_DAYS), DD_REJECT, DD_INSERT)", "number", 2)],
          attrs=[("Update Strategy Expression", "IIF(ISNULL(LEAD_DAYS), DD_REJECT, DD_INSERT)"), ("Forward Rejected Rows", "YES")],
          desc="Rows without a lead time are rejected and forwarded to REORDER_POINT_REJECT."),
]
M6_INSTS = [INST("SRC_INV_DOS_OOS", "INV_DOS_OOS", "Source Definition", "SOURCE"), INST("LKP_LEAD_TIME", "LKP_LEAD_TIME", "Lookup Procedure"),
            INST("SRC_LEAD_TIME_MASTER", "LEAD_TIME_MASTER", "Source Definition", "SOURCE"),
            INST("SP_CALC_REORDER_POINT", "SP_CALC_REORDER_POINT", "Stored Procedure"), INST("EXP_REORDER", "EXP_REORDER", "Expression"),
            INST("UPD_REORDER", "UPD_REORDER", "Update Strategy"), INST("TGT_REORDER_POINT", "REORDER_POINT", "Target Definition", "TARGET"),
            INST("TGT_REORDER_POINT_REJECT", "REORDER_POINT_REJECT", "Target Definition", "TARGET")]

MAPPINGS = {
    "m_ASN_XML_LOAD": (M1_T, M1_INSTS, "Supplier ASN XML to STG_ASN_LINE; DD_REJECT rows forwarded to ASN_REJECT."),
    "m_PRODUCT_DYN_CACHE": (M2_T, M2_INSTS, "Product master with a dynamic lookup cache, dedupe of products repeated in one feed."),
    "m_ASN_ENRICH": (M3_T, M3_INSTS, "Enrich staged ASN lines with SCD2 supplier (range lookup) and active location (SQL override)."),
    "m_INV_SNAPSHOT_DELTA_DOS": (M4_T, M4_INSTS, "Today vs yesterday self-join from one source, product master outer join, days of supply and OOS streak via variable ports."),
    "m_STORE_REPLEN_KPI": (M5_T, M5_INSTS, "Store KPI aggregates (conditional, MEDIAN, PERCENTILE, FIRST/LAST) and top/bottom SKU ranks."),
    "m_REORDER_POINT_SP": (M6_T, M6_INSTS, "Reorder point via a stored procedure, TRUNC/ADD_TO_DATE, reject rows without lead time."),
}


def mapping_xml(name, desc, trans, insts, chains):
    conns = []
    for c in chains:
        conns += c
    return (f'<MAPPING DESCRIPTION={Q(desc)} ISVALID="YES" NAME={Q(name)} OBJECTVERSION="1" VERSIONNUMBER="1">\n'
            + "\n".join(insts) + "\n" + "\n".join(conns) + f"\n</MAPPING>")


# chains: ordered transformation instance names, used to write CONNECTOR rows
CHAINS = {
    "m_ASN_XML_LOAD": [["SRC_ASN_XML_RAW", "XML_PARSER_ASN", "EXP_ASN_HEADER", "EXP_ASN_LINE_CHECK", "UPD_ASN_LINE", "TGT_STG_ASN_LINE"],
                       ["UPD_ASN_LINE", "TGT_ASN_REJECT"]],
    "m_PRODUCT_DYN_CACHE": [["SRC_PRODUCT_FEED", "EXP_NORMALIZE", "FIL_VALID_PRODUCT", "LKP_DIM_PRODUCT", "RTR_PRODUCT_CHANGES", "UPD_PRODUCT", "TGT_DIM_PRODUCT"],
                            ["FIL_VALID_PRODUCT", "TGT_DIM_PRODUCT_REJECT"]],
    "m_ASN_ENRICH": [["SRC_STG_ASN_LINE", "EXP_ENRICH", "LKP_SUPPLIER_SCD", "LKP_LOCATION", "TGT_ASN_LINE_ENRICHED"]],
    "m_INV_SNAPSHOT_DELTA_DOS": [["SRC_INV_SNAPSHOT_STAGE", "SRT_DISTINCT_SNAPSHOT", "FIL_YESTERDAY", "SRT_YESTERDAY", "JNR_TODAY_VS_YESTERDAY", "JNR_PRODUCT_MASTER_OUTER", "EXP_DELTA", "TGT_INV_DELTA_DAILY"],
                                 ["SRT_DISTINCT_SNAPSHOT", "FIL_TODAY", "SRT_TODAY", "JNR_TODAY_VS_YESTERDAY"],
                                 ["SRC_DIM_PRODUCT", "JNR_PRODUCT_MASTER_OUTER"],
                                 ["SRT_DISTINCT_SNAPSHOT", "SRT_HISTORY", "EXP_DOS_VARIABLES", "TGT_INV_DOS_OOS"]],
    "m_STORE_REPLEN_KPI": [["SRC_INV_DOS_OOS", "FIL_TODAY_SCOPE", "SRT_LOC_SKU", "AGG_STORE_KPI", "EXP_KPI_ROUND", "TGT_STORE_REPLEN_KPI"],
                           ["SRT_LOC_SKU", "RNK_TOP_OOS_STREAK", "UNN_RANKS", "TGT_STORE_SKU_RANK"],
                           ["SRT_LOC_SKU", "RNK_BOTTOM_DOS", "UNN_RANKS"]],
    "m_REORDER_POINT_SP": [["SRC_INV_DOS_OOS", "LKP_LEAD_TIME", "SP_CALC_REORDER_POINT", "EXP_REORDER", "UPD_REORDER", "TGT_REORDER_POINT"],
                           ["UPD_REORDER", "TGT_REORDER_POINT_REJECT"]],
}


# ================================================================== sessions (reusable: s_m_REORDER_POINT_SP)
def SESSION(name, mapping, attrs=(), reusable="NO", desc=""):
    at = "".join(f'<ATTRIBUTE NAME={Q(k)} VALUE={Q(v)}/>' for k, v in attrs)
    return (f'<SESSION DESCRIPTION={Q(desc)} MAPPINGNAME={Q(mapping)} NAME={Q(name)} REUSABLE={Q(reusable)} '
            f'VERSIONNUMBER="1" ISVALID="YES">{at}</SESSION>')


SESSIONS = [
    SESSION("s_m_ASN_XML_LOAD", "m_ASN_XML_LOAD", [("Treat source rows as", "Insert"), ("Stop on errors", "0"),
                                                  ("Source file directory", "/data/scm/inbound/asn/"), ("Source filetype", "Direct"),
                                                  ("Target load type", "Normal"), ("Truncate target table option", "YES"),
                                                  ("Commit Type", "Target"), ("Commit Interval", "10000")],
            desc="Load and parse supplier ASN XML (lines and rejects)."),
    SESSION("s_m_PRODUCT_DYN_CACHE", "m_PRODUCT_DYN_CACHE", [("Treat source rows as", "Data driven"), ("Stop on errors", "0"),
                                                            ("Target load type", "Normal"), ("Lookup cache directory", "$PMCacheDir/")],
            desc="Product feed with dynamic cache."),
    SESSION("s_m_ASN_ENRICH", "m_ASN_ENRICH", [("Treat source rows as", "Insert"), ("Truncate target table option", "YES"),
                                              ("Stop on errors", "0"), ("Lookup cache sharing", "Shared")]),
    SESSION("s_m_INV_SNAPSHOT_DELTA_DOS", "m_INV_SNAPSHOT_DELTA_DOS",
            [("Treat source rows as", "Insert"), ("Truncate target table option", "YES"), ("Stop on errors", "1"),
             ("Fail parent if this task fails", "YES"), ("Pre SQL", ""),
             ("Sql Query", "SELECT INV_SNAPSHOT_STAGE.SNAPSHOT_DATE, INV_SNAPSHOT_STAGE.SKU_KEY, INV_SNAPSHOT_STAGE.LOC_CODE, "
                           "INV_SNAPSHOT_STAGE.ON_HAND_QTY, INV_SNAPSHOT_STAGE.ON_ORDER_QTY, INV_SNAPSHOT_STAGE.BATCH_ID "
                           "FROM INV_SNAPSHOT_STAGE WHERE INV_SNAPSHOT_STAGE.SNAPSHOT_DATE BETWEEN TO_DATE($$LOAD_DATE,'YYYY-MM-DD') - 13 "
                           "AND TO_DATE($$LOAD_DATE,'YYYY-MM-DD')")],
            desc="Session SQL override on the source (beats the mapping SQ) limits the window to 14 days. Fail parent if this task fails."),
    SESSION("s_m_STORE_REPLEN_KPI", "m_STORE_REPLEN_KPI", [("Treat source rows as", "Insert"), ("Truncate target table option", "YES"),
                                                          ("$$STORE_SCOPE", "$$WKLT_STORE_SCOPE")],
            desc="Store KPI and ranks. $$STORE_SCOPE passed from the worklet variable."),
    SESSION("s_m_REORDER_POINT_SP", "m_REORDER_POINT_SP", [("Treat source rows as", "Data driven"), ("Stop on errors", "0"),
                                                         ("Connection ORA_SCM_PRD", "ORA_SCM_PRD")], reusable="YES",
            desc="REUSABLE session: reorder point via stored procedure. Used by the replenishment worklet."),
]


# ================================================================== worklets and workflow tasks
def TI(name, ttype, extra=(), taskname=None, reusable="NO", fail_parent=False):
    at = "".join(f'<ATTRIBUTE NAME={Q(k)} VALUE={Q(v)}/>' for k, v in extra)
    fp = ' FAILPARENTIFTHISTASKFAILS="YES"' if fail_parent else ""
    return (f'<TASKINSTANCE NAME={Q(name)} TASKNAME={Q(taskname or name)} TASKTYPE={Q(ttype)} REUSABLE={Q(reusable)}{fp}>'
            f'{at}</TASKINSTANCE>')


def LINK(frm, to, cond=""):
    return f'<WORKFLOWLINK FROMTASK={Q(frm)} TOTASK={Q(to)} CONDITION={Q(cond)}/>'


TIMER = TI("tmr_SETTLE_WAIT", "Timer", [("Timer Type", "Relative time"), ("Relative time", "00:30:00"),
                                        ("Description", "Let the supplier ASN drop settle before the load")])
CMD_LANDING = TI("cmd_LANDING_CHECK", "Command", [("Command Task Type", "Command"),
                                                 ("Command", "/opt/scm/bin/landing_check.sh $$LOAD_DATE"), ("Fail task on error", "YES")])
EVT_RAISE = TI("evt_RAISE_ASN_READY", "Event Raise", [("User Defined Event", "ASN_READY")])
EVT_WAIT = TI("evt_WAIT_ASN_READY", "Event Wait", [("User Defined Event", "ASN_READY"), ("Wait mode", "Wait for the event in this workflow")])
DEC_VOL = TI("dec_ASN_VOLUME", "Decision", [("Decision Condition", "$s_m_ASN_XML_LOAD.Status = SUCCEEDED AND $s_m_ASN_XML_LOAD.TgtSuccessRows >= $$WF_MIN_ASN_ROWS")])
EML_LOW = TI("eml_LOW_ASN_VOLUME", "Email", [("Email User Name", "scm-ops@example.com"),
                                            ("Email Subject", "ASN volume below threshold"),
                                            ("Email Text", "Supplier ASN lines below $$WF_MIN_ASN_ROWS for $$LOAD_DATE")])
EML_ALERT = TI("eml_ALERT_INV_FAILED", "Email", [("Email User Name", "scm-ops@example.com"), ("Email Subject", "Inventory replenishment failed")])
CMD_GUARD = TI("cmd_INV_SNAPSHOT_GUARD", "Command", [("Command", "/opt/scm/bin/check_inv_snapshot.sh $$LOAD_DATE 14"), ("Fail task on error", "YES")])
CMD_DONE = TI("cmd_WRITE_DONE", "Command", [("Command", "touch /data/scm/done/$$LOAD_DATE.done")])

WKLT_KPI_RANK = (f'<WORKLET NAME="wklt_KPI_RANK" DESCRIPTION="Level 3: KPI and ranks for one scope" REUSABLE="NO">'
                 + TI("Start", "Start") + TI("s_m_STORE_REPLEN_KPI", "Session")
                 + '<WORKLETVARIABLE NAME="$$WKLT_STORE_SCOPE" DATATYPE="string" DEFAULTVALUE="ALL"/>'
                 + LINK("Start", "s_m_STORE_REPLEN_KPI") + "</WORKLET>")
WKLT_REPLEN_CALC = (f'<WORKLET NAME="wklt_REPLEN_CALC" DESCRIPTION="Level 2: KPI, then reorder point" REUSABLE="NO">'
                    + TI("Start", "Start") + TI("wklt_KPI_RANK", "Worklet", [("Worklet variable $$WKLT_STORE_SCOPE", "ALL")])
                    + TI("s_m_REORDER_POINT_SP", "Session", reusable="YES")
                    + LINK("Start", "wklt_KPI_RANK") + LINK("wklt_KPI_RANK", "s_m_REORDER_POINT_SP", "$wklt_KPI_RANK.Status = SUCCEEDED") + "</WORKLET>")
WKLT_INV_REPLEN = (f'<WORKLET NAME="wklt_INV_REPLEN" DESCRIPTION="Level 1: snapshot guard, delta/DOS, replenishment calc" REUSABLE="NO">'
                   + TI("Start", "Start") + CMD_GUARD + TI("s_m_INV_SNAPSHOT_DELTA_DOS", "Session", fail_parent=True)
                   + TI("wklt_REPLEN_CALC", "Worklet") + EML_ALERT
                   + LINK("Start", "cmd_INV_SNAPSHOT_GUARD") + LINK("cmd_INV_SNAPSHOT_GUARD", "s_m_INV_SNAPSHOT_DELTA_DOS", "$cmd_INV_SNAPSHOT_GUARD.Status = SUCCEEDED")
                   + LINK("s_m_INV_SNAPSHOT_DELTA_DOS", "wklt_REPLEN_CALC", "$s_m_INV_SNAPSHOT_DELTA_DOS.Status = SUCCEEDED")
                   + LINK("cmd_INV_SNAPSHOT_GUARD", "eml_ALERT_INV_FAILED", "$cmd_INV_SNAPSHOT_GUARD.PrevTaskStatus = FAILED")
                   + LINK("s_m_INV_SNAPSHOT_DELTA_DOS", "eml_ALERT_INV_FAILED", "$s_m_INV_SNAPSHOT_DELTA_DOS.PrevTaskStatus = FAILED")
                   + "</WORKLET>")
WKLT_SUPPLIER = (f'<WORKLET NAME="wklt_SUPPLIER_LOOKUP" DESCRIPTION="Level 2: supplier and location lookups" REUSABLE="NO">'
                 + TI("Start", "Start") + TI("s_m_ASN_ENRICH", "Session") + LINK("Start", "s_m_ASN_ENRICH") + "</WORKLET>")
WKLT_ASN_ENRICH = (f'<WORKLET NAME="wklt_ASN_ENRICH" DESCRIPTION="Level 1: enrich staged ASN lines" REUSABLE="NO">'
                   + TI("Start", "Start") + TI("wklt_SUPPLIER_LOOKUP", "Worklet") + LINK("Start", "wklt_SUPPLIER_LOOKUP") + "</WORKLET>")
WKLT_ASN_INGEST = (f'<WORKLET NAME="wklt_ASN_INGEST" DESCRIPTION="Level 1: parse ASN XML, raise ASN_READY" REUSABLE="NO">'
                   + TI("Start", "Start") + TI("s_m_ASN_XML_LOAD", "Session") + EVT_RAISE
                   + LINK("Start", "s_m_ASN_XML_LOAD") + LINK("s_m_ASN_XML_LOAD", "evt_RAISE_ASN_READY", "$s_m_ASN_XML_LOAD.Status = SUCCEEDED") + "</WORKLET>")

WORKFLOW = (
    '<WORKFLOW DESCRIPTION="Nightly supplier ASN load, product master, inventory delta, days of supply and reorder point" '
    'ISVALID="YES" NAME="wf_SCM_INVENTORY_REPLENISHMENT" REUSABLE="NO" SERVERNAME="INFA_PRD_01" SERVERDOMAINNAME="DOM_PRD">'
    '<SCHEDULER DESCRIPTION="Nightly 04:30 Central" NAME="SCHED_NIGHTLY_0430" REUSABLE="NO">'
    '<SCHEDULEINFO ENDTIME="" FREQUENCY="Run on Demand/Scheduled"/></SCHEDULER>'
    '<ATTRIBUTE NAME="Allow concurrent run" VALUE="NO"/><ATTRIBUTE NAME="Maximum concurrent runs" VALUE="1"/>'
    '<ATTRIBUTE NAME="Quartz cron expression" VALUE="0 30 4 * * ?"/><ATTRIBUTE NAME="Timezone" VALUE="America/Chicago"/>'
    '<WORKFLOWVARIABLE NAME="$$WF_MIN_ASN_ROWS" DATATYPE="integer" DEFAULTVALUE="100"/>'
    + TI("Start", "Start") + TIMER + CMD_LANDING
    + TI("s_m_PRODUCT_DYN_CACHE", "Session")
    + TI("wklt_ASN_INGEST", "Worklet") + DEC_VOL + EML_LOW + EVT_WAIT
    + TI("wklt_ASN_ENRICH", "Worklet") + TI("wklt_INV_REPLEN", "Worklet") + CMD_DONE
    + LINK("Start", "tmr_SETTLE_WAIT") + LINK("tmr_SETTLE_WAIT", "cmd_LANDING_CHECK")
    + LINK("cmd_LANDING_CHECK", "wklt_ASN_INGEST", "$cmd_LANDING_CHECK.Status = SUCCEEDED")
    + LINK("cmd_LANDING_CHECK", "s_m_PRODUCT_DYN_CACHE", "$cmd_LANDING_CHECK.Status = SUCCEEDED")
    + LINK("wklt_ASN_INGEST", "dec_ASN_VOLUME") + LINK("dec_ASN_VOLUME", "evt_WAIT_ASN_READY", "$dec_ASN_VOLUME.Condition = TRUE")
    + LINK("dec_ASN_VOLUME", "eml_LOW_ASN_VOLUME", "$dec_ASN_VOLUME.Condition = FALSE")
    + LINK("evt_WAIT_ASN_READY", "wklt_ASN_ENRICH")
    + LINK("s_m_PRODUCT_DYN_CACHE", "wklt_INV_REPLEN", "$s_m_PRODUCT_DYN_CACHE.Status = SUCCEEDED")
    + LINK("wklt_INV_REPLEN", "cmd_WRITE_DONE", "$wklt_INV_REPLEN.Status = SUCCEEDED")
    + LINK("wklt_ASN_ENRICH", "cmd_WRITE_DONE", "$wklt_ASN_ENRICH.Status = SUCCEEDED")
    + "</WORKFLOW>")
WORKFLOW = WORKFLOW.replace('<TASKINSTANCE NAME="wklt_ASN_INGEST" TASKNAME="wklt_ASN_INGEST" TASKTYPE="Worklet" REUSABLE="NO">',
                            '<TASKINSTANCE NAME="wklt_ASN_INGEST" TASKNAME="wklt_ASN_INGEST" TASKTYPE="Worklet" REUSABLE="NO">')

# ================================================================== assemble the export
MAP_XML = []
for name, (trans, insts, desc) in MAPPINGS.items():
    MAP_XML.append(mapping_xml(name, desc, trans, insts, CHAINS[name]))
    # transformation definitions (one per transformation) are listed in the mapping's folder
MAP_XML_STR = "\n".join(MAP_XML)
TRANS_DEFS = "\n".join(t for trans, _, _ in MAPPINGS.values() for t in trans)

SRC_TGT = "\n".join([SRC_PRODUCT_FEED, SRC_ASN_RAW, SRC_INV, SRC_LOC, SRC_LEAD, SRC_DIM_PRODUCT, SRC_STG_ASN, SRC_INV_DOS,
                     TGT_PRODUCT, TGT_PRODUCT_REJ, TGT_STG_ASN, TGT_ASN_REJ, TGT_ASN_ENRICH, TGT_DELTA, TGT_DOS, TGT_KPI, TGT_RANK,
                     TGT_ROP, TGT_ROP_REJ])
SHORTCUTS = ('<SHORTCUT NAME="DIM_SUPPLIER" FOLDERNAME="SCM_SHARED" OBJECTSUBTYPE="Oracle" REFOBJECTNAME="DIM_SUPPLIER" TYPE="SOURCE"/>\n'
             '<SHORTCUT NAME="EXP_R_TRIM_UPPER" FOLDERNAME="SCM_SHARED" OBJECTSUBTYPE="Expression" REFOBJECTNAME="EXP_R_TRIM_UPPER" TYPE="TRANSFORMATION"/>')
MAIN_FOLDER = (f'<FOLDER NAME="SCM_REPLEN" GROUP="" OWNER="scm_dev" SHARED="NOTSHARED" DESCRIPTION="Supply chain inventory and replenishment" '
               f'PERMISSIONS="rwx---r--" UUID="a3f09e11-5c2d-4b7e-8f10-6d9c2e1b7a44">\n{SHORTCUTS}\n{SRC_TGT}\n'
               f'{TRANS_DEFS}\n{MAP_XML_STR}\n{chr(10).join(SESSIONS)}\n{WKLT_KPI_RANK}\n{WKLT_REPLEN_CALC}\n{WKLT_INV_REPLEN}\n'
               f'{WKLT_SUPPLIER}\n{WKLT_ASN_ENRICH}\n{WKLT_ASN_INGEST}\n{WORKFLOW}\n</FOLDER>')
XML = ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE POWERMART SYSTEM "powrmart.dtd">\n'
       '<POWERMART CREATION_DATE="12/07/2026 09:14:55" REPOSITORY_VERSION="187.96">\n'
       '<REPOSITORY NAME="REP_SCM_PRD" VERSION="187" CODEPAGE="UTF-8" DATABASETYPE="Oracle">\n'
       f'{SHARED_FOLDER}\n{MAIN_FOLDER}\n</REPOSITORY>\n</POWERMART>\n')
with open(os.path.join(SRC_DIR, "wf_SCM_INVENTORY_REPLENISHMENT.xml"), "w") as fh:
    fh.write(XML)
PAR = """[SCM_REPLEN.WF:wf_SCM_INVENTORY_REPLENISHMENT]
$$LOAD_DATE=2026-12-07
$$WF_MIN_ASN_ROWS=100
$DBConnection_SRC=ORA_SCM_PRD
$DBConnection_TGT=ORA_SCM_PRD
[SCM_REPLEN.WF:wf_SCM_INVENTORY_REPLENISHMENT.WT:wklt_INV_REPLEN.ST:s_m_STORE_REPLEN_KPI]
$$STORE_SCOPE=ALL
"""
with open(os.path.join(SRC_DIR, "wf_SCM_INVENTORY_REPLENISHMENT.par"), "w") as fh:
    fh.write(PAR)
print("wrote source/wf_SCM_INVENTORY_REPLENISHMENT.xml", len(XML), "bytes")
