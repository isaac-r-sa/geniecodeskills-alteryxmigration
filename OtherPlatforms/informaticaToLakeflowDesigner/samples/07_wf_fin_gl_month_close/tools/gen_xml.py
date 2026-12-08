#!/usr/bin/env python3
"""Writes ../source/wf_FIN_GL_MONTH_CLOSE.XML (POWERMART export, 2 folders) and ../source/wf_FIN_GL_MONTH_CLOSE.par.

Structure (synthetic retail company):
  FIN_SHARED (SHARED): sources SRC_COA_SNAPSHOT, SRC_FX_RATES, DIM_COMPANY, reusable Expression EXP_ACCT_KEY,
     mapplet MPLT_FX_TO_EUR (rate to EUR, unconnected-style fallback), mapplet MPLT_FX_TRIANGULATE which NESTS
     MPLT_FX_TO_EUR (EUR -> group currency via EUR).
  FIN_GL: shortcuts into FIN_SHARED, journal flat-file source (fixed width, indirect file list), budget source,
     5 mappings, 5 sessions (s_m_FIN_FACT_GL_BALANCE is reusable and used by 2 workflows), 2 workflows,
     worklets wklt_STAGE, wklt_DIMS (with nested worklet wklt_COA), wklt_FACTS, and the reopen workflow.
"""
import os
from xml.sax.saxutils import quoteattr

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "source")
os.makedirs(OUT, exist_ok=True)
A = quoteattr


def tf(name, ptype, dtype, prec=0, scale=0, expr="", grp=""):
    e = f' EXPRESSION={A(expr)} EXPRESSIONTYPE="GENERAL"' if expr else ' EXPRESSIONTYPE="GENERAL"'
    return (f'<TRANSFORMFIELD NAME="{name}" DATATYPE="{dtype}" PRECISION="{prec}" SCALE="{scale}" PORTTYPE="{ptype}"'
            f'{e} DEFAULTVALUE="" GROUP="{grp}"/>')


def ta(name, val):
    return f'<TABLEATTRIBUTE NAME={A(name)} VALUE={A(val)}/>'


def trn(name, ttype, fields, attrs=(), reusable=False, instance_of=None):
    r = ' REUSABLE="YES"' if reusable else ' REUSABLE="NO"'
    body = "\n      ".join(fields) + "\n      " + "\n      ".join(attrs)
    return f'    <TRANSFORMATION NAME={A(name)} TYPE={A(ttype)}{r} VERSION="1">\n      {body}\n    </TRANSFORMATION>'


def inst(name, tname, ttype, mapplet=False):
    return f'    <INSTANCE NAME={A(name)} TRANSFORMATION_NAME={A(tname)} TRANSFORMATION_TYPE={A(ttype)} TYPE="TRANSFORMATION"/>'


def conn(fi, ff, ti, tf_):
    return f'    <CONNECTOR FROMINSTANCE={A(fi)} FROMFIELD={A(ff)} FROMINSTANCETYPE="Transformation" TOINSTANCE={A(ti)} TOFIELD={A(tf_)} TOINSTANCETYPE="Transformation"/>'


def chain(pairs):
    return [conn(a, "data", b, "data") for a, b in zip(pairs, pairs[1:])]


def src_def(name, cols, db="Flat File", owner="", fixed=False):
    fields = "\n    ".join(f'<SOURCEFIELD NAME={A(c)} DATATYPE={A(t)} PRECISION="{p}" SCALE="{s}" KEYTYPE="NOT A KEY" NULLABLE="NULL" FIELDNUMBER="{i}"/>'
                           for i, (c, t, p, s) in enumerate(cols, 1))
    return (f'  <SOURCE NAME={A(name)} DATABASETYPE={A(db)} OWNERNAME={A(owner)} DBDNAME="" DESCRIPTION="" '
            f'FILEORGANIZATION="{"Fixed width" if fixed else "Delimited"}">\n    {fields}\n  </SOURCE>')


def tgt_def(name, cols, db="Oracle"):
    fields = "\n    ".join(f'<TARGETFIELD NAME={A(c)} DATATYPE={A(t)} PRECISION="{p}" SCALE="{s}" KEYTYPE="NOT A KEY" NULLABLE="NULL"/>'
                           for c, t, p, s in cols)
    return f'  <TARGET NAME={A(name)} DATABASETYPE={A(db)} DESCRIPTION="">\n    {fields}\n  </TARGET>'


def mapping(name, transforms, instances, connectors, variables=()):
    v = "\n    ".join(f'<MAPPINGVARIABLE NAME={A(n)} DATATYPE={A(t)} DEFAULTVALUE={A(d)} ISEXPRESSIONVARIABLE="NO" AGGREGATION="{a}"/>'
                      for n, t, d, a in variables)
    return (f'  <MAPPING NAME={A(name)} ISVALID="YES" DESCRIPTION="">\n    {v}\n'
            + "\n".join(transforms) + "\n" + "\n".join(instances) + "\n" + "\n".join(connectors) + "\n  </MAPPING>")


def session(name, mapping_name, reusable, overrides=()):
    r = "YES" if reusable else "NO"
    ov = "\n      ".join(overrides)
    return (f'  <SESSION NAME={A(name)} MAPPINGNAME={A(mapping_name)} REUSABLE="{r}" ISVALID="YES" DESCRIPTION="">\n'
            f'    <SESSIONEXTENSION TYPE="Source" NAME="SQ">\n      {ov}\n    </SESSIONEXTENSION>\n'
            f'    <ATTRIBUTE NAME="Pre SQL" VALUE={A("DELETE FROM dim_company_stage WHERE 1=0")}/>\n'
            f'    <ATTRIBUTE NAME="Post SQL" VALUE={A("ANALYZE TABLE fact_gl_balance COMPUTE STATISTICS")}/>\n'
            f'    <ATTRIBUTE NAME="Treat source rows as" VALUE="Data driven"/>\n'
            f'    <ATTRIBUTE NAME="Commit Type" VALUE="Target"/>\n'
            f'    <ATTRIBUTE NAME="Commit Interval" VALUE="10000"/>\n'
            f'    <ATTRIBUTE NAME="Stop on errors" VALUE="1"/>\n'
            f'    <ATTRIBUTE NAME="Parameter Filename" VALUE="$PMSourceFileDir/wf_FIN_GL_MONTH_CLOSE.par"/>\n'
            f'  </SESSION>')


# =========================================================================== FIN_SHARED
shared = []
shared.append(src_def("SRC_COA_SNAPSHOT", [("ACCT_CODE", "string", 10, 0), ("ACCT_NAME", "string", 60, 0),
                                           ("PARENT_ACCT_CODE", "string", 10, 0), ("ACCT_TYPE", "string", 12, 0),
                                           ("STATUS", "string", 10, 0)], db="Oracle", owner="ERP_STG"))
shared.append(src_def("SRC_FX_RATES", [("RATE_DATE", "date/time", 19, 0), ("CURRENCY", "string", 3, 0),
                                       ("RATE_TO_EUR", "decimal", 12, 4)], db="Flat File"))
shared.append(src_def("DIM_COMPANY_SRC", [("COMPANY_CODE", "string", 4, 0), ("COMPANY_NAME", "string", 60, 0),
                                          ("LOCAL_CCY", "string", 3, 0), ("BANK_IBAN", "string", 34, 0)], db="Oracle", owner="ERP_STG"))
shared.append(trn("EXP_ACCT_KEY", "Expression", [
    tf("ACCT_IN", "INPUT", "string", 10), tf("ACCT_KEY", "OUTPUT", "string", 8, 0, "LPAD(LTRIM(RTRIM(ACCT_IN)), 8, '0')")],
    reusable=True))
shared.append(trn("MPLT_FX_TO_EUR_IN", "Input Transformation", [tf("RATE_DATE", "OUTPUT", "date/time"), tf("CURRENCY", "OUTPUT", "string", 3),
                                                              tf("AMOUNT_TXN", "OUTPUT", "decimal", 15, 2)]))
shared.append(trn("MPLT_FX_TO_EUR_LKP", "Lookup Procedure", [tf("RATE_DATE", "INPUT", "date/time"), tf("CURRENCY", "INPUT", "string", 3),
                                                            tf("RATE_TO_EUR", "LOOKUP", "decimal", 12, 4)],
                  [ta("Lookup condition", "RATE_DATE = RATE_DATE1 AND CURRENCY = CURRENCY1"), ta("Lookup Policy on Multiple Match", "Use First Value"),
                   ta("Lookup table name", "SRC_FX_RATES")]))
shared.append(trn("MPLT_FX_TO_EUR_OUT", "Output Transformation", [tf("AMOUNT_EUR", "INPUT", "decimal", 15, 2),
                                                               tf("RATE_TO_EUR", "INPUT", "decimal", 12, 4)]))
