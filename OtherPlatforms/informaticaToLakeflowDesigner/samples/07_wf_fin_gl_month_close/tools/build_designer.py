#!/usr/bin/env python3
"""FIXED pass (see LEARNINGS.md). Converts the five PowerCenter mappings of wf_FIN_GL_MONTH_CLOSE into Lakeflow Designer specs + .designer.ipynb files.

Usage: build_designer.py <out_dir> [skill_gen_dir]
  out_dir/<mapping>.spec.json and out_dir/<mapping>.designer.ipynb

Baseline = the informatica-to-vdp SKILL.md rules and the skill's designer_gen.py (v2) as they are today.
Every design decision that the skill does not cover is recorded in the spec "readme" note.
"""
import json, os, sys

OUT = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "designer")
GEN = os.path.abspath(sys.argv[2]) if len(sys.argv) > 2 else os.path.expanduser(
    "~/Documents/vibe/geniecodeskills-alteryxmigration/OtherPlatforms/informaticaToLakeflowDesigner")
sys.path.insert(0, GEN)
import designer_gen  # noqa: E402  (read-only use of the skill's generator)
os.makedirs(OUT, exist_ok=True)

CAT, SCH = "daphnedemos_catalog", "mig_cx_infa_01"
VOL = "/Volumes/daphnedemos_catalog/mig_cx_infa_01/raw/src"
WM = "2026-10-31"          # $$LAST_EXTRACT_DATE default in the parameter file (run A)


# ----------------------------------------------------------------------------- node helpers (same shapes as sample 06)
def src(i, t, d=""):
    return {"id": i, "template": "source", "desc": d or f"SQ/source {t}", "config": {"table_source": {"tableName": f"{CAT}.{SCH}.{t}"}}}


def fsrc(i, path, fmt, d=""):
    return {"id": i, "template": "source", "desc": d, "config": {"file_source": {"path": path, "format": fmt}}}


def prep(i, d, actions, inp):
    return {"id": i, "template": "prepare", "desc": d, "inputs": [inp],
            "config": {"actions": [{"type": "formula", "id": f"a_{i}_{k}", "enabled": True, "target": t, "expression": e}
                                   for k, (t, e) in enumerate(actions)]}}


def flt(i, d, cond, inp):
    return {"id": i, "template": "filter", "desc": d, "inputs": [inp],
            "config": {"condition": cond, "condition_model": {"operator": "AND", "groups": [{"operator": "OR", "conditions": [{"type": "expression", "expression": cond}]}]}}}


def sel(i, d, cols, inp):
    inp = inp if isinstance(inp, dict) else inp
    return {"id": i, "template": "transform", "desc": d, "inputs": [inp],
            "config": {"mode": "select", "edits": [{"column": c} if isinstance(c, str) else {"column": c[0], "alias": c[1]} for c in cols]}}


def al(c, a):
    return (c, a)


def jn(i, d, jt, keys, l, r, cond="", right_alias=(), cross=False):
    edits = [{"column": c, "alias": a} for c, a in right_alias]
    return {"id": i, "template": "join", "desc": d, "inputs": [l, r],
            "config": {"join_type": "inner" if cross else jt, "match_case": True, "multi_table": False,
                       **({"cross_join": True} if cross else {}),
                       "conditions": [] if cross else [{"left_input": 0, "right_input": 1,
                                                        "join_keys": [{"left": a, "right": b} for a, b in keys], "join_conditions": cond}],
                       "columns": [{"edits": [], "ordered": []}, {"edits": edits, "ordered": []}]}}


def agg(i, d, groups, aggs, inp):
    return {"id": i, "template": "aggregate", "desc": d, "inputs": [inp],
            "config": {"group_bys": [{"expr": g, "type": "expr"} for g in groups],
                       "aggregations": [{"columnExpr": {"expr": e, "type": "expr"}, "fn": fn, "alias": a} for e, fn, a in aggs]}}


def cmb(i, d, inps):
    return {"id": i, "template": "combine", "desc": d, "inputs": inps, "config": {"operator": "UNION", "quantifier": "ALL", "union_by_name": True, "allow_missing_columns": False}}


def srt(i, d, keys, inp):
    return {"id": i, "template": "sort", "desc": d, "inputs": [inp],
            "config": {"sort_expressions": [{"columnExpr": {"expr": e, "type": "expr"}, "sortBy": "ASC"} for e in keys]}}


def sql(i, d, q, inps):
    return {"id": i, "template": "sql", "desc": d, "config": {"query": q}, "inputs": inps}


def out(i, d, t, inp, mode="overwrite", keys=None):
    c = {"output_type": "table", "catalog": CAT, "schema": SCH, "table_name": t, "write_mode": mode}
    if keys:
        c["merge_keys"] = keys
    return {"id": i, "template": "output", "desc": d, "config": c, "inputs": [inp]}


def env(i, d, code):
    return {"id": i, "template": "python", "desc": d, "config": {"code": code}, "inputs": []}


def udo_iban(i, d, inp):
    return {"id": i, "template": "inline_udo", "udo": "fin_iban_check", "desc": d, "inputs": [inp], "config": {"columns": "BANK_IBAN"}}


IBAN_UDO = '''def run(config, inputs, spark):
    """Informatica Java transformation JAVA_IBAN_CHECK: ISO 13616 mod-97 check of BANK_IBAN -> BANK_IBAN_VALID (Y/N).
    Empty / NULL IBAN -> N (no IBAN, e.g. US)."""
    from pyspark.sql import functions as F
    from pyspark.sql.types import StringType

    def _ok(s):
        if s is None or len(s.strip()) < 5:
            return "N"
        s = s.replace(" ", "")
        num = "".join(str(int(c, 36)) for c in s[4:] + s[:4])
        return "Y" if int(num) % 97 == 1 else "N"

    _ok_udf = F.udf(_ok, StringType())
    df = inputs["data"]
    return {"data": df.withColumn("bank_iban_valid", _ok_udf(F.col("bank_iban")))}
'''

LAST = "last_extract_date"


def spec_file(name, readme, nodes, inline_udos=None):
    s = {"name": name, "readme": readme, "nodes": nodes}
    if inline_udos:
        s["inline_udos"] = inline_udos
    return s


# ============================================================================ M1 m_FIN_STAGE_JOURNAL
ENV = env("env_config", "Parameter file $$LAST_EXTRACT_DATE (s_m_FIN_STAGE_JOURNAL) as a 1-row frame; job parameter overrides the file default",
          'try:\n'
          '    _wm = dbutils.widgets.get("last_extract_date")\n'
          'except Exception:\n'
          f'    _wm = "{WM}"\n'
          'result = spark.createDataFrame([(_wm,)], "last_extract_date string").selectExpr("CAST(last_extract_date AS DATE) AS last_extract_date")')