shared.append(trn("MPLT_FX_TRIANGULATE_EXP", "Expression", [
    tf("AMOUNT_EUR", "INPUT", "decimal", 15, 2), tf("RATE_USD_EUR", "INPUT", "decimal", 12, 4),
    tf("AMOUNT_GRP", "OUTPUT", "decimal", 15, 2, "ROUND(AMOUNT_EUR / RATE_USD_EUR, 2)")]))
# nested mapplets: MPLT_FX_TO_EUR contains the lookup; MPLT_FX_TRIANGULATE nests MPLT_FX_TO_EUR and divides by the group-ccy rate
mplt_fx = ('  <MAPPLET NAME="MPLT_FX_TO_EUR" DESCRIPTION="Rate to EUR for a transaction currency and date. Fallback to prior month end is done by the caller.">\n'
           '    <INSTANCE NAME="MPLT_FX_TO_EUR_IN" TRANSFORMATION_NAME="MPLT_FX_TO_EUR_IN" TRANSFORMATION_TYPE="Input Transformation" TYPE="TRANSFORMATION"/>\n'
           '    <INSTANCE NAME="LKP_FX_RATE" TRANSFORMATION_NAME="MPLT_FX_TO_EUR_LKP" TRANSFORMATION_TYPE="Lookup Procedure" TYPE="TRANSFORMATION"/>\n'
           '    <INSTANCE NAME="MPLT_FX_TO_EUR_OUT" TRANSFORMATION_NAME="MPLT_FX_TO_EUR_OUT" TRANSFORMATION_TYPE="Output Transformation" TYPE="TRANSFORMATION"/>\n'
           + conn("MPLT_FX_TO_EUR_IN", "RATE_DATE", "LKP_FX_RATE", "RATE_DATE") + "\n"
           + conn("LKP_FX_RATE", "RATE_TO_EUR", "MPLT_FX_TO_EUR_OUT", "RATE_TO_EUR") + "\n  </MAPPLET>")
mplt_tri = ('  <MAPPLET NAME="MPLT_FX_TRIANGULATE" DESCRIPTION="EUR-based triangulation to the group currency: amount_grp = amount_eur / rate(group ccy -> EUR). Nests MPLT_FX_TO_EUR.">\n'
            '    <INSTANCE NAME="MPLT_FX_TO_EUR" TRANSFORMATION_NAME="MPLT_FX_TO_EUR" TRANSFORMATION_TYPE="Mapplet" TYPE="MAPPLET"/>\n'
            '    <INSTANCE NAME="EXP_TRIANGULATE" TRANSFORMATION_NAME="MPLT_FX_TRIANGULATE_EXP" TRANSFORMATION_TYPE="Expression" TYPE="TRANSFORMATION"/>\n'
            + conn("MPLT_FX_TO_EUR", "RATE_TO_EUR", "EXP_TRIANGULATE", "RATE_USD_EUR") + "\n  </MAPPLET>")

shared_folder = ('<FOLDER NAME="FIN_SHARED" GROUP="" DESCRIPTION="Shared reusable objects: COA, FX, company master, account key, FX mapplets" SHARED="SHARED" OWNER="fin_etl_admin">\n'
                 + "\n".join(shared[:3]) + "\n" + "\n".join(shared[3:]) + "\n" + mplt_fx + "\n" + mplt_tri + "\n</FOLDER>")

# =========================================================================== FIN_GL
g = []
g.append('  <SHORTCUT NAME="SC_SRC_COA_SNAPSHOT" REFOBJECTNAME="SRC_COA_SNAPSHOT" FOLDERNAME="FIN_SHARED" SHORTCUT_TYPE="SOURCE"/>')
g.append('  <SHORTCUT NAME="SC_SRC_FX_RATES" REFOBJECTNAME="SRC_FX_RATES" FOLDERNAME="FIN_SHARED" SHORTCUT_TYPE="SOURCE"/>')
g.append('  <SHORTCUT NAME="SC_DIM_COMPANY_SRC" REFOBJECTNAME="DIM_COMPANY_SRC" FOLDERNAME="FIN_SHARED" SHORTCUT_TYPE="SOURCE"/>')
g.append('  <SHORTCUT NAME="SC_EXP_ACCT_KEY" REFOBJECTNAME="EXP_ACCT_KEY" FOLDERNAME="FIN_SHARED" SHORTCUT_TYPE="TRANSFORMATION"/>')
g.append('  <SHORTCUT NAME="SC_MPLT_FX_TRIANGULATE" REFOBJECTNAME="MPLT_FX_TRIANGULATE" FOLDERNAME="FIN_SHARED" SHORTCUT_TYPE="MAPPLET"/>')

# journal: fixed-width, record = 98 bytes, read through an indirect file list (filelist)
g.append(src_def("SRC_GL_JOURNAL_FIXED", [("JOURNAL_LINE", "string", 98, 0)], db="Flat File", fixed=True))
g.append(src_def("SRC_BUDGET_WIDE", [("BUDGET_VERSION", "string", 20, 0), ("FISCAL_YEAR", "number", 4, 0), ("COMPANY_CODE", "string", 4, 0),
                                     ("ACCOUNT_CODE", "string", 10, 0), ("COST_CENTER", "string", 6, 0)] +
                                    [(f"AMT_P{p:02d}", "decimal", 15, 2) for p in range(1, 13)], db="Oracle", owner="FPA_STG"))
g.append(src_def("SRC_INTERCO_MANUAL", [("ADJ_DOC_NO", "string", 10, 0), ("COMPANY_CODE", "string", 4, 0), ("COUNTERPARTY_CODE", "string", 4, 0),
                                        ("ADJ_DATE", "date/time", 19, 0), ("AMOUNT_EUR", "decimal", 15, 2), ("ADJ_TEXT", "string", 60, 0)], db="Oracle", owner="FPA_STG"))
g.append(tgt_def("STG_GL_JOURNAL_LINE", [("COMPANY_CODE", "string", 4, 0), ("ACCOUNT_CODE", "string", 8, 0), ("COST_CENTER", "string", 6, 0),
                                         ("POST_DATE", "date/time", 19, 0), ("CURRENCY_CODE", "string", 3, 0), ("AMOUNT_TXN", "decimal", 15, 2),
                                         ("FX_RATE_EUR", "decimal", 12, 4), ("AMOUNT_EUR", "decimal", 15, 2), ("DOC_NO", "string", 10, 0),
                                         ("DESCRIPTION_TXT", "string", 38, 0), ("LEDGER_CODE", "string", 2, 0), ("COUNTERPARTY_CODE", "string", 4, 0),
                                         ("FISCAL_PERIOD", "string", 6, 0)]))
g.append(tgt_def("ERR_GL_JOURNAL_LINE", [("COMPANY_CODE", "string", 4, 0), ("ACCOUNT_CODE", "string", 8, 0), ("COST_CENTER", "string", 6, 0),
                                         ("POST_DATE", "date/time", 19, 0), ("CURRENCY_CODE", "string", 3, 0), ("AMOUNT_TXN", "decimal", 15, 2),
                                         ("FX_RATE_EUR", "decimal", 12, 4), ("AMOUNT_EUR", "decimal", 15, 2), ("DOC_NO", "string", 10, 0),
                                         ("DESCRIPTION_TXT", "string", 38, 0), ("LEDGER_CODE", "string", 2, 0), ("COUNTERPARTY_CODE", "string", 4, 0),
                                         ("FISCAL_PERIOD", "string", 6, 0), ("REJECT_REASON", "string", 30, 0)]))
g.append(tgt_def("GL_JOURNAL_REVIEW", [("COMPANY_CODE", "string", 4, 0), ("ACCOUNT_CODE", "string", 8, 0), ("POST_DATE", "date/time", 19, 0),
                                       ("DOC_NO", "string", 10, 0), ("CURRENCY_CODE", "string", 3, 0), ("AMOUNT_TXN", "decimal", 15, 2)]))
g.append(tgt_def("STG_BUDGET_LINE", [("BUDGET_VERSION", "string", 20, 0), ("FISCAL_YEAR", "number", 4, 0), ("COMPANY_CODE", "string", 4, 0),
                                     ("ACCOUNT_CODE", "string", 8, 0), ("COST_CENTER", "string", 6, 0), ("PERIOD_NO", "number", 2, 0),
                                     ("FISCAL_PERIOD", "string", 6, 0), ("BUDGET_AMOUNT", "decimal", 15, 2)]))
g.append(tgt_def("DIM_ACCOUNT", [("ACCOUNT_SK", "number", 10, 0), ("ACCOUNT_CODE", "string", 8, 0), ("ACCOUNT_NAME", "string", 60, 0),
                                 ("PARENT_ACCOUNT_CODE", "string", 8, 0), ("PARENT_ACCOUNT_NAME", "string", 60, 0), ("ACCOUNT_TYPE", "string", 12, 0),
                                 ("VALID_FROM", "date/time", 19, 0), ("VALID_TO", "date/time", 19, 0), ("CURRENT_FLAG", "string", 1, 0), ("ROW_HASH", "string", 32, 0)]))