m1 = [
    ENV,
    fsrc("src_journal", f"{VOL}/gl_journal_2026120*.txt", "text",
         "SRC_GL_JOURNAL_FIXED (fixed width 98, indirect file list gl_journal_filelist.txt resolved to a glob)"),
    prep("exp_parse_journal", "EXP_PARSE_JOURNAL: fixed-width substrings, TRIM, LPAD account, UNASSIGNED cost centre, TO_DATE yyyymmdd", [
        ("company_code", "UPPER(TRIM(SUBSTRING(value, 1, 4)))"),
        ("account_code", "LPAD(TRIM(SUBSTRING(value, 5, 8)), 8, '0')"),
        ("cost_center", "CASE WHEN TRIM(SUBSTRING(value, 13, 6)) = '' THEN 'UNASSIGNED' ELSE TRIM(SUBSTRING(value, 13, 6)) END"),
        ("post_date", "TRY_TO_DATE(TRIM(SUBSTRING(value, 19, 8)), 'yyyyMMdd')"),
        ("currency_code", "UPPER(TRIM(SUBSTRING(value, 27, 3)))"),
        ("amount_txn", "TRY_CAST(TRIM(SUBSTRING(value, 30, 15)) AS DECIMAL(15,2))"),
        ("doc_no", "TRIM(SUBSTRING(value, 45, 10))"),
        ("description_txt", "TRIM(SUBSTRING(value, 55, 38))"),
        ("ledger_code", "TRIM(SUBSTRING(value, 93, 2))"),
        ("counterparty_code", "NULLIF(UPPER(TRIM(SUBSTRING(value, 95, 4))), '')"),
        ("fiscal_period", "DATE_FORMAT(TRY_TO_DATE(TRIM(SUBSTRING(value, 19, 8)), 'yyyyMMdd'), 'yyyyMM')"),
    ], "src_journal"),
    flt("flt_ledger_nonzero", "SQ filter LEDGER_CODE <> 'BU' AND AMOUNT_TXN <> 0", "ledger_code <> 'BU' AND amount_txn <> 0", "exp_parse_journal"),
    jn("jn_env", "Cross join the parameter frame (watermark)", "inner", [], "flt_ledger_nonzero", "env_config", cross=True),
    src("src_fx_exact", "src_fx_rates", "SRC_FX_RATES (lookup, exact date)"),
    jn("lkp_fx_exact", "LKP_FX_EXACT: rate on POST_DATE", "left", [("post_date", "rate_date"), ("currency_code", "currency")],
       "jn_env", "src_fx_exact"),
    prep("prep_prior_month", "prior month end + exact rate", [
        ("rate_exact", "rate_to_eur"),
        ("prior_month_end", "LAST_DAY(ADD_MONTHS(post_date, -1))")], "lkp_fx_exact"),
    src("src_fx_prior", "src_fx_rates", "SRC_FX_RATES (lookup, prior month end)"),
    jn("lkp_fx_prior", "LKP_FX_PRIOR_MONTH: rate on prior month end", "left",
       [("prior_month_end", "rate_date"), ("currency_code", "currency")], "prep_prior_month", "src_fx_prior",
       right_alias=[("rate_to_eur", "rate_prior"), ("rate_date", "rate_date_p"), ("currency", "currency_p")]),
    prep("exp_eur", "EXP_EUR: IIF(ISNULL(exact), prior, exact) and ROUND(amount * rate, 2)", [
        ("fx_rate_eur", "COALESCE(rate_exact, rate_prior)"),
        ("amount_eur", "ROUND(amount_txn * COALESCE(rate_exact, rate_prior), 2)")], "lkp_fx_prior"),
    flt("flt_posted", "RTR_JOURNAL group POSTED", "post_date IS NOT NULL AND post_date > last_extract_date AND amount_eur IS NOT NULL", "exp_eur"),
    flt("flt_review", "RTR_JOURNAL group REVIEW (overlapping)", "ABS(amount_txn) >= 250000", "exp_eur"),
    flt("flt_default_gate", "RTR_JOURNAL DEFAULT = no group matched", "(post_date IS NOT NULL AND post_date > last_extract_date AND amount_eur IS NOT NULL) OR ABS(amount_txn) >= 250000", "exp_eur"),
    prep("exp_reject_reason", "EXP_REJECT_REASON", [
        ("reject_reason", "CASE WHEN post_date IS NULL THEN 'BAD_DATE' WHEN post_date <= last_extract_date THEN 'BEFORE_WATERMARK' WHEN amount_eur IS NULL THEN 'NO_FX_RATE' ELSE 'UNROUTED' END")],
         {"node": "flt_default_gate", "output_port": "excluded_data"}),
    sel("sel_stg", "stg columns", ["company_code", "account_code", "cost_center", "post_date", "currency_code", "amount_txn",
                                   ("fx_rate_eur", "fx_rate_eur"), "amount_eur", "doc_no", "description_txt", "ledger_code",
                                   "counterparty_code", "fiscal_period"], "flt_posted"),
    out("out_stg", "STG_GL_JOURNAL_LINE", "stg_gl_journal_line", "sel_stg"),
    sel("sel_review", "GL_JOURNAL_REVIEW columns", ["company_code", "account_code", "post_date", "doc_no", "currency_code", "amount_txn"], "flt_review"),
    out("out_review", "GL_JOURNAL_REVIEW", "gl_journal_review", "sel_review"),
    sel("sel_err", "ERR_GL_JOURNAL_LINE columns", ["company_code", "account_code", "cost_center", "post_date", "currency_code", "amount_txn",
                                                   "fx_rate_eur", "amount_eur", "doc_no", "description_txt", "ledger_code",
                                                   "counterparty_code", "fiscal_period", "reject_reason"], "exp_reject_reason"),
    out("out_err", "ERR_GL_JOURNAL_LINE", "err_gl_journal_line", "sel_err"),
    # ---- budget pipeline (SQ with mapping override + session override, Normalizer over 12 columns)
    src("src_budget", "src_budget", "SRC_BUDGET_WIDE (SQ: mapping override FISCAL_YEAR = 2026; session override BUDGET_VERSION = 'BUD2026_V1')"),
    flt("flt_budget_v1", "Session SQL override: BUDGET_VERSION = 'BUD2026_V1' (wins over the mapping override)",
        "budget_version = 'BUD2026_V1' AND fiscal_year = 2026", "src_budget"),
    {"id": "nrm_budget", "template": "pivot", "desc": "NRM_BUDGET_PERIODS: Normalizer OCCURS 12 (AMT_P01..AMT_P12)", "inputs": ["flt_budget_v1"],
     "config": {"mode": "unpivot", "unpivot_columns": [{"expr": f"amt_p{p:02d}"} for p in range(1, 13)],
                "key_column_name": "period_col", "value_column_name": "budget_amount"}},
    prep("exp_budget", "EXP_BUDGET_KEYS: period number, fiscal period, account key", [
        ("period_no", "CAST(SUBSTRING(period_col, 6, 2) AS INT)"),
        ("fiscal_period", "CONCAT(CAST(fiscal_year AS STRING), SUBSTRING(period_col, 6, 2))"),
        ("company_code", "UPPER(TRIM(company_code))"),
        ("account_code", "LPAD(TRIM(account_code), 8, '0')"),
        ("cost_center", "TRIM(cost_center)")], "nrm_budget"),
    sel("sel_budget", "STG_BUDGET_LINE columns", ["budget_version", "fiscal_year", "company_code", "account_code", "cost_center",
                                                  "period_no", "fiscal_period", "budget_amount"], "exp_budget"),
    out("out_budget", "STG_BUDGET_LINE", "stg_budget_line", "sel_budget"),
]
M1 = spec_file("m_FIN_STAGE_JOURNAL",
               "## m_FIN_STAGE_JOURNAL (s_m_FIN_STAGE_JOURNAL, wklt_STAGE)\nFixed-width journal (3 daily files via indirect list), "
               "two FX lookups with prior-month fallback, router (POSTED / REVIEW overlapping, DEFAULT -> err), budget Normalizer, "
               "session SQL override on the budget source, $$LAST_EXTRACT_DATE watermark.", m1)

# ============================================================================ M2 m_FIN_DIM_ACCOUNT_SCD2
m2 = [
    src("src_coa", "src_coa_snapshot", "SQ_COA_SNAPSHOT (shortcut FIN_SHARED)"),
    prep("exp_coa_normalize", "EXP_COA_NORMALIZE + reusable EXP_ACCT_KEY", [
        ("account_code", "LPAD(TRIM(acct_code), 8, '0')"),
        ("account_name", "TRIM(acct_name)"),
        ("parent_account_code", "NULLIF(TRIM(parent_acct_code), '')"),
        ("account_type", "UPPER(TRIM(acct_type))"),
        ("status", "UPPER(TRIM(status))")], "src_coa"),
    src("src_coa_parent", "src_coa_snapshot", "SRC_COA_PARENT_SELF (self-join, second instance)"),
    prep("exp_parent_key", "parent key and description from the second instance", [
        ("parent_key", "LPAD(TRIM(acct_code), 8, '0')"),
        ("parent_name_src", "TRIM(acct_name)")], "src_coa_parent"),
    sel("sel_parent", "parent side columns", ["parent_key", "parent_name_src"], "exp_parent_key"),
    jn("jnr_self_parent", "JNR_SELF_PARENT: detail outer, parent description", "left",
       [("parent_account_code", "parent_key")], "exp_coa_normalize", "sel_parent"),
    prep("exp_row_hash", "EXP_ROW_HASH: MD5 change detection over tracked attributes", [
        ("parent_account_name", "parent_name_src"),
        ("row_hash", "MD5(CONCAT(COALESCE(account_name, ''), '|', COALESCE(parent_account_code, ''), '|', COALESCE(account_type, ''), '|', COALESCE(parent_name_src, '')))")],
        "jnr_self_parent"),
    flt("flt_active", "Active snapshot rows", "status = 'ACTIVE'", "exp_row_hash"),
    src("src_dim_current", "dim_account", "LKP_DIM_ACCOUNT_CURRENT source (current rows)"),
    flt("flt_dim_current", "CURRENT_FLAG = 'Y'", "current_flag = 'Y'", "src_dim_current"),
    jn("jn_full_coa", "UPD_STRATEGY_ACCOUNT via full outer join: both = compare, left only = NEW, right only = DD_DELETE", "full",
       [("account_code", "account_code")], "flt_active", "flt_dim_current",
       right_alias=[("account_sk", "dim_sk"), ("account_code", "dim_code"), ("account_name", "dim_name"),
                    ("parent_account_code", "dim_parent"), ("parent_account_name", "dim_parent_name"),
                    ("account_type", "dim_type"), ("valid_from", "dim_valid_from"), ("valid_to", "dim_valid_to"),
                    ("current_flag", "dim_flag"), ("row_hash", "dim_hash")]),
    flt("flt_changed", "DD_UPDATE: both sides, hash differs", "dim_hash IS NOT NULL AND row_hash <> dim_hash", "jn_full_coa"),
    flt("flt_unchanged", "no change, keep current row", "dim_hash IS NOT NULL AND row_hash = dim_hash", "jn_full_coa"),
    sel("sel_unchanged", "keep the current dimension row", [("dim_sk", "account_sk"), ("dim_code", "account_code"), ("dim_name", "account_name"),
                                                            ("dim_parent", "parent_account_code"), ("dim_parent_name", "parent_account_name"),
                                                            ("dim_type", "account_type"), ("dim_valid_from", "valid_from"),
                                                            ("dim_valid_to", "valid_to"), ("dim_flag", "current_flag"), ("dim_hash", "row_hash")], "flt_unchanged"),
    sel("sel_expired", "DD_UPDATE expire side: old version", [("dim_sk", "account_sk"), ("dim_code", "account_code"), ("dim_name", "account_name"),
                                                              ("dim_parent", "parent_account_code"), ("dim_parent_name", "parent_account_name"),
                                                              ("dim_type", "account_type"), ("dim_valid_from", "valid_from"),
                                                              ("dim_hash", "row_hash")], "flt_changed"),
    prep("prep_expired", "valid_to = load date - 1, current_flag = N", [
        ("valid_to", "DATE'2026-12-07'"), ("current_flag", "'N'")], "sel_expired"),
    flt("flt_new_keys", "DD_INSERT: no current row", "dim_hash IS NULL", "jn_full_coa"),
    sel("sel_new_versions_changed", "new version of changed accounts", [("account_code", "account_code"), ("account_name", "account_name"),
                                                                       ("parent_account_code", "parent_account_code"), ("parent_account_name", "parent_account_name"),
                                                                       ("account_type", "account_type"), ("row_hash", "row_hash")], "flt_changed"),
    sel("sel_new_keys", "new accounts", [("account_code", "account_code"), ("account_name", "account_name"),
                                         ("parent_account_code", "parent_account_code"), ("parent_account_name", "parent_account_name"),
                                         ("account_type", "account_type"), ("row_hash", "row_hash")], "flt_new_keys"),
    cmb("cmb_insert_path", "Insert path: new accounts + new versions of changed accounts", ["sel_new_keys", "sel_new_versions_changed"]),
    sql("seq_account_sk", "Sequence Generator on the insert path only: MAX(sk) + ROW_NUMBER over account_code; valid_from = load date",
        f"""SELECT (SELECT COALESCE(MAX(account_sk), 1000) FROM {CAT}.{SCH}.dim_account)
                 + ROW_NUMBER() OVER (ORDER BY account_code) AS account_sk,
               account_code, account_name, parent_account_code, parent_account_name, account_type,
               DATE'2026-12-08' AS valid_from, DATE'9999-12-31' AS valid_to, 'Y' AS current_flag, row_hash
          FROM cmb_insert_path""", ["cmb_insert_path"]),
    src("src_dim_history", "dim_account", "dim_account history rows (current_flag = N)"),
    flt("flt_history", "history rows kept as they are", "current_flag = 'N'", "src_dim_history"),
    cmb("cmb_final_state", "Final-state rebuild: history + unchanged + expired + new versions (REMOVED = DD_DELETE is not in the union)",
        ["flt_history", "sel_unchanged", "prep_expired", "seq_account_sk"]),
    out("out_dim_account", "DIM_ACCOUNT (overwrite = final state)", "dim_account", "cmb_final_state"),
]
M2 = spec_file("m_FIN_DIM_ACCOUNT_SCD2",
               "## m_FIN_DIM_ACCOUNT_SCD2 (s_m_FIN_DIM_ACCOUNT_SCD2, nested worklet wklt_COA inside wklt_DIMS)\n"
               "SCD2 with MD5 change detection, self-join for parent description, DD_INSERT / DD_UPDATE (expire) / DD_DELETE. "
               "Designer has no row-level update strategy: final-state rebuild, DD_DELETE = removed rows not in the union.", m2)