g.append(tgt_def("FACT_GL_BALANCE", [("COMPANY_CODE", "string", 4, 0), ("COMPANY_NAME", "string", 60, 0), ("ACCOUNT_CODE", "string", 8, 0),
                                     ("ACCOUNT_TYPE", "string", 12, 0), ("FISCAL_PERIOD", "string", 6, 0), ("COST_CENTER_LAST", "string", 6, 0),
                                     ("DOC_COUNT", "number", 10, 0), ("PERIOD_AMOUNT_USD", "decimal", 18, 2), ("YTD_AMOUNT_USD", "decimal", 18, 2)]))
g.append(tgt_def("GL_BALANCE_WATCH", [("COMPANY_CODE", "string", 4, 0), ("COMPANY_NAME", "string", 60, 0), ("ACCOUNT_CODE", "string", 8, 0),
                                      ("ACCOUNT_TYPE", "string", 12, 0), ("FISCAL_PERIOD", "string", 6, 0), ("COST_CENTER_LAST", "string", 6, 0),
                                      ("DOC_COUNT", "number", 10, 0), ("PERIOD_AMOUNT_USD", "decimal", 18, 2), ("YTD_AMOUNT_USD", "decimal", 18, 2)]))
g.append(tgt_def("REJ_GL_BALANCE", [("COMPANY_CODE", "string", 4, 0), ("COMPANY_NAME", "string", 60, 0), ("ACCOUNT_CODE", "string", 8, 0),
                                    ("ACCOUNT_TYPE", "string", 12, 0), ("FISCAL_PERIOD", "string", 6, 0), ("COST_CENTER_LAST", "string", 6, 0),
                                    ("DOC_COUNT", "number", 10, 0), ("PERIOD_AMOUNT_USD", "decimal", 18, 2), ("YTD_AMOUNT_USD", "decimal", 18, 2)]))
g.append(tgt_def("FACT_INTERCO_ELIM", [("DOC_NO", "string", 10, 0), ("COMPANY_A", "string", 4, 0), ("COMPANY_B", "string", 4, 0),
                                       ("ACCOUNT_RECV", "string", 8, 0), ("AMOUNT_ELIM", "decimal", 15, 2), ("SOURCE_FLAG", "string", 6, 0)]))
g.append(tgt_def("INTERCO_UNMATCHED", [("DOC_NO", "string", 10, 0), ("COMPANY_CODE", "string", 4, 0), ("COUNTERPARTY_CODE", "string", 4, 0),
                                       ("AMOUNT_EUR", "decimal", 15, 2), ("FISCAL_PERIOD", "string", 6, 0)]))
g.append(tgt_def("TRIAL_BALANCE_VARIANCE", [("COMPANY_CODE", "string", 4, 0), ("ACCOUNT_CODE", "string", 8, 0), ("ACCOUNT_TYPE", "string", 12, 0),
                                            ("FISCAL_PERIOD", "string", 6, 0), ("ACTUAL_USD", "decimal", 18, 2), ("BUDGET_USD", "decimal", 18, 2),
                                            ("VARIANCE_USD", "decimal", 18, 2), ("VARIANCE_STATUS", "string", 12, 0), ("BANK_IBAN_VALID", "string", 1, 0),
                                            ("RANK_INDEX", "number", 5, 0)]))
g.append(tgt_def("TOP_VARIANCE_RANK", [("COMPANY_CODE", "string", 4, 0), ("ACCOUNT_CODE", "string", 8, 0), ("ACCOUNT_TYPE", "string", 12, 0),
                                       ("FISCAL_PERIOD", "string", 6, 0), ("ACTUAL_USD", "decimal", 18, 2), ("BUDGET_USD", "decimal", 18, 2),
                                       ("VARIANCE_USD", "decimal", 18, 2), ("VARIANCE_STATUS", "string", 12, 0), ("BANK_IBAN_VALID", "string", 1, 0),
                                       ("RANK_INDEX", "number", 5, 0)]))
g.append(tgt_def("TB_COMPANY_CHECK", [("COMPANY_CODE", "string", 4, 0), ("SUM_ACTUAL_USD", "decimal", 18, 2), ("BALANCE_CHECK", "string", 20, 0)]))

# ---- M1: m_FIN_STAGE_JOURNAL (journal pipeline + budget pipeline with Normalizer)
m1_t = [
    trn("SQ_JOURNAL_FIXED", "Source Qualifier", [tf("JOURNAL_LINE", "OUTPUT", "string", 98)],
        [ta("Source Filter", ""), ta("Number Of Sorted Ports", "0")]),
    trn("EXP_PARSE_JOURNAL", "Expression", [
        tf("JOURNAL_LINE", "INPUT", "string", 98),
        tf("COMPANY_CODE", "OUTPUT", "string", 4, 0, "UPPER(LTRIM(RTRIM(SUBSTR(JOURNAL_LINE,1,4))))"),
        tf("ACCOUNT_RAW", "OUTPUT", "string", 8, 0, "SUBSTR(JOURNAL_LINE,5,8)"),
        tf("ACCOUNT_CODE", "OUTPUT", "string", 8, 0, "LPAD(LTRIM(RTRIM(SUBSTR(JOURNAL_LINE,5,8))), 8, '0')"),
        tf("COST_CENTER", "OUTPUT", "string", 6, 0, "IIF(ISNULL(LTRIM(RTRIM(SUBSTR(JOURNAL_LINE,13,6)))) OR LTRIM(RTRIM(SUBSTR(JOURNAL_LINE,13,6))) = '', 'UNASSIGNED', LTRIM(RTRIM(SUBSTR(JOURNAL_LINE,13,6))))"),
        tf("POST_DATE", "OUTPUT", "date/time", 19, 0, "IS_DATE(SUBSTR(JOURNAL_LINE,19,8), 'YYYYMMDD') ... TO_DATE(SUBSTR(JOURNAL_LINE,19,8), 'YYYYMMDD')"),
        tf("CURRENCY_CODE", "OUTPUT", "string", 3, 0, "UPPER(LTRIM(RTRIM(SUBSTR(JOURNAL_LINE,27,3))))"),
        tf("AMOUNT_TXN", "OUTPUT", "decimal", 15, 2, "TO_DECIMAL(LTRIM(RTRIM(SUBSTR(JOURNAL_LINE,30,15))), 2)"),
        tf("DOC_NO", "OUTPUT", "string", 10, 0, "LTRIM(RTRIM(SUBSTR(JOURNAL_LINE,45,10)))"),
        tf("DESCRIPTION_TXT", "OUTPUT", "string", 38, 0, "LTRIM(RTRIM(SUBSTR(JOURNAL_LINE,55,38)))"),
        tf("LEDGER_CODE", "OUTPUT", "string", 2, 0, "LTRIM(RTRIM(SUBSTR(JOURNAL_LINE,93,2)))"),
        tf("COUNTERPARTY_CODE", "OUTPUT", "string", 4, 0, "IIF(LTRIM(RTRIM(SUBSTR(JOURNAL_LINE,95,4))) = '', NULL, UPPER(LTRIM(RTRIM(SUBSTR(JOURNAL_LINE,95,4)))))"),
        tf("FISCAL_PERIOD", "OUTPUT", "string", 6, 0, "TO_CHAR(POST_DATE, 'YYYYMM')")]),
    trn("FLT_LEDGER_NONZERO", "Filter", [tf("AMOUNT_TXN", "INPUT", "decimal", 15, 2)], [ta("Filter Condition", "LEDGER_CODE <> 'BU' AND AMOUNT_TXN <> 0")]),
    trn("LKP_FX_EXACT", "Lookup Procedure", [tf("RATE_DATE", "INPUT", "date/time"), tf("CURRENCY", "INPUT", "string", 3),
                                             tf("RATE_TO_EUR", "LOOKUP", "decimal", 12, 4)],
        [ta("Lookup condition", "RATE_DATE = POST_DATE AND CURRENCY = CURRENCY_CODE"), ta("Lookup Policy on Multiple Match", "Report Error"),
         ta("Lookup table name", "SRC_FX_RATES")]),
    trn("LKP_FX_PRIOR_MONTH", "Lookup Procedure", [tf("RATE_DATE", "INPUT", "date/time"), tf("CURRENCY", "INPUT", "string", 3),
                                                   tf("RATE_TO_EUR", "LOOKUP", "decimal", 12, 4)],
        [ta("Lookup condition", "RATE_DATE = LAST_DAY(ADD_TO_DATE(POST_DATE, 'MM', -1)) AND CURRENCY = CURRENCY_CODE"),
         ta("Lookup Policy on Multiple Match", "Report Error"), ta("Lookup table name", "SRC_FX_RATES")]),
    trn("EXP_EUR", "Expression", [tf("RATE_EXACT", "INPUT", "decimal", 12, 4), tf("RATE_PRIOR", "INPUT", "decimal", 12, 4),
                                  tf("AMOUNT_TXN", "INPUT", "decimal", 15, 2),
                                  tf("FX_RATE_EUR", "OUTPUT", "decimal", 12, 4, "IIF(ISNULL(RATE_EXACT), RATE_PRIOR, RATE_EXACT)"),
                                  tf("AMOUNT_EUR", "OUTPUT", "decimal", 15, 2, "ROUND(AMOUNT_TXN * FX_RATE_EUR, 2)")]),
    trn("RTR_JOURNAL", "Router", [tf("POST_DATE", "INPUT", "date/time"), tf("AMOUNT_EUR", "INPUT", "decimal", 15, 2), tf("AMOUNT_TXN", "INPUT", "decimal", 15, 2)],
        [ta("Group Filter Condition", "POSTED: POST_DATE IS NOT NULL AND POST_DATE > $$LAST_EXTRACT_DATE AND AMOUNT_EUR IS NOT NULL | REVIEW: ABS(AMOUNT_TXN) >= 250000 | DEFAULT -> ERR_GL_JOURNAL_LINE")]),
    trn("EXP_REJECT_REASON", "Expression", [tf("POST_DATE", "INPUT", "date/time"), tf("REJECT_REASON", "OUTPUT", "string", 30, 0,
        "IIF(ISNULL(POST_DATE), 'BAD_DATE', IIF(POST_DATE <= $$LAST_EXTRACT_DATE, 'BEFORE_WATERMARK', IIF(ISNULL(AMOUNT_EUR), 'NO_FX_RATE', 'UNROUTED')))")]),
    trn("SRC_BUDGET_SQ", "Source Qualifier", [tf("BUDGET_VERSION", "OUTPUT", "string", 20)],
        [ta("Sql Query", "SELECT * FROM SRC_BUDGET_WIDE WHERE FISCAL_YEAR = 2026"), ta("User Defined Join", "")]),
    trn("NRM_BUDGET_PERIODS", "Normalizer", [tf("AMT_P01", "INPUT", "decimal", 15, 2), tf("PERIOD_NO", "OUTPUT", "number", 2, 0),
                                             tf("GCID", "OUTPUT", "number", 4, 0)],
        [ta("Occurs", "12"), ta("Normalizer Columns", "AMT_P01..AMT_P12 -> BUDGET_AMOUNT")]),
]
m1_inst = ["    <INSTANCE NAME=\"SRC_GL_JOURNAL_FIXED\" TRANSFORMATION_NAME=\"SRC_GL_JOURNAL_FIXED\" TRANSFORMATION_TYPE=\"Source Definition\" TYPE=\"SOURCE\"/>",
           "    <INSTANCE NAME=\"SC_EXP_ACCT_KEY\" TRANSFORMATION_NAME=\"SC_EXP_ACCT_KEY\" TRANSFORMATION_TYPE=\"Expression\" TYPE=\"TRANSFORMATION\"/>",
           inst("SQ_JOURNAL_FIXED", "SQ_JOURNAL_FIXED", "Source Qualifier"), inst("EXP_PARSE_JOURNAL", "EXP_PARSE_JOURNAL", "Expression"),
           inst("FLT_LEDGER_NONZERO", "FLT_LEDGER_NONZERO", "Filter"), inst("LKP_FX_EXACT", "LKP_FX_EXACT", "Lookup Procedure"),
           inst("LKP_FX_PRIOR_MONTH", "LKP_FX_PRIOR_MONTH", "Lookup Procedure"), inst("EXP_EUR", "EXP_EUR", "Expression"),
           inst("RTR_JOURNAL", "RTR_JOURNAL", "Router"), inst("EXP_REJECT_REASON", "EXP_REJECT_REASON", "Expression"),
           inst("SRC_BUDGET_SQ", "SRC_BUDGET_SQ", "Source Qualifier"), inst("NRM_BUDGET_PERIODS", "NRM_BUDGET_PERIODS", "Normalizer"),
           "    <INSTANCE NAME=\"MPLT_FX_TRIANGULATE\" TRANSFORMATION_NAME=\"MPLT_FX_TRIANGULATE\" TRANSFORMATION_TYPE=\"Mapplet\" TYPE=\"MAPPLET\"/>",
           "    <INSTANCE NAME=\"STG_GL_JOURNAL_LINE\" TRANSFORMATION_NAME=\"STG_GL_JOURNAL_LINE\" TRANSFORMATION_TYPE=\"Target Definition\" TYPE=\"TARGET\"/>",
           "    <INSTANCE NAME=\"ERR_GL_JOURNAL_LINE\" TRANSFORMATION_NAME=\"ERR_GL_JOURNAL_LINE\" TRANSFORMATION_TYPE=\"Target Definition\" TYPE=\"TARGET\"/>",
           "    <INSTANCE NAME=\"GL_JOURNAL_REVIEW\" TRANSFORMATION_NAME=\"GL_JOURNAL_REVIEW\" TRANSFORMATION_TYPE=\"Target Definition\" TYPE=\"TARGET\"/>",
           "    <INSTANCE NAME=\"STG_BUDGET_LINE\" TRANSFORMATION_NAME=\"STG_BUDGET_LINE\" TRANSFORMATION_TYPE=\"Target Definition\" TYPE=\"TARGET\"/>"]
m1_conn = [conn("SRC_GL_JOURNAL_FIXED", "JOURNAL_LINE", "SQ_JOURNAL_FIXED", "JOURNAL_LINE"),
           conn("SQ_JOURNAL_FIXED", "JOURNAL_LINE", "EXP_PARSE_JOURNAL", "JOURNAL_LINE"),
           conn("EXP_PARSE_JOURNAL", "AMOUNT_TXN", "FLT_LEDGER_NONZERO", "AMOUNT_TXN"),
           conn("FLT_LEDGER_NONZERO", "POST_DATE", "LKP_FX_EXACT", "RATE_DATE"),
           conn("FLT_LEDGER_NONZERO", "POST_DATE", "LKP_FX_PRIOR_MONTH", "RATE_DATE"),
           conn("LKP_FX_EXACT", "RATE_TO_EUR", "EXP_EUR", "RATE_EXACT"),
           conn("LKP_FX_PRIOR_MONTH", "RATE_TO_EUR", "EXP_EUR", "RATE_PRIOR"),
           conn("EXP_EUR", "AMOUNT_EUR", "RTR_JOURNAL", "AMOUNT_EUR"),
           conn("RTR_JOURNAL", "DEFAULT", "EXP_REJECT_REASON", "POST_DATE"),
           conn("EXP_REJECT_REASON", "REJECT_REASON", "ERR_GL_JOURNAL_LINE", "REJECT_REASON"),
           conn("SRC_BUDGET_SQ", "BUDGET_VERSION", "NRM_BUDGET_PERIODS", "AMT_P01"),
           conn("NRM_BUDGET_PERIODS", "PERIOD_NO", "STG_BUDGET_LINE", "PERIOD_NO")]
m1 = mapping("m_FIN_STAGE_JOURNAL", m1_t, m1_inst, m1_conn,
             variables=[("$$LAST_EXTRACT_DATE", "date/time", "2026-10-31", "MAX")])