# ============================================================================ M3 m_FIN_FACT_GL_BALANCE (reusable session)
m3 = [
    src("src_stg_journal", "stg_gl_journal_line", "SQ_STG_JOURNAL (mapping: no filter; session override: COST_CENTER <> 'UNASSIGNED')"),
    flt("flt_session_override", "Session SQL override COST_CENTER <> 'UNASSIGNED'", "cost_center <> 'UNASSIGNED'", "src_stg_journal"),
    src("src_company", "dim_company", "LKP_COMPANY_MASTER source"),
    jn("lkp_company", "LKP_COMPANY_MASTER (Report Error on multiple match: dim_company is unique, see validation)", "left",
       [("company_code", "company_code")], "flt_session_override", "src_company",
       right_alias=[("company_code", "cmp_code"), ("company_name", "company_name"), ("local_ccy", "local_ccy"), ("bank_iban", "bank_iban")]),
    src("src_dim_current_type", "dim_account", "LKP_ACCOUNT_TYPE source (current rows)"),
    flt("flt_dim_type_current", "CURRENT_FLAG = 'Y'", "current_flag = 'Y'", "src_dim_current_type"),
    jn("lkp_account_type", "LKP_ACCOUNT_TYPE (account key)", "left", [("account_code", "account_code")], "lkp_company", "flt_dim_type_current",
       right_alias=[("account_code", "acct_code_c"), ("account_type", "acct_type_c")]),
    prep("exp_group_code", "group code for the fallback lookup", [("group_code", "CONCAT(SUBSTRING(account_code, 1, 2), '000000')")], "lkp_account_type"),
    src("src_dim_group", "dim_account", "LKP_GROUP_TYPE_FALLBACK source (current)"),
    flt("flt_dim_group_current", "CURRENT_FLAG = 'Y'", "current_flag = 'Y'", "src_dim_group"),
    jn("lkp_group_type", "LKP_GROUP_TYPE_FALLBACK (group level, used when the account is gone from the current dimension)", "left",
       [("group_code", "account_code")], "exp_group_code", "flt_dim_group_current",
       right_alias=[("account_code", "grp_code_c"), ("account_type", "grp_type_c")]),
    prep("exp_account_type", "EXP_ACCOUNT_TYPE_FALLBACK: exact -> group -> UNKNOWN", [
        ("account_type", "COALESCE(acct_type_c, grp_type_c, 'UNKNOWN')")], "lkp_group_type"),
    # ---- mapplet MPLT_FX_TRIANGULATE (nested MPLT_FX_TO_EUR flattened: mplt_fx_to_eur_* prefix)
    src("src_fx_usd_exact", "src_fx_rates", "MPLT_FX_TO_EUR (nested) rate source"),
    flt("mplt_fx_to_eur_usd", "mplt_fx_to_eur_usd: currency = USD", "currency = 'USD'", "src_fx_usd_exact"),
    jn("mplt_fx_exact_join", "mplt_fx_to_eur: rate on POST_DATE", "left", [("post_date", "rate_date")], "exp_account_type", "mplt_fx_to_eur_usd",
       right_alias=[("rate_date", "rate_date_u"), ("currency", "currency_u"), ("rate_to_eur", "rate_usd_exact")]),
    prep("mplt_prior_month", "mplt_fx_to_eur: prior month end fallback key", [("prior_month_end", "LAST_DAY(ADD_MONTHS(post_date, -1))")], "mplt_fx_exact_join"),
    src("src_fx_usd_prior", "src_fx_rates", "MPLT_FX_TO_EUR (nested) prior-month source"),
    flt("mplt_fx_to_eur_usd_p", "currency = USD", "currency = 'USD'", "src_fx_usd_prior"),
    jn("mplt_fx_prior_join", "mplt_fx_to_eur: prior month end", "left", [("prior_month_end", "rate_date")], "mplt_prior_month", "mplt_fx_to_eur_usd_p",
       right_alias=[("rate_date", "rate_date_up"), ("currency", "currency_up"), ("rate_to_eur", "rate_usd_prior")]),
    prep("mplt_triangulate", "MPLT_FX_TRIANGULATE: amount_grp = ROUND(amount_eur / rate(USD->EUR), 2)", [
        ("rate_usd_eur", "COALESCE(rate_usd_exact, rate_usd_prior)"),
        ("amount_grp", "ROUND(amount_eur / COALESCE(rate_usd_exact, rate_usd_prior), 2)")], "mplt_fx_prior_join"),
    srt("srt_balance_keys", "SRT_BALANCE_KEYS: sorted input (company, account, period, doc, cost centre)",
        ["company_code", "account_code", "fiscal_period", "doc_no", "cost_center"], "mplt_triangulate"),
    agg("agg_balance_period", "AGG_BALANCE_PERIOD: sorted, SUM + pass-through last row (max doc_no, cost_center)",
        ["company_code", "company_name", "account_code", "account_type", "fiscal_period"],
        [("amount_grp", "SUM", "period_amount_usd"), ("doc_no", "COUNT", "doc_count"),
         ("named_struct('doc_no', doc_no, 'cc', cost_center)", "MAX", "last_row")], "srt_balance_keys"),
    prep("exp_last_row", "pass-through port = last row of the group", [("cost_center_last", "last_row.cc")], "agg_balance_period"),
    sql("exp_ytd_running", "EXP_YTD_RUNNING: running YTD per company+account+year (variable ports in Informatica, window in Designer)",
        """SELECT company_code, company_name, account_code, account_type, fiscal_period, cost_center_last, doc_count, period_amount_usd,
                  ROUND(SUM(period_amount_usd) OVER (PARTITION BY company_code, account_code, SUBSTRING(fiscal_period, 1, 4)
                                                     ORDER BY fiscal_period ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW), 2) AS ytd_amount_usd
             FROM exp_last_row""", ["exp_last_row"]),
    flt("rtr_main", "RTR_FACT_BALANCE group MAIN", "account_type <> 'UNKNOWN'", "exp_ytd_running"),
    flt("rtr_watch", "RTR_FACT_BALANCE group WATCH (overlapping)", "ABS(ytd_amount_usd) >= 500000", "exp_ytd_running"),
    flt("rtr_default_gate", "RTR_FACT_BALANCE DEFAULT", "account_type <> 'UNKNOWN' OR ABS(ytd_amount_usd) >= 500000", "exp_ytd_running"),
    sel("sel_fact", "FACT_GL_BALANCE columns", ["company_code", "company_name", "account_code", "account_type", "fiscal_period",
                                                "cost_center_last", "doc_count", "period_amount_usd", "ytd_amount_usd"], "rtr_main"),
    out("out_fact", "FACT_GL_BALANCE", "fact_gl_balance", "sel_fact"),
    sel("sel_watch", "GL_BALANCE_WATCH columns", ["company_code", "company_name", "account_code", "account_type", "fiscal_period",
                                                  "cost_center_last", "doc_count", "period_amount_usd", "ytd_amount_usd"], "rtr_watch"),
    out("out_watch", "GL_BALANCE_WATCH", "gl_balance_watch", "sel_watch"),
    sel("sel_rej", "REJ_GL_BALANCE columns", ["company_code", "company_name", "account_code", "account_type", "fiscal_period",
                                              "cost_center_last", "doc_count", "period_amount_usd", "ytd_amount_usd"],
        {"node": "rtr_default_gate", "output_port": "excluded_data"}),
    out("out_rej", "REJ_GL_BALANCE", "rej_gl_balance", "sel_rej"),
]
M3 = spec_file("m_FIN_FACT_GL_BALANCE",
               "## m_FIN_FACT_GL_BALANCE (REUSABLE session: wklt_FACTS of wf_FIN_GL_MONTH_CLOSE and wf_FIN_GL_REOPEN)\n"
               "Lookups (company Report Error, account type with group fallback), mapplet MPLT_FX_TRIANGULATE (nested MPLT_FX_TO_EUR, flattened), "
               "sorted Aggregator with pass-through, running YTD, overlapping Router with DEFAULT reject.", m3)