# ---- M2: m_FIN_DIM_ACCOUNT_SCD2
m2_t = [
    trn("EXP_COA_NORMALIZE", "Expression", [tf("ACCT_CODE", "INPUT", "string", 10), tf("ACCT_NAME", "INPUT", "string", 60),
                                           tf("PARENT_ACCT_CODE", "INPUT", "string", 10), tf("ACCT_TYPE", "INPUT", "string", 12), tf("STATUS", "INPUT", "string", 10),
                                           tf("ACCOUNT_KEY", "OUTPUT", "string", 8, 0, "<reusable EXP_ACCT_KEY>"),
                                           tf("ACCOUNT_TYPE", "OUTPUT", "string", 12, 0, "UPPER(LTRIM(RTRIM(ACCT_TYPE)))")]),
    trn("JNR_SELF_PARENT", "Joiner", [tf("PARENT_ACCT_CODE", "MASTER", "string", 10), tf("ACCT_CODE", "MASTER", "string", 10),
                                      tf("PARENT_NAME", "INPUT", "string", 60)],
        [ta("Join Type", "Detail Outer Join"), ta("Join Condition", "PARENT_ACCT_CODE = ACCT_CODE1")]),
    trn("EXP_ROW_HASH", "Expression", [tf("ROW_HASH", "OUTPUT", "string", 32, 0,
        "MD5(TO_CHAR(COALESCE(ACCT_NAME,'')) || '|' || COALESCE(PARENT_ACCT_CODE,'') || '|' || COALESCE(ACCOUNT_TYPE,'') || '|' || COALESCE(PARENT_NAME,''))")]),
    trn("LKP_DIM_ACCOUNT_CURRENT", "Lookup Procedure", [tf("ACCOUNT_CODE", "INPUT", "string", 8), tf("ROW_HASH", "LOOKUP", "string", 32),
                                                        tf("ACCOUNT_SK", "LOOKUP", "number", 10)],
        [ta("Lookup condition", "ACCOUNT_CODE = ACCOUNT_CODE1 AND CURRENT_FLAG = 'Y'"), ta("Lookup table name", "DIM_ACCOUNT")]),
    trn("SEQ_ACCOUNT_SK", "Sequence Generator", [tf("NEXTVAL", "OUTPUT", "number", 10, 0)],
        [ta("Start Value", "1001"), ta("Increment By", "1"), ta("Current Value", "1001"), ta("Connected to insert path only", "YES")]),
    trn("UPD_STRATEGY_ACCOUNT", "Update Strategy", [tf("ROW_HASH", "INPUT", "string", 32), tf("ACCOUNT_SK", "INPUT", "number", 10)],
        [ta("Update Strategy Expression", "IIF(ISNULL(ACCOUNT_SK) AND NOT ISNULL(ACCOUNT_CODE), DD_INSERT, IIF(ROW_HASH <> EXISTING_HASH, DD_UPDATE, DD_REJECT))"),
         ta("Removed from source (no snapshot row)", "DD_DELETE")]),
    trn("RTR_ACCOUNT_CHANGE", "Router", [tf("ROW_HASH", "INPUT", "string", 32)], [ta("Group Filter Condition", "NEW | CHANGED | REMOVED")]),
]
m2_i = ["    <INSTANCE NAME=\"SC_SRC_COA_SNAPSHOT\" TRANSFORMATION_NAME=\"SRC_COA_SNAPSHOT\" TRANSFORMATION_TYPE=\"Source Definition\" TYPE=\"SOURCE\"/>",
        "    <INSTANCE NAME=\"SRC_COA_PARENT_SELF\" TRANSFORMATION_NAME=\"SRC_COA_SNAPSHOT\" TRANSFORMATION_TYPE=\"Source Definition\" TYPE=\"SOURCE\"/>",
        "    <INSTANCE NAME=\"DIM_ACCOUNT\" TRANSFORMATION_NAME=\"DIM_ACCOUNT\" TRANSFORMATION_TYPE=\"Target Definition\" TYPE=\"TARGET\"/>"] + [
        inst(n, n, t) for n, t in [("EXP_COA_NORMALIZE", "Expression"), ("JNR_SELF_PARENT", "Joiner"), ("EXP_ROW_HASH", "Expression"),
                                   ("LKP_DIM_ACCOUNT_CURRENT", "Lookup Procedure"), ("SEQ_ACCOUNT_SK", "Sequence Generator"),
                                   ("UPD_STRATEGY_ACCOUNT", "Update Strategy"), ("RTR_ACCOUNT_CHANGE", "Router")]]
m2_conn = [conn("SC_SRC_COA_SNAPSHOT", "ACCT_CODE", "EXP_COA_NORMALIZE", "ACCT_CODE"),
           conn("SRC_COA_PARENT_SELF", "ACCT_CODE", "JNR_SELF_PARENT", "PARENT_ACCT_CODE"),
           conn("EXP_COA_NORMALIZE", "ACCOUNT_KEY", "JNR_SELF_PARENT", "ACCT_CODE"),
           conn("JNR_SELF_PARENT", "PARENT_NAME", "EXP_ROW_HASH", "ACCT_NAME"),
           conn("EXP_ROW_HASH", "ROW_HASH", "LKP_DIM_ACCOUNT_CURRENT", "ROW_HASH"),
           conn("LKP_DIM_ACCOUNT_CURRENT", "ACCOUNT_SK", "UPD_STRATEGY_ACCOUNT", "ACCOUNT_SK"),
           conn("UPD_STRATEGY_ACCOUNT", "ROW_HASH", "RTR_ACCOUNT_CHANGE", "ROW_HASH"),
           conn("SEQ_ACCOUNT_SK", "NEXTVAL", "DIM_ACCOUNT", "ACCOUNT_SK")]
m2 = mapping("m_FIN_DIM_ACCOUNT_SCD2", m2_t, m2_i, m2_conn, variables=[("$$LOAD_DATE", "date/time", "2026-12-08", "NONE"),
                                                                       ("$$EXPIRE_DATE", "date/time", "2026-12-07", "NONE")])

# ---- M3: m_FIN_FACT_GL_BALANCE
m3_t = [
    trn("SQ_STG_JOURNAL", "Source Qualifier", [tf("COST_CENTER", "OUTPUT", "string", 6)],
        [ta("Sql Query", "SELECT * FROM STG_GL_JOURNAL_LINE"), ta("Source Filter", "")]),
    trn("LKP_COMPANY_MASTER", "Lookup Procedure", [tf("COMPANY_CODE", "INPUT", "string", 4), tf("COMPANY_NAME", "LOOKUP", "string", 60),
                                                  tf("LOCAL_CCY", "LOOKUP", "string", 3)],
        [ta("Lookup condition", "COMPANY_CODE = COMPANY_CODE1"), ta("Lookup Policy on Multiple Match", "Report Error")]),
    trn("LKP_ACCOUNT_TYPE", "Lookup Procedure", [tf("ACCOUNT_CODE", "INPUT", "string", 8), tf("ACCOUNT_TYPE", "LOOKUP", "string", 12)],
        [ta("Lookup condition", "ACCOUNT_CODE = ACCOUNT_CODE1 AND CURRENT_FLAG = 'Y'"), ta("Lookup Policy on Multiple Match", "Report Error")]),
    trn("EXP_ACCOUNT_TYPE_FALLBACK", "Expression", [tf("ACCOUNT_TYPE_LKP", "INPUT", "string", 12), tf("GROUP_TYPE_LKP", "INPUT", "string", 12),
                                                    tf("ACCOUNT_TYPE", "OUTPUT", "string", 12, 0, "IIF(ISNULL(ACCOUNT_TYPE_LKP), IIF(ISNULL(GROUP_TYPE_LKP), 'UNKNOWN', GROUP_TYPE_LKP), ACCOUNT_TYPE_LKP)")]),
    trn("LKP_GROUP_TYPE_FALLBACK", "Lookup Procedure", [tf("GROUP_CODE", "INPUT", "string", 8), tf("ACCOUNT_TYPE", "LOOKUP", "string", 12)],
        [ta("Lookup condition", "ACCOUNT_CODE = GROUP_CODE AND CURRENT_FLAG = 'Y'")]),
    trn("EXP_PARENT_GROUP_CODE", "Expression", [tf("ACCOUNT_CODE", "INPUT", "string", 8),
                                               tf("GROUP_CODE", "OUTPUT", "string", 8, 0, "SUBSTR(ACCOUNT_CODE,1,2) || '000000'")]),
]
m3_t.append(trn("SRT_BALANCE_KEYS", "Sorter", [tf("COMPANY_CODE", "INPUT/OUTPUT", "string", 4), tf("ACCOUNT_CODE", "INPUT/OUTPUT", "string", 8),
                                              tf("FISCAL_PERIOD", "INPUT/OUTPUT", "string", 6), tf("DOC_NO", "INPUT/OUTPUT", "string", 10),
                                              tf("COST_CENTER", "INPUT/OUTPUT", "string", 6)],
                                  [ta("Sorter Key", "COMPANY_CODE, ACCOUNT_CODE, FISCAL_PERIOD, DOC_NO, COST_CENTER"), ta("Distinct", "NO")]))
m3_t.append(trn("AGG_BALANCE_PERIOD", "Aggregator", [tf("COMPANY_CODE", "INPUT/OUTPUT", "string", 4), tf("ACCOUNT_CODE", "INPUT/OUTPUT", "string", 8),
                                                    tf("FISCAL_PERIOD", "INPUT/OUTPUT", "string", 6), tf("PERIOD_AMOUNT_USD", "OUTPUT", "decimal", 18, 2, "SUM(AMOUNT_GRP)"),
                                                    tf("DOC_COUNT", "OUTPUT", "number", 10, 0, "COUNT(DOC_NO)"),
                                                    tf("COST_CENTER_LAST", "OUTPUT", "string", 6, 0, "COST_CENTER")],
                                    [ta("Sorted Input", "YES"), ta("Group By", "COMPANY_CODE, ACCOUNT_CODE, FISCAL_PERIOD")]))