# ============================================================================ M4 m_FIN_INTERCO_ELIM
m4 = [
    src("src_ic_recv", "stg_gl_journal_line", "SQ_IC_RECEIVABLE (self-join instance 1)"),
    flt("flt_ic_recv", "account 19900100 with counterparty", "account_code = '19900100' AND counterparty_code IS NOT NULL", "src_ic_recv"),
    src("src_ic_pay", "stg_gl_journal_line", "SQ_IC_PAYABLE (self-join instance 2)"),
    flt("flt_ic_pay", "account 29900100 with counterparty", "account_code = '29900100' AND counterparty_code IS NOT NULL", "src_ic_pay"),
    jn("jnr_ic_match", "JNR_IC_MATCH: doc, mirrored company pair, amounts sum to zero", "inner",
       [("doc_no", "doc_no"), ("company_code", "counterparty_code"), ("counterparty_code", "company_code")],
       "flt_ic_recv", "flt_ic_pay", cond="t0.amount_eur + t1.amount_eur = 0"),
    sel("sel_ic_pairs", "elimination pairs", [("doc_no", "doc_no"), ("company_code", "company_a"), ("counterparty_code", "company_b"),
                                              ("amount_eur", "amount_elim")], "jnr_ic_match"),
    prep("prep_ic_pairs", "account and source flag", [("account_recv", "'19900100'"), ("source_flag", "'AUTO'")], "sel_ic_pairs"),
    jn("jnr_ic_anti", "INTERCO_UNMATCHED: Normal join has no unmatched port -> LEFT join on the same keys, keep rows with no right match", "left",
       [("doc_no", "doc_no"), ("company_code", "counterparty_code"), ("counterparty_code", "company_code")],
       "flt_ic_recv", "flt_ic_pay", cond="t0.amount_eur + t1.amount_eur = 0"),
    flt("flt_ic_unmatched", "anti-join: no right-side match", "right_doc_no IS NULL", "jnr_ic_anti"),
    sel("sel_unmatched", "INTERCO_UNMATCHED", [("doc_no", "doc_no"), ("company_code", "company_code"),
                                               ("counterparty_code", "counterparty_code"),
                                               ("amount_eur", "amount_eur"), ("fiscal_period", "fiscal_period")], "flt_ic_unmatched"),
    out("out_unmatched", "INTERCO_UNMATCHED", "interco_unmatched", "sel_unmatched"),
    src("src_interco_manual", "src_interco_manual", "Manual intercompany adjustments (second input of UNN_IC_ELIM)"),
    prep("prep_manual", "manual adjustments to the elimination shape", [
        ("doc_no", "adj_doc_no"), ("company_a", "company_code"), ("company_b", "counterparty_code"),
        ("account_recv", "'19900100'"), ("amount_elim", "amount_eur"), ("source_flag", "'MANUAL'")], "src_interco_manual"),
    sel("sel_manual", "union shape", ["doc_no", "company_a", "company_b", "account_recv", "amount_elim", "source_flag"], "prep_manual"),
    sel("sel_auto", "union shape", ["doc_no", "company_a", "company_b", "account_recv", "amount_elim", "source_flag"], "prep_ic_pairs"),
    cmb("unn_ic_elim", "UNN_IC_ELIM: AUTO_MATCH + MANUAL_ADJ", ["sel_auto", "sel_manual"]),
    out("out_interco", "FACT_INTERCO_ELIM", "fact_interco_elim", "unn_ic_elim"),
]
M4 = spec_file("m_FIN_INTERCO_ELIM",
               "## m_FIN_INTERCO_ELIM (s_m_FIN_INTERCO_ELIM)\nSelf-join of STG_GL_JOURNAL_LINE (two instances), inner join on doc + mirrored companies, "
               "union with manual adjustments.\n\nTRANSACTION_CONTROL (commit per company code, TC_COMMIT_PER_COMPANY): NOT converted. Delta writes are atomic per "
               "operator; the output is one overwrite. Semantic difference: a mid-run failure leaves no partial company commits.", m4)