m3_t.append(trn("EXP_YTD_RUNNING", "Expression", [tf("V_PREV_KEY", "VARIABLE", "string", 30, 0, "IIF(COMPANY_CODE || ACCOUNT_CODE = V_PREV_KEY AND SUBSTR(FISCAL_PERIOD,1,4) = V_PREV_YEAR, V_YTD + PERIOD_AMOUNT_USD, PERIOD_AMOUNT_USD)"),
                                                  tf("YTD_AMOUNT_USD", "OUTPUT", "decimal", 18, 2, "V_YTD")],
                                  [ta("Row order", "Sorted by COMPANY_CODE, ACCOUNT_CODE, FISCAL_PERIOD (variable ports, row-order dependent)")]))
m3_t.append(trn("RTR_FACT_BALANCE", "Router", [tf("ACCOUNT_TYPE", "INPUT", "string", 12), tf("YTD_AMOUNT_USD", "INPUT", "decimal", 18, 2)],
                [ta("Group Filter Condition", "MAIN: ACCOUNT_TYPE <> 'UNKNOWN' | WATCH: ABS(YTD_AMOUNT_USD) >= 500000 | DEFAULT -> REJ_GL_BALANCE")]))
m3_i = ["    <INSTANCE NAME=\"SQ_STG_JOURNAL\" TRANSFORMATION_NAME=\"SQ_STG_JOURNAL\" TRANSFORMATION_TYPE=\"Source Qualifier\" TYPE=\"TRANSFORMATION\"/>",
        "    <INSTANCE NAME=\"MPLT_FX_TRIANGULATE\" TRANSFORMATION_NAME=\"MPLT_FX_TRIANGULATE\" TRANSFORMATION_TYPE=\"Mapplet\" TYPE=\"MAPPLET\"/>",
        "    <INSTANCE NAME=\"FACT_GL_BALANCE\" TRANSFORMATION_NAME=\"FACT_GL_BALANCE\" TRANSFORMATION_TYPE=\"Target Definition\" TYPE=\"TARGET\"/>",
        "    <INSTANCE NAME=\"GL_BALANCE_WATCH\" TRANSFORMATION_NAME=\"GL_BALANCE_WATCH\" TRANSFORMATION_TYPE=\"Target Definition\" TYPE=\"TARGET\"/>",
        "    <INSTANCE NAME=\"REJ_GL_BALANCE\" TRANSFORMATION_NAME=\"REJ_GL_BALANCE\" TRANSFORMATION_TYPE=\"Target Definition\" TYPE=\"TARGET\"/>"] + [
        inst(n, n, t) for n, t in [("LKP_COMPANY_MASTER", "Lookup Procedure"), ("LKP_ACCOUNT_TYPE", "Lookup Procedure"),
                                   ("LKP_GROUP_TYPE_FALLBACK", "Lookup Procedure"), ("EXP_PARENT_GROUP_CODE", "Expression"),
                                   ("EXP_ACCOUNT_TYPE_FALLBACK", "Expression"), ("SRT_BALANCE_KEYS", "Sorter"),
                                   ("AGG_BALANCE_PERIOD", "Aggregator"), ("EXP_YTD_RUNNING", "Expression"), ("RTR_FACT_BALANCE", "Router")]]
m3_conn = [conn("SQ_STG_JOURNAL", "COST_CENTER", "LKP_COMPANY_MASTER", "COMPANY_CODE"),
           conn("LKP_COMPANY_MASTER", "COMPANY_NAME", "LKP_ACCOUNT_TYPE", "ACCOUNT_CODE"),
           conn("LKP_ACCOUNT_TYPE", "ACCOUNT_TYPE", "EXP_ACCOUNT_TYPE_FALLBACK", "ACCOUNT_TYPE_LKP"),
           conn("EXP_PARENT_GROUP_CODE", "GROUP_CODE", "LKP_GROUP_TYPE_FALLBACK", "GROUP_CODE"),
           conn("LKP_GROUP_TYPE_FALLBACK", "ACCOUNT_TYPE", "EXP_ACCOUNT_TYPE_FALLBACK", "GROUP_TYPE_LKP"),
           conn("MPLT_FX_TRIANGULATE", "AMOUNT_GRP", "SRT_BALANCE_KEYS", "COMPANY_CODE"),
           conn("SRT_BALANCE_KEYS", "COMPANY_CODE", "AGG_BALANCE_PERIOD", "COMPANY_CODE"),
           conn("AGG_BALANCE_PERIOD", "PERIOD_AMOUNT_USD", "EXP_YTD_RUNNING", "PERIOD_AMOUNT_USD"),
           conn("EXP_YTD_RUNNING", "YTD_AMOUNT_USD", "RTR_FACT_BALANCE", "YTD_AMOUNT_USD"),
           conn("RTR_FACT_BALANCE", "MAIN", "FACT_GL_BALANCE", "COMPANY_CODE"),
           conn("RTR_FACT_BALANCE", "WATCH", "GL_BALANCE_WATCH", "COMPANY_CODE"),
           conn("RTR_FACT_BALANCE", "DEFAULT", "REJ_GL_BALANCE", "COMPANY_CODE")]
m3 = mapping("m_FIN_FACT_GL_BALANCE", m3_t, m3_i, m3_conn, variables=[("$$ERR_RATIO", "decimal", "0", "NONE")])

# ---- M4: m_FIN_INTERCO_ELIM (self-join of STG_GL_JOURNAL_LINE)
m4_t = [
    trn("SQ_IC_RECEIVABLE", "Source Qualifier", [tf("DOC_NO", "OUTPUT", "string", 10)], [ta("Sql Query", "SELECT * FROM STG_GL_JOURNAL_LINE WHERE ACCOUNT_CODE = '19900100' AND COUNTERPARTY_CODE IS NOT NULL")]),
    trn("SQ_IC_PAYABLE", "Source Qualifier", [tf("DOC_NO", "OUTPUT", "string", 10)], [ta("Sql Query", "SELECT * FROM STG_GL_JOURNAL_LINE WHERE ACCOUNT_CODE = '29900100' AND COUNTERPARTY_CODE IS NOT NULL")]),
    trn("JNR_IC_MATCH", "Joiner", [tf("DOC_NO", "MASTER", "string", 10), tf("DOC_NO1", "DETAIL", "string", 10)],
        [ta("Join Type", "Normal Join"), ta("Join Condition", "DOC_NO = DOC_NO1 AND COMPANY_CODE = COUNTERPARTY_CODE1 AND COUNTERPARTY_CODE = COMPANY_CODE1 AND AMOUNT_EUR + AMOUNT_EUR1 = 0")]),
    trn("TC_COMMIT_PER_COMPANY", "Transaction Control", [tf("COMPANY_CODE", "INPUT", "string", 4)],
        [ta("Transaction Control Condition", "IIF(COMPANY_CODE <> PREV_COMPANY, TC_COMMIT_BEFORE, TC_CONTINUE_TRANSACTION)")]),
    trn("UNN_IC_ELIM", "Union Transformation", [tf("DOC_NO", "INPUT", "string", 10)], [ta("Group", "AUTO_MATCH, MANUAL_ADJ")]),
]
m4_i = ["    <INSTANCE NAME=\"SC_STG_JOURNAL\" TRANSFORMATION_NAME=\"STG_GL_JOURNAL_LINE\" TRANSFORMATION_TYPE=\"Source Definition\" TYPE=\"SOURCE\"/>",
        "    <INSTANCE NAME=\"SQ_IC_RECEIVABLE\" TRANSFORMATION_NAME=\"SQ_IC_RECEIVABLE\" TRANSFORMATION_TYPE=\"Source Qualifier\" TYPE=\"TRANSFORMATION\"/>",
        "    <INSTANCE NAME=\"SQ_IC_PAYABLE\" TRANSFORMATION_NAME=\"SQ_IC_PAYABLE\" TRANSFORMATION_TYPE=\"Source Qualifier\" TYPE=\"TRANSFORMATION\"/>",
        inst("JNR_IC_MATCH", "JNR_IC_MATCH", "Joiner"), inst("TC_COMMIT_PER_COMPANY", "TC_COMMIT_PER_COMPANY", "Transaction Control"),
        inst("UNN_IC_ELIM", "UNN_IC_ELIM", "Union Transformation"),
        "    <INSTANCE NAME=\"FACT_INTERCO_ELIM\" TRANSFORMATION_NAME=\"FACT_INTERCO_ELIM\" TRANSFORMATION_TYPE=\"Target Definition\" TYPE=\"TARGET\"/>",
        "    <INSTANCE NAME=\"INTERCO_UNMATCHED\" TRANSFORMATION_NAME=\"INTERCO_UNMATCHED\" TRANSFORMATION_TYPE=\"Target Definition\" TYPE=\"TARGET\"/>"]
m4_conn = [conn("SC_STG_JOURNAL", "DOC_NO", "SQ_IC_RECEIVABLE", "DOC_NO"), conn("SC_STG_JOURNAL", "DOC_NO", "SQ_IC_PAYABLE", "DOC_NO"),
           conn("SQ_IC_RECEIVABLE", "DOC_NO", "JNR_IC_MATCH", "DOC_NO"), conn("SQ_IC_PAYABLE", "DOC_NO", "JNR_IC_MATCH", "DOC_NO1"),
           conn("JNR_IC_MATCH", "DOC_NO", "TC_COMMIT_PER_COMPANY", "COMPANY_CODE"), conn("TC_COMMIT_PER_COMPANY", "DOC_NO", "UNN_IC_ELIM", "DOC_NO"),
           conn("UNN_IC_ELIM", "DOC_NO", "FACT_INTERCO_ELIM", "DOC_NO"), conn("JNR_IC_MATCH", "DETAIL", "INTERCO_UNMATCHED", "DOC_NO")]
m4 = mapping("m_FIN_INTERCO_ELIM", m4_t, m4_i, m4_conn)

# ---- M5: m_FIN_TB_VARIANCE
m5_t = [
    trn("AGG_ACTUAL_PERIOD", "Aggregator", [tf("COMPANY_CODE", "INPUT/OUTPUT", "string", 4), tf("ACCOUNT_CODE", "INPUT/OUTPUT", "string", 8),
                                            tf("FISCAL_PERIOD", "INPUT/OUTPUT", "string", 6), tf("ACTUAL_USD", "OUTPUT", "decimal", 18, 2, "SUM(PERIOD_AMOUNT_USD)")], []),
    trn("AGG_BUDGET_PERIOD", "Aggregator", [tf("COMPANY_CODE", "INPUT/OUTPUT", "string", 4), tf("ACCOUNT_CODE", "INPUT/OUTPUT", "string", 8),
                                            tf("FISCAL_PERIOD", "INPUT/OUTPUT", "string", 6), tf("BUDGET_USD", "OUTPUT", "decimal", 18, 2, "SUM(BUDGET_AMOUNT)")], []),
    trn("JNR_ACTUAL_BUDGET", "Joiner", [tf("ACTUAL_USD", "MASTER", "decimal", 18, 2), tf("BUDGET_USD", "DETAIL", "decimal", 18, 2)],
        [ta("Join Type", "Full Outer Join"), ta("Join Condition", "COMPANY_CODE = COMPANY_CODE1 AND ACCOUNT_CODE = ACCOUNT_CODE1 AND FISCAL_PERIOD = FISCAL_PERIOD1")]),
    trn("EXP_VARIANCE_STATUS", "Expression", [tf("VARIANCE_USD", "OUTPUT", "decimal", 18, 2, "ACTUAL_USD - BUDGET_USD"),
        tf("VARIANCE_STATUS", "OUTPUT", "string", 12, 0, "DECODE(TRUE, ISNULL(BUDGET_USD), 'NO_BUDGET', ABS(VARIANCE_USD) < 1000, 'ON_PLAN', VARIANCE_USD > 0, 'OVER', 'UNDER')")]),
    trn("RNK_VARIANCE", "Rank", [tf("VARIANCE_USD", "INPUT", "decimal", 18, 2), tf("RANKINDEX", "OUTPUT", "number", 5, 0)],
        [ta("Top/Bottom", "Top"), ta("Number Of Ranks", "3"), ta("Rank Port", "VARIANCE_USD"), ta("Group By", "COMPANY_CODE")]),
    trn("JAVA_IBAN_CHECK", "Java Transformation", [tf("BANK_IBAN", "INPUT", "string", 34), tf("BANK_IBAN_VALID", "OUTPUT", "string", 1)],
        [ta("Java code", "static boolean mod97(String s) { ... ISO 13616 check ... }  // isValidIban(BANK_IBAN) ? 'Y' : 'N'"),
         ta("Is Partitionable", "NO"), ta("Inputs Must Block", "NO")]),
    trn("SQL_TB_COMPANY_CHECK", "SQL", [tf("COMPANY_CODE", "INPUT", "string", 4), tf("SUM_ACTUAL_USD", "OUTPUT", "decimal", 18, 2)],
        [ta("SQL Query", "SELECT COMPANY_CODE, SUM(ACTUAL_USD) AS SUM_ACTUAL_USD FROM ... GROUP BY COMPANY_CODE")]),
]
m5_i = ["    <INSTANCE NAME=\"SC_FACT_GL_BALANCE\" TRANSFORMATION_NAME=\"FACT_GL_BALANCE\" TRANSFORMATION_TYPE=\"Source Definition\" TYPE=\"SOURCE\"/>",
        "    <INSTANCE NAME=\"SC_STG_BUDGET\" TRANSFORMATION_NAME=\"STG_BUDGET_LINE\" TRANSFORMATION_TYPE=\"Source Definition\" TYPE=\"SOURCE\"/>",
        "    <INSTANCE NAME=\"SC_DIM_COMPANY\" TRANSFORMATION_NAME=\"DIM_COMPANY_SRC\" TRANSFORMATION_TYPE=\"Source Definition\" TYPE=\"SOURCE\"/>"] + [
        inst(n, n, t) for n, t in [("AGG_ACTUAL_PERIOD", "Aggregator"), ("AGG_BUDGET_PERIOD", "Aggregator"), ("JNR_ACTUAL_BUDGET", "Joiner"),
                                   ("EXP_VARIANCE_STATUS", "Expression"), ("RNK_VARIANCE", "Rank"), ("JAVA_IBAN_CHECK", "Java Transformation"),
                                   ("SQL_TB_COMPANY_CHECK", "SQL")] + [
        ("TRIAL_BALANCE_VARIANCE", "Target Definition"), ("TOP_VARIANCE_RANK", "Target Definition"), ("TB_COMPANY_CHECK", "Target Definition")]]
m5_conn = [conn("SC_FACT_GL_BALANCE", "COMPANY_CODE", "AGG_ACTUAL_PERIOD", "COMPANY_CODE"),
           conn("SC_STG_BUDGET", "COMPANY_CODE", "AGG_BUDGET_PERIOD", "COMPANY_CODE"),
           conn("AGG_ACTUAL_PERIOD", "ACTUAL_USD", "JNR_ACTUAL_BUDGET", "ACTUAL_USD"),
           conn("AGG_BUDGET_PERIOD", "BUDGET_USD", "JNR_ACTUAL_BUDGET", "BUDGET_USD"),
           conn("JNR_ACTUAL_BUDGET", "VARIANCE_USD", "EXP_VARIANCE_STATUS", "VARIANCE_USD"),
           conn("EXP_VARIANCE_STATUS", "VARIANCE_STATUS", "RNK_VARIANCE", "VARIANCE_USD"),
           conn("RNK_VARIANCE", "RANKINDEX", "JAVA_IBAN_CHECK", "BANK_IBAN"),
           conn("JAVA_IBAN_CHECK", "BANK_IBAN_VALID", "TRIAL_BALANCE_VARIANCE", "BANK_IBAN_VALID"),
           conn("SC_DIM_COMPANY", "BANK_IBAN", "JAVA_IBAN_CHECK", "BANK_IBAN"),
           conn("JAVA_IBAN_CHECK", "BANK_IBAN_VALID", "SQL_TB_COMPANY_CHECK", "COMPANY_CODE"),
           conn("SQL_TB_COMPANY_CHECK", "SUM_ACTUAL_USD", "TB_COMPANY_CHECK", "SUM_ACTUAL_USD"),
           conn("RNK_VARIANCE", "RANKINDEX", "TOP_VARIANCE_RANK", "RANK_INDEX")]
m5 = mapping("m_FIN_TB_VARIANCE", m5_t, m5_i, m5_conn)

# =========================================================================== sessions
S_STAGE = session("s_m_FIN_STAGE_JOURNAL", "m_FIN_STAGE_JOURNAL", False, [
    '<ATTRIBUTE NAME="Source File Name" VALUE="$PMSourceFileDir/gl_journal_filelist.txt"/>',
    '<ATTRIBUTE NAME="Source filetype" VALUE="Indirect"/>',
    '<ATTRIBUTE NAME="Sql Query" VALUE="SELECT * FROM SRC_BUDGET_WIDE WHERE BUDGET_VERSION = &apos;BUD2026_V1&apos;"/>'])
S_DIM = session("s_m_FIN_DIM_ACCOUNT_SCD2", "m_FIN_DIM_ACCOUNT_SCD2", False)
S_FACT = session("s_m_FIN_FACT_GL_BALANCE", "m_FIN_FACT_GL_BALANCE", True, [
    '<ATTRIBUTE NAME="Sql Query" VALUE="SELECT * FROM STG_GL_JOURNAL_LINE WHERE COST_CENTER &lt;&gt; &apos;UNASSIGNED&apos;"/>'])