# ============================================================================ M5 m_FIN_TB_VARIANCE
m5 = [
    src("src_fact", "fact_gl_balance", "FACT_GL_BALANCE (after m_FIN_FACT_GL_BALANCE)"),
    agg("agg_actual", "AGG_ACTUAL_PERIOD", ["company_code", "account_code", "account_type", "fiscal_period"],
        [("period_amount_usd", "SUM", "actual_usd")], "src_fact"),
    src("src_budget", "stg_budget_line", "STG_BUDGET_LINE"),
    agg("agg_budget", "AGG_BUDGET_PERIOD", ["company_code", "account_code", "fiscal_period"],
        [("budget_amount", "SUM", "budget_usd")], "src_budget"),
    jn("jnr_actual_budget", "JNR_ACTUAL_BUDGET: full outer join", "full",
       [("company_code", "company_code"), ("account_code", "account_code"), ("fiscal_period", "fiscal_period")],
       "agg_actual", "agg_budget",
       right_alias=[("company_code", "b_company_code"), ("account_code", "b_account_code"), ("fiscal_period", "b_fiscal_period")]),
    prep("exp_variance", "EXP_VARIANCE_STATUS: keys coalesced (full join), COALESCE for variance, DECODE(TRUE) as CASE", [
        ("company_code", "COALESCE(company_code, b_company_code)"),
        ("account_code", "COALESCE(account_code, b_account_code)"),
        ("fiscal_period", "COALESCE(fiscal_period, b_fiscal_period)"),
        ("account_type", "COALESCE(account_type, 'UNKNOWN')"),
        ("variance_usd", "COALESCE(actual_usd, 0) - COALESCE(budget_usd, 0)"),
        ("variance_status", "CASE WHEN budget_usd IS NULL THEN 'NO_BUDGET' WHEN ABS(COALESCE(actual_usd, 0) - COALESCE(budget_usd, 0)) < 1000 THEN 'ON_PLAN' WHEN COALESCE(actual_usd, 0) - COALESCE(budget_usd, 0) > 0 THEN 'OVER' ELSE 'UNDER' END")],
         "jnr_actual_budget"),
    src("src_dim_company", "dim_company", "DIM_COMPANY_SRC (bank IBAN for the Java check)"),
    jn("jn_company_iban", "bank IBAN per company", "left", [("company_code", "company_code")], "exp_variance", "src_dim_company",
       right_alias=[("company_code", "cmp_code"), ("company_name", "cmp_name"), ("local_ccy", "cmp_ccy"), ("bank_iban", "bank_iban")]),
    udo_iban("java_iban_check", "JAVA_IBAN_CHECK (Java transformation -> inline custom operator)", "jn_company_iban"),
    sql("rnk_variance", "RNK_VARIANCE: RANK ties share an index; ROW_NUMBER for the top-3 cut",
        """SELECT company_code, account_code, account_type, fiscal_period, actual_usd, budget_usd, variance_usd, variance_status,
                  bank_iban_valid,
                  RANK() OVER (PARTITION BY company_code ORDER BY variance_usd DESC) AS rank_index,
                  ROW_NUMBER() OVER (PARTITION BY company_code ORDER BY variance_usd DESC, account_code, fiscal_period) AS rn
             FROM java_iban_check""", ["java_iban_check"]),
    flt("flt_top3", "Rank Top 3 per company", "rn <= 3", "rnk_variance"),
    sel("sel_top", "TOP_VARIANCE_RANK columns", ["company_code", "account_code", "account_type", "fiscal_period", "actual_usd", "budget_usd",
                                                 "variance_usd", "variance_status", "bank_iban_valid", "rank_index"], "flt_top3"),
    out("out_top", "TOP_VARIANCE_RANK", "top_variance_rank", "sel_top"),
    sel("sel_tb", "TRIAL_BALANCE_VARIANCE columns", ["company_code", "account_code", "account_type", "fiscal_period", "actual_usd", "budget_usd",
                                                     "variance_usd", "variance_status", "bank_iban_valid", "rank_index"], "rnk_variance"),
    out("out_tb", "TRIAL_BALANCE_VARIANCE", "trial_balance_variance", "sel_tb"),
    sql("sql_tb_company_check", "SQL transformation SQL_TB_COMPANY_CHECK",
        """SELECT company_code, ROUND(SUM(COALESCE(actual_usd, 0)), 2) AS sum_actual_usd,
                  CASE WHEN ABS(ROUND(SUM(COALESCE(actual_usd, 0)), 2)) < 0.01 THEN 'BALANCED' ELSE 'OUT_OF_BALANCE' END AS balance_check
             FROM rnk_variance GROUP BY company_code""", ["rnk_variance"]),
    out("out_tb_check", "TB_COMPANY_CHECK", "tb_company_check", "sql_tb_company_check"),
]
M5 = spec_file("m_FIN_TB_VARIANCE",
               "## m_FIN_TB_VARIANCE (s_m_FIN_TB_VARIANCE)\nActual vs budget full outer join, DECODE(TRUE) status, Rank top 3 with ties, "
               "Java transformation (IBAN mod-97) as an inline custom operator, SQL transformation for the company balance check.",
               m5, inline_udos={"fin_iban_check": {"description": "Java transformation JAVA_IBAN_CHECK: ISO 13616 mod-97 check",
                                                   "properties": {"columns": {"type": "string", "title": "Columns", "default": "BANK_IBAN"}},
                                                   "code": IBAN_UDO}})

SPECS = {"m_FIN_STAGE_JOURNAL": M1, "m_FIN_DIM_ACCOUNT_SCD2": M2, "m_FIN_FACT_GL_BALANCE": M3,
         "m_FIN_INTERCO_ELIM": M4, "m_FIN_TB_VARIANCE": M5}

for name, spec in SPECS.items():
    json.dump(spec, open(os.path.join(OUT, name + ".spec.json"), "w"), indent=1)
    nb = designer_gen.build(spec)
    json.dump(nb, open(os.path.join(OUT, name + ".designer.ipynb"), "w"), indent=1, ensure_ascii=False)
    print(f"{name:26s} {len(spec['nodes']):3d} nodes")