S_INTERCO = session("s_m_FIN_INTERCO_ELIM", "m_FIN_INTERCO_ELIM", False)
S_TB = session("s_m_FIN_TB_VARIANCE", "m_FIN_TB_VARIANCE", False)

# =========================================================================== workflows / worklets
def task(name, ttype, extra=""):
    return f'    <TASKINSTANCE NAME={A(name)} TASKTYPE={A(ttype)} {extra}/>'


def link(frm, to, cond=""):
    return f'    <WORKFLOWLINK FROMTASK={A(frm)} TOTASK={A(to)} CONDITION={A(cond)}/>'


wklt_stage = ('  <WORKLET NAME="wklt_STAGE" DESCRIPTION="Parallel staging (journal + budget are in one mapping)">\n'
              + task("s_m_FIN_STAGE_JOURNAL", "Session") + "\n  </WORKLET>")
wklt_coa = ('  <WORKLET NAME="wklt_COA" DESCRIPTION="Nested worklet (level 2): COA SCD2 load">\n'
            + task("s_m_FIN_DIM_ACCOUNT_SCD2", "Session") + "\n  </WORKLET>")
wklt_dims = ('  <WORKLET NAME="wklt_DIMS" DESCRIPTION="Dimension load (level 1), contains wklt_COA">\n'
             + task("wklt_COA", "Worklet") + "\n  </WORKLET>")
wklt_facts = ('  <WORKLET NAME="wklt_FACTS" DESCRIPTION="Fact load: balance and interco elimination in parallel">\n'
              + task("s_m_FIN_FACT_GL_BALANCE", "Session") + "\n" + task("s_m_FIN_INTERCO_ELIM", "Session") + "\n  </WORKLET>")

wf_close = ('  <WORKFLOW NAME="wf_FIN_GL_MONTH_CLOSE" ISVALID="YES" DESCRIPTION="Month-end close, daily journal drop">\n'
            '    <SCHEDULER NAME="sch_DAILY_0600" TYPE="Run on Demand"/>\n'
            '    <WORKFLOWVARIABLE NAME="$$ERR_RATIO" DATATYPE="decimal" DEFAULTVALUE="0"/>\n'
            '    <WORKFLOWVARIABLE NAME="$$CLOSE_PERIOD" DATATYPE="string" DEFAULTVALUE="202611"/>\n'
            + task("Start", "Start") + "\n"
            + task("evt_WAIT_JOURNAL_READY", "Event-Wait", 'EVENTFILE="$PMSourceFileDir/indicators/journal_ready.flag"') + "\n"
            + task("wklt_STAGE", "Worklet") + "\n"
            + task("tmr_WAIT_CUTOFF", "Timer", 'TIMERTYPE="Relative" RELATIVETIME="00:00:05"') + "\n"
            + task("wklt_DIMS", "Worklet") + "\n"
            + task("asg_SET_ERR_RATIO", "Assignment", 'ASSIGNMENT="$$ERR_RATIO = $s_m_FIN_STAGE_JOURNAL.ErrRatio"') + "\n"
            + task("dec_DQ_GATE", "Decision", 'CONDITION="$s_m_FIN_STAGE_JOURNAL.TgtFailedRows = 0 AND $$ERR_RATIO &lt; 0.02"') + "\n"
            + task("wklt_FACTS", "Worklet") + "\n"
            + task("s_m_FIN_TB_VARIANCE", "Session") + "\n"
            + task("eml_DQ_FAILED", "Email", 'EMAILTO="gl-close-oncall@retail.example"') + "\n"
            + task("cmd_HOLD_FLAG", "Command", 'COMMAND="touch $PMSourceFileDir/indicators/close_hold.flag"') + "\n"
            + task("cmd_TOUCH_CLOSE_DONE", "Command", 'COMMAND="touch $PMSourceFileDir/indicators/fin_month_close.done"') + "\n"
            + "\n".join([link("Start", "evt_WAIT_JOURNAL_READY"), link("evt_WAIT_JOURNAL_READY", "wklt_STAGE"),
                         link("wklt_STAGE", "tmr_WAIT_CUTOFF"), link("tmr_WAIT_CUTOFF", "wklt_DIMS"),
                         link("wklt_STAGE", "asg_SET_ERR_RATIO"), link("asg_SET_ERR_RATIO", "dec_DQ_GATE"),
                         link("wklt_DIMS", "dec_DQ_GATE"), link("dec_DQ_GATE", "wklt_FACTS", "$dec_DQ_GATE.Condition = TRUE"),
                         link("wklt_FACTS", "s_m_FIN_TB_VARIANCE"), link("s_m_FIN_TB_VARIANCE", "cmd_TOUCH_CLOSE_DONE"),
                         link("dec_DQ_GATE", "eml_DQ_FAILED", "$dec_DQ_GATE.Condition = FALSE"), link("eml_DQ_FAILED", "cmd_HOLD_FLAG")])
            + "\n  </WORKFLOW>")
wf_reopen = ('  <WORKFLOW NAME="wf_FIN_GL_REOPEN" ISVALID="YES" DESCRIPTION="Re-run the fact load after a period reopen. Waits for the month-close indicator file (cross-workflow dependency)">\n'
             + task("Start", "Start") + "\n"
             + task("evt_WAIT_MONTH_CLOSED", "Event-Wait", 'EVENTFILE="$PMSourceFileDir/indicators/fin_month_close.done"') + "\n"
             + task("s_m_FIN_FACT_GL_BALANCE", "Session") + "\n"
             + task("tmr_SETTLE", "Timer", 'TIMERTYPE="Relative" RELATIVETIME="00:00:05"') + "\n"
             + task("cmd_TOUCH_REOPEN_DONE", "Command", 'COMMAND="touch $PMSourceFileDir/indicators/fin_reopen.done"') + "\n"
             + "\n".join([link("Start", "evt_WAIT_MONTH_CLOSED"), link("evt_WAIT_MONTH_CLOSED", "s_m_FIN_FACT_GL_BALANCE"),
                          link("s_m_FIN_FACT_GL_BALANCE", "tmr_SETTLE"), link("tmr_SETTLE", "cmd_TOUCH_REOPEN_DONE")])
             + "\n  </WORKFLOW>")

fin_gl = ('<FOLDER NAME="FIN_GL" GROUP="" DESCRIPTION="Month-end close for the synthetic retail company" OWNER="fin_etl_admin">\n'
          + "\n".join(g) + "\n" + m1 + "\n" + m2 + "\n" + m3 + "\n" + m4 + "\n" + m5 + "\n"
          + S_STAGE + "\n" + S_DIM + "\n" + S_FACT + "\n" + S_INTERCO + "\n" + S_TB + "\n"
          + wklt_stage + "\n" + wklt_coa + "\n" + wklt_dims + "\n" + wklt_facts + "\n"
          + wf_close + "\n" + wf_reopen + "\n</FOLDER>")

xml = ('<?xml version="1.0" encoding="UTF-8"?>\n'
       '<!DOCTYPE POWERMART SYSTEM "powrmart.dtd">\n'
       '<POWERMART CREATION_DATE="12/08/2026 09:00:00" REPOSITORY_VERSION="186.97">\n'
       '<REPOSITORY NAME="DEV_EDW_FIN" VERSION="186" CODEPAGE="UTF-8" DATABASETYPE="PowerCenter">\n'
       + shared_folder + "\n" + fin_gl + "\n</REPOSITORY>\n</POWERMART>\n")
with open(os.path.join(OUT, "wf_FIN_GL_MONTH_CLOSE.XML"), "w") as f:
    f.write(xml)

par = """[wf_FIN_GL_MONTH_CLOSE.WF:wf_FIN_GL_MONTH_CLOSE]
$$ERR_RATIO=0
$$CLOSE_PERIOD=202611

[wf_FIN_GL_MONTH_CLOSE.WF:wf_FIN_GL_MONTH_CLOSE.ST:s_m_FIN_STAGE_JOURNAL]
$$LAST_EXTRACT_DATE=2026-10-31
$DBConnection_EDW=DEV_EDW_SRC
$PMSourceFileDir=/Volumes/daphnedemos_catalog/mig_cx_infa_01/raw/src

[wf_FIN_GL_MONTH_CLOSE.WF:wf_FIN_GL_MONTH_CLOSE.ST:s_m_FIN_DIM_ACCOUNT_SCD2]
$$LOAD_DATE=2026-12-08
$$EXPIRE_DATE=2026-12-07

[wf_FIN_GL_REOPEN.WF:wf_FIN_GL_REOPEN.ST:s_m_FIN_FACT_GL_BALANCE]
$$ERR_RATIO=0
"""
with open(os.path.join(OUT, "wf_FIN_GL_MONTH_CLOSE.par"), "w") as f:
    f.write(par)
print("wrote", os.path.join(OUT, "wf_FIN_GL_MONTH_CLOSE.XML"), len(xml), "bytes")
