#!/usr/bin/env python3
"""Builds the Designer specs (designer/*.spec.json or baseline/*.spec.json) for the IDMC loyalty test.

usage: build_specs.py baseline|fixed <out_dir>
  baseline: the Informatica skill applied strictly as written (Step 2 table, Step 3 expressions, Step 8 job rules),
            nothing from the learnings. Where the skill has no entry the node is a sql / python fallback or MANUAL.
  fixed:    the same graph with the learnings applied (see LEARNINGS.md, L-numbers in comments).
Then designer_gen.py (copied, unpatched, for baseline; patched copy for fixed when needed) builds the notebooks.
"""
import json, os, sys

MODE, OUT = sys.argv[1], sys.argv[2]
FIXED = MODE == "fixed"
S = "daphnedemos_catalog.mig_cx_infa_03"
AS_OF = "2026-12-07"
RC_NAME = "daphnedemos_catalog.mig_cx_infa_03.lo_run_control"


def FQ(t):
    return f"{S}.{t}"


RC = FQ("lo_run_control")


# ---------------------------------------------------------------- node helpers (sample 06 config shapes)
def src(i, table, desc=""):
    return {"id": i, "template": "source", "desc": desc or table, "config": {"table_source": {"tableName": FQ(table)}}}


def pre(i, inp, actions, desc=""):
    acts = [{"type": "formula", "id": f"{i}_{k}", "enabled": True, "target": t, "expression": e} for k, (t, e) in enumerate(actions)]
    return {"id": i, "template": "prepare", "desc": desc, "inputs": [inp], "config": {"actions": acts}}


def flt(i, inp, cond, desc=""):
    return {"id": i, "template": "filter", "desc": desc, "inputs": [inp],
            "config": {"condition": cond, "condition_model": {"operator": "AND", "groups": [{"operator": "OR", "conditions": [{"type": "expression", "expression": cond}]}]}}}


def jn(i, left, right, jtype, keys, cond="", desc="", right_port="data"):
    lin = left if isinstance(left, str) else left
    rin = right if isinstance(right, str) else right
    return {"id": i, "template": "join", "desc": desc, "inputs": [lin, rin],
            "config": {"join_type": jtype, "match_case": True, "multi_table": False,
                       "conditions": [{"left_input": 0, "right_input": 1, "join_keys": [{"left": a, "right": b} for a, b in keys], "join_conditions": cond}],
                       "columns": [{"edits": [], "ordered": []}, {"edits": [], "ordered": []}]}}


def sel(i, inp, cols, desc=""):
    """Select (transform 3.0.0): keep these columns in this order. cols = list of names or (name, alias)."""
    edits = [{"column": c, "alias": a} if isinstance(c, tuple) and False else ({"column": c[0], "alias": c[1]} if isinstance(c, tuple) else {"column": c}) for c in cols]
    return {"id": i, "template": "transform", "desc": desc, "inputs": [inp], "config": {"mode": "select", "edits": edits}}


def uniq(i, inp, keys, sorts, desc=""):
    return {"id": i, "template": "unique", "desc": desc, "inputs": [inp],
            "config": {"unique_by_all_columns": False, "columns": keys,
                       "sort_expressions": [{"columnExpr": {"expr": e, "type": "expr"}, "sortBy": d} for e, d in sorts]}}


def agg(i, inp, groups, aggs, desc=""):
    return {"id": i, "template": "aggregate", "desc": desc, "inputs": [inp],
            "config": {"group_bys": [{"expr": g, "type": "expr"} for g in groups],
                       "aggregations": [{"columnExpr": {"expr": e, "type": "expr"}, "fn": fn, "alias": al} for e, fn, al in aggs]}}


def comb(i, inputs, desc=""):
    return {"id": i, "template": "combine", "desc": desc, "inputs": inputs,
            "config": {"operator": "UNION", "quantifier": "ALL", "union_by_name": True, "allow_missing_columns": False}}


def sqln(i, inputs, query, desc=""):
    return {"id": i, "template": "sql", "desc": desc, "inputs": inputs, "config": {"query": query}}


def pyn(i, code, desc=""):
    return {"id": i, "template": "python", "desc": desc, "inputs": [], "config": {"code": code}}


def out(i, inp, table, mode="overwrite", keys=None, desc=""):
    c = {"output_type": "table", "catalog": "daphnedemos_catalog", "schema": "mig_cx_infa_03", "table_name": table, "write_mode": mode}
    if mode == "merge":
        c["merge_keys"] = keys
    return {"id": i, "template": "output", "desc": desc, "inputs": [inp], "config": c}


# INITCAP as documented in the skill (Step 3, Spark-side expression: a new word after any non-alphanumeric character)
def INITCAP(x):
    return (f"concat_ws('', transform(sequence(1, length({x})), i -> CASE WHEN i = 1 OR NOT substr({x}, i-1, 1) RLIKE '[\\\\p{{L}}\\\\p{{N}}]' "
            f"THEN upper(substr({x}, i, 1)) ELSE lower(substr({x}, i, 1)) END))")


# ---------------------------------------------------------------- M1 m_LO_EVENTS_FLATTEN (3 targets, append)
def m1():
    n = [
        {"id": "env_config", "template": "python", "desc": "$$LastRunTime in-out parameter (lo_watermark row); SetMaxVariable is MANUAL in baseline",
         "config": {"code": f'result = spark.table("{FQ("lo_watermark")}").filter("process_name = \'LO_EVENTS_FLATTEN\'").select("last_run_ts")'}},
        {"id": "hp_line", "template": "sql", "desc": "Hierarchy Parser: member -> transactions -> line_items (no Designer equivalent in the skill: sql)",
         "inputs": ["env_config"],
         "config": {"query": f"SELECT t.txn_id, t.txn_ts AS txn_ts_txt, t.status, t.store_id, t.device, m.member_id, li.line_no, li.sku, li.category, "
                             f"li.qty, li.unit_price, li.discount_amt, li.is_refund, env_config.last_run_ts AS wm_ts "
                             f"FROM {FQ('src_loyalty_events')} m CROSS JOIN env_config LATERAL VIEW explode(m.transactions) x AS t LATERAL VIEW explode(t.line_items) y AS li"}},
        pre("exp_line", "hp_line", [
            ("member_id", "UPPER(TRIM(member_id))"), ("txn_status", "UPPER(TRIM(status))"), ("store_id", "UPPER(TRIM(store_id))"),
            ("txn_ts", "CAST(TRY_TO_TIMESTAMP(txn_ts_txt, 'yyyy-MM-dd HH:mm:ss') AS TIMESTAMP)"),
            ("category", "CASE WHEN LENGTH(TRIM(category)) = 0 OR category IS NULL THEN 'UNKNOWN' ELSE UPPER(TRIM(category)) END"),
            ("is_refund", "CASE WHEN is_refund = 'Y' THEN 'Y' ELSE 'N' END"),
            ("net_amount", "ROUND(qty * unit_price - COALESCE(discount_amt, 0), 2)" if not FIXED else
             "CAST(ROUND(CAST(qty AS DECIMAL(12,0)) * CAST(unit_price AS DECIMAL(12,2)) - CAST(COALESCE(discount_amt, 0) AS DECIMAL(12,2)), 2) AS DECIMAL(12,2))"),
            ("unit_price", "CAST(unit_price AS DECIMAL(12,2))" if FIXED else "unit_price"),
            ("discount_amt", "CAST(discount_amt AS DECIMAL(12,2))" if FIXED else "discount_amt"),
            ("device_os", "NULLIF(get_json_object(device, '$.os'), '')"), ("device_app_ver", "NULLIF(get_json_object(device, '$.app_ver'), '')"),
        ], "EXP_LINE + Structure Parser on device (get_json_object; malformed JSON -> NULL)"),
        flt("fil_txn_line", "exp_line",
            "txn_ts IS NOT NULL AND txn_ts > wm_ts AND (txn_status = 'POSTED' OR txn_status = 'REVERSED') AND qty IS NOT NULL AND qty > 0 AND unit_price IS NOT NULL",
            "FIL_TXN_INCR + FIL_LINE_VALID (advanced condition)"),
        sel("tgt_line", "fil_txn_line", ["txn_id", "line_no", "member_id", "txn_ts", "store_id", ("txn_status", "txn_status"), "sku", "category", "qty",
                                          "unit_price", "discount_amt", "net_amount", "is_refund", "device_os", "device_app_ver"], "tgt_map to lo_stg_txn_line"),
        out("out_line", "tgt_line", "lo_stg_txn_line", "append", desc="TGT_lo_stg_txn_line (Insert)"),
        sqln("hp_rd", [], f"SELECT rd.redeem_id, t.txn_id, m.member_id, t.txn_ts AS txn_ts_txt, t.status, rd.redeem_ts AS redeem_ts_txt, rd.reward_code, rd.points_used, "
                          f"env_config.last_run_ts AS wm_ts FROM {FQ('src_loyalty_events')} m CROSS JOIN env_config LATERAL VIEW explode(m.transactions) x AS t "
                          f"LATERAL VIEW explode(t.redemptions) y AS rd", "Hierarchy Parser: redeemed rewards"),
        pre("exp_rd", "hp_rd", [("member_id", "UPPER(TRIM(member_id))"), ("txn_status", "UPPER(TRIM(status))"),
                                ("txn_ts", "CAST(TRY_TO_TIMESTAMP(txn_ts_txt, 'yyyy-MM-dd HH:mm:ss') AS TIMESTAMP)"),
                                ("redeem_ts", "CAST(TRY_TO_TIMESTAMP(redeem_ts_txt, 'yyyy-MM-dd HH:mm:ss') AS TIMESTAMP)"),
                                ("reward_code", "UPPER(TRIM(reward_code))")]),
        flt("fil_rd", "exp_rd", "txn_ts IS NOT NULL AND txn_ts > wm_ts AND (txn_status = 'POSTED' OR txn_status = 'REVERSED') AND points_used > 0"),
        sel("tgt_rd", "fil_rd", ["redeem_id", "txn_id", "member_id", "redeem_ts", "reward_code", "points_used"]),
        out("out_rd", "tgt_rd", "lo_stg_redemption", "append", desc="TGT_lo_stg_redemption"),
        sqln("nrm_coupon", [], f"SELECT txn_id, member_id, occ AS occurrence_no, code AS coupon_code, txn_ts_txt, status, wm_ts FROM (SELECT t.txn_id, m.member_id, t.txn_ts AS txn_ts_txt, t.status, "
                                f"stack(3, 1, t.coupon_1, 2, t.coupon_2, 3, t.coupon_3) AS (occ, code), env_config.last_run_ts AS wm_ts "
                                f"FROM {FQ('src_loyalty_events')} m CROSS JOIN env_config LATERAL VIEW explode(m.transactions) x AS t)" + ("" if FIXED else " WHERE code IS NOT NULL"),
             "Normalizer OCCURS 3 -> stack (skill Step 2)"),
        pre("exp_cp", "nrm_coupon", [("coupon_code", "UPPER(TRIM(coupon_code))"), ("member_id", "UPPER(TRIM(member_id))"), ("txn_status", "UPPER(TRIM(status))"),
                                     ("txn_ts", "CAST(TRY_TO_TIMESTAMP(txn_ts_txt, 'yyyy-MM-dd HH:mm:ss') AS TIMESTAMP)")]),
        flt("fil_cp", "exp_cp", "txn_ts IS NOT NULL AND txn_ts > wm_ts AND (txn_status = 'POSTED' OR txn_status = 'REVERSED') AND LENGTH(coupon_code) > 0"
            if FIXED else "LENGTH(coupon_code) > 0", "FIL_COUPON"),
        sel("tgt_cp", "fil_cp", ["txn_id", "member_id", "occurrence_no", "coupon_code"]),
        out("out_cp", "tgt_cp", "lo_stg_coupon", "append", desc="TGT_lo_stg_coupon"),
    ]
    if FIXED:
        # L-06: SETMAXVARIABLE is persisted by a job task after the load, not in the Designer file
        pass
    return n


# ---------------------------------------------------------------- M2 m_LO_MEMBER_MASKED
def std_member(prefix, inp):
    """mplt_STD_MEMBER inlined (prefix mplt_). Baseline rule: inline with prefix; fixed the same."""
    return pre(f"{prefix}std", inp, [
        ("member_id", "UPPER(TRIM(member_id))"),
        ("first_name", INITCAP("TRIM(first_name)")), ("last_name", INITCAP("TRIM(last_name)")),
        ("email", "CASE WHEN LENGTH(TRIM(email)) = 0 OR email IS NULL THEN NULL ELSE LOWER(TRIM(email)) END"),
        ("phone", "CASE WHEN LENGTH(TRIM(phone)) = 0 THEN NULL ELSE TRIM(phone) END"),
        ("card_pan", "CASE WHEN LENGTH(TRIM(card_pan)) = 0 THEN NULL ELSE TRIM(card_pan) END"),
        ("postal_code", "TRIM(postal_code)"), ("country_code", "CASE WHEN country_code IS NULL THEN 'DE' ELSE UPPER(TRIM(country_code)) END"),
        ("tier_code", "UPPER(TRIM(tier_code))"), ("status", "UPPER(TRIM(status))"),
        ("enrolled_date", "CAST(enrolled_date AS DATE)"), ("updated_at", "CAST(updated_at AS TIMESTAMP)"),
    ], "mplt_STD_MEMBER (inlined, mplt_ prefix)")


def m2():
    return [
        src("src_MEMBERS", "src_members"),
        std_member("mplt_", "src_MEMBERS"),
        uniq("srt_first_row", "mplt_std", ["member_id"], [("updated_at", "DESC")],
             "SRT_MEMBER + EXP_FIRST_ROW + FIL_FIRST_ROW (keep latest row per member) as Unique (skill Step 2: Sorter/Unique)"),
        *([sqln("as_of_mem", ["srt_first_row"], f"SELECT s.*, (SELECT MAX(as_of) FROM {RC}) AS as_of FROM srt_first_row s", "AS_OF from lo_run_control (taskflow input parameter)")] if FIXED else []),
        pre("mask", "as_of_mem" if FIXED else "srt_first_row", [
            ("email", "CASE WHEN email IS NULL THEN NULL ELSE CONCAT(LEFT(email, 1), '***@', SUBSTRING_INDEX(email, '@', -1)) END"),
            ("phone", "CASE WHEN LENGTH(REGEXP_REPLACE(phone, '[^0-9]', '')) >= 4 THEN CONCAT('***-***-', RIGHT(REGEXP_REPLACE(phone, '[^0-9]', ''), 4)) ELSE NULL END"),
            ("card_pan", "CASE WHEN card_pan IS NULL THEN NULL ELSE CONCAT('**** **** **** ', RIGHT(REGEXP_REPLACE(card_pan, '\\\\s', ''), 4)) END"),
            ("loyalty_years", ("CAST(FLOOR(MONTHS_BETWEEN(as_of, enrolled_date) / 12) AS INT)" if FIXED else "CAST(FLOOR(MONTHS_BETWEEN(DATE'2026-12-07', enrolled_date) / 12) AS INT)")),
        ], "DDP_MASK (Data Masking -> prepare formulas, skill Step 2) + EXP_MEMBER_OUT"),
        sel("tgt_masked", "mask", [("member_id", "mem_member_id"), ("first_name", "mem_first_name"), ("last_name", "mem_last_name"),
                                   ("email", "mem_email"), ("phone", "mem_phone"), ("card_pan", "mem_card"), ("postal_code", "mem_postal_code"),
                                   ("country_code", "mem_country_code"), ("status", "mem_status"), ("tier_code", "mem_tier_code"),
                                   "enrolled_date", "loyalty_years"], "dynamic rule prefix_* (strings -> mem_): NOT in skill; expanded by hand"),
        out("out_masked", "tgt_masked", "lo_member_masked", "overwrite", desc="TGT_lo_member_masked"),
    ]


# ---------------------------------------------------------------- M3 m_LO_POINTS_EARN
def m3():
    return [
        src("src_line", "lo_stg_txn_line"),
        pre("line_p", "src_line", [("txn_date", "CAST(txn_ts AS DATE)"), ("ledger_ts", "txn_ts")], "lines: txn_date for the campaign range"),
        src("src_mem2", "lo_member_masked"),
        pre("mem_key2", "src_mem2", [("member_id", "mem_member_id"), ("tier_key", "UPPER(TRIM(mem_tier_code))")]),
        jn("jnr_member", "line_p", "mem_key2", "inner", [("member_id", "member_id")], desc="JNR_MEMBER inner join (orphans dropped)"),
        src("src_tier", "tier_rules"),
        jn("lkp_tier", "jnr_member", "src_tier", "left", [("tier_key", "tier_code")], desc="LKP_TIER (equality lookup, join left)"),
        pre("tier_ok", "lkp_tier", [("multiplier", "COALESCE(multiplier, 1.00)")], "default 1.00 when no tier row"),
        src("src_camp", "campaigns"),
        pre("camp_norm", "src_camp", [("category", "UPPER(TRIM(category))")], "lookup SQL override: TRIM/UPPER the lookup side"),
        jn("lkp_camp", "tier_ok", "camp_norm", "left", [("category", "category")],
           cond="t1.start_date <= t0.txn_date AND (t1.end_date IS NULL OR t1.end_date >= t0.txn_date)", desc="LKP_CAMPAIGN range join"),
        uniq("lkp_camp_any", "lkp_camp", ["txn_id", "line_no"], [("campaign_id", "ASC")], "Return any value -> unique on the input row key (skill Step 2: Use First/Any)"),
        pre("earn", "lkp_camp_any", [
            ("campaign_mult_f", "COALESCE(campaign_mult, 1.00)"),
            ("earn_points", "CASE WHEN category = 'GIFTCARD' THEN 0 ELSE ROUND(net_amount * multiplier * COALESCE(campaign_mult, 1.00), 0) END"),
        ], "EXP_EARN"),
        flt("earn_rows", "earn", "is_refund = 'N'", "Router group EARN"),
        flt("rev_rows", "earn", "is_refund = 'Y'", "Router group REVERSAL"),
        pre("earn_out", "earn_rows", [("ledger_type", "'EARN'"), ("points", "earn_points"), ("redeem_id", "CAST(NULL AS STRING)"),
                                       ("tier_mult", "multiplier")]),
        pre("rev_out", "rev_rows", [("ledger_type", "'REVERSAL'"), ("points", "-earn_points"), ("redeem_id", "CAST(NULL AS STRING)"),
                                     ("tier_mult", "multiplier")]),
        sel("earn_b", "earn_out", ["ledger_type", "member_id", "txn_id", "line_no", "points", "ledger_ts", "campaign_id", "tier_mult", "redeem_id"]),
        sel("rev_b", "rev_out", ["ledger_type", "member_id", "txn_id", "line_no", "points", "ledger_ts", "campaign_id", "tier_mult", "redeem_id"]),
        src("src_rd2", "lo_stg_redemption"),
        pre("redeem_out", "src_rd2", [("ledger_type", "'REDEEM'"), ("points", "-points_used"), ("line_no", "CAST(NULL AS INT)"),
                                      ("ledger_ts", "redeem_ts"), ("campaign_id", "CAST(NULL AS STRING)"), ("tier_mult", "CAST(NULL AS DECIMAL(5,2))")],
             "EXP_REDEEM"),
        sel("redeem_b", "redeem_out", ["ledger_type", "member_id", "txn_id", "line_no", "points", "ledger_ts", "campaign_id", "tier_mult", "redeem_id"]),
        comb("uni_ledger", ["earn_b", "rev_b", "redeem_b"], "UNI_LEDGER: union by name"),
        sqln("seq_ledger", ["uni_ledger"],
             "SELECT ROW_NUMBER() OVER (ORDER BY ledger_ts, txn_id, COALESCE(line_no, 0), ledger_type, COALESCE(redeem_id, '')) AS ledger_id, "
             "member_id, txn_id, line_no, ledger_type, ledger_ts, CAST(ledger_ts AS DATE) AS earn_date, CAST(points AS INT) AS points, campaign_id, "
             "CAST(tier_mult AS DECIMAL(5,2)) AS tier_mult FROM uni_ledger",
             "SRT_LEDGER + SEQ_LEDGER: sequence via ROW_NUMBER over the sort keys (skill Step 2 headless fallback)"),
        out("out_ledger", "seq_ledger", "lo_points_ledger", "overwrite", desc="TGT_lo_points_ledger"),
    ]


# ---------------------------------------------------------------- M4 m_LO_TIER_REQUAL
def m4():
    return [
        src("src_line", "lo_stg_txn_line"),
        pre("signed", "src_line", [("signed_net", "CASE WHEN is_refund = 'Y' THEN -net_amount ELSE net_amount END"),
                                   ("txn_date", "CAST(txn_ts AS DATE)")], "EXP_SIGNED"),
        (sqln("fil_12m", ["signed"], f"SELECT * FROM signed WHERE txn_date > ADD_MONTHS((SELECT MAX(as_of) FROM {RC}), -12) AND txn_date <= (SELECT MAX(as_of) FROM {RC})", "FIL_12M with AS_OF from lo_run_control")
         if FIXED else flt("fil_12m", "signed", f"txn_date > ADD_MONTHS(DATE'{AS_OF}', -12) AND txn_date <= DATE'{AS_OF}'", "FIL_12M (AS_OF literal, baseline)")),
        agg("agg_spend", "fil_12m", ["member_id"], [("signed_net", "SUM", "spend_12m")], "AGG_SPEND"),
        src("src_mem", "lo_member_masked"),
        pre("mem_master", "src_mem", [("member_id", "mem_member_id"), ("tier_src", "mem_tier_code")]),
        jn("jnr_master", "mem_master", "agg_spend", "left", [("member_id", "member_id")], desc="JNR_MASTER Detail Outer = join left with left = master (skill Step 2)"),
        pre("spend0", "jnr_master", [("spend_12m", "COALESCE(spend_12m, 0)"), ("k", "1")], "EXP_SPEND0"),
        src("src_tier", "tier_rules"),
        pre("tier_k", "src_tier", [("k", "1")], "constant equality key so the range join has a join key"),
        jn("lkp_tier_range", "spend0", "tier_k", "left", [("k", "k")],
           cond="t1.min_spend <= t0.spend_12m AND (t1.max_spend > t0.spend_12m OR t1.max_spend IS NULL)", desc="LKP_TIER_RANGE (range join; Report error = validation)"),
        pre("member_tier", "lkp_tier_range", [("tier_code", "tier_code"), ("requal_flag", "CASE WHEN COALESCE(tier_code, '~') != COALESCE(tier_src, '~') THEN 'Y' ELSE 'N' END")]),
        sel("tgt_tier", "member_tier", ["member_id", "spend_12m", "tier_code", "tier_src", "requal_flag"]),
        out("out_tier", "tgt_tier", "lo_member_tier", "overwrite", desc="TGT_lo_member_tier"),
        # Rank top 2 per tier with ties. Baseline: the skill's own text (Step 4.7) = ROW_NUMBER() <= N for the cutoff, RANK() for the index.
        sqln("rnk_top2", ["member_tier"],
             "SELECT member_id, tier_code, spend_12m, rank_index FROM (SELECT member_id, tier_code, spend_12m, "
             "RANK() OVER (PARTITION BY tier_code ORDER BY spend_12m DESC) AS rank_index, "
             "ROW_NUMBER() OVER (PARTITION BY tier_code ORDER BY spend_12m DESC, member_id) AS rn FROM member_tier WHERE tier_code IS NOT NULL) "
             + ("WHERE rank_index <= 2" if FIXED else "WHERE rn <= 2"),
             "RNK_TOP2 (skill Step 4.7 says: at most N rows; fixed = RANK() <= N, ties included)"),
        sel("tgt_top", "rnk_top2", ["member_id", "tier_code", "spend_12m", ("rank_index", "rank_in_tier")]),
        out("out_top", "tgt_top", "lo_tier_top_spenders", "overwrite", desc="TGT_lo_tier_top_spenders"),
    ]


ASOF_EXPR = f"(SELECT MAX(as_of) FROM {RC})" if FIXED else f"DATE'{AS_OF}'"
FIFO_SQL = (f"SELECT member_id, ledger_id, earn_date, points, "
            "LEAST(GREATEST(debit_total - cum_before, 0), points) AS consumed, "
            "points - LEAST(GREATEST(debit_total - cum_before, 0), points) AS remaining, "
            f"CASE WHEN ADD_MONTHS(earn_date, 12) <= {ASOF_EXPR} THEN 1 ELSE 0 END AS is_expired "
            "FROM (SELECT member_id, ledger_id, earn_date, points, debit_total, "
            "COALESCE(SUM(CASE WHEN ledger_type = 'EARN' THEN points ELSE 0 END) OVER (PARTITION BY member_id ORDER BY earn_date, ledger_id "
            "ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING), 0) AS cum_before FROM jnr_debit WHERE ledger_type = 'EARN')")


# ---------------------------------------------------------------- M5 m_LO_POINTS_EXPIRY
def m5():
    return [
        src("src_ledger", "lo_points_ledger"),
        agg("agg_debit", "src_ledger", ["member_id"], [("CASE WHEN points < 0 THEN -points ELSE 0 END", "SUM", "debit_total"),
                                                      ("CASE WHEN ledger_type = 'EARN' THEN points ELSE 0 END", "SUM", "earned_total")], "AGG_DEBIT"),
        jn("jnr_debit", "src_ledger", "agg_debit", "inner", [("member_id", "member_id")], desc="JNR_DEBIT (lots x member debit total)"),
        sqln("fifo", ["jnr_debit"], FIFO_SQL, "EXP_FIFO + SRT_LOTS: FIFO via window SUM (row-order dependent, skill Step 4.4 -> sql window)"),
        agg("agg_expiry", "fifo", ["member_id"], [("CASE WHEN is_expired = 1 THEN remaining ELSE 0 END", "SUM", "points_expired"),
                                                  ("CASE WHEN is_expired = 0 THEN remaining ELSE 0 END", "SUM", "points_balance"),
                                                  ("CASE WHEN is_expired = 1 AND remaining > 0 THEN 1 ELSE 0 END", "SUM", "lots_expired")], "AGG_EXPIRY"),
        sqln("tgt_expiry", ["agg_expiry", "agg_debit"],
             "SELECT d.member_id, d.earned_total AS points_earned, d.debit_total AS points_debited, COALESCE(e.points_expired, 0) AS points_expired, "
             "COALESCE(e.points_balance, 0) AS points_balance, CAST(COALESCE(e.lots_expired, 0) AS INT) AS lots_expired "
             "FROM agg_debit d LEFT JOIN agg_expiry e ON d.member_id = e.member_id", "TGT_lo_points_expiry columns"),
        out("out_expiry", "tgt_expiry", "lo_points_expiry", "overwrite", desc="TGT_lo_points_expiry"),

        # fraud: self join on redemptions, redemption t1 in [t0 - 24h, t0] of the same member, then count per redemption
        src("rd_a", "lo_stg_redemption"),
        src("rd_b", "lo_stg_redemption"),
        jn("jnr_24h", "rd_a", "rd_b", "inner", [("member_id", "member_id")],
           cond="t1.redeem_ts <= t0.redeem_ts AND t1.redeem_ts >= t0.redeem_ts - INTERVAL 24 HOURS", desc="JNR_SELF_24H"),
        agg("agg_24h", "jnr_24h", ["redeem_id", "member_id", "redeem_ts"], [("1", "COUNT", "redemptions_24h")], "AGG_24H"),
        pre("fraud", "agg_24h", [("fraud_flag", "CASE WHEN redemptions_24h > 3 THEN 'Y' ELSE 'N' END")]),
        sel("tgt_fraud", "fraud", ["redeem_id", "member_id", "redeem_ts", "redemptions_24h", "fraud_flag"]),
        out("out_fraud", "tgt_fraud", "lo_fraud_flag", "overwrite", desc="TGT_lo_fraud_flag"),
    ]


# ---------------------------------------------------------------- M6 m_LO_MEMBER_SCD2
def m6():
    return [
        src("src_MEMBERS", "src_members"),
        std_member("mplt_", "src_MEMBERS"),
        uniq("latest", "mplt_std", ["member_id"], [("updated_at", "DESC")], "SRT_MEMBER + FIL_LATEST"),
        pre("tracked", "latest", [("tracked_hash", "md5(CONCAT(COALESCE(tier_code, ''), '|', COALESCE(postal_code, ''), '|', COALESCE(email, '')))")], "EXP_HASH (MD5)"),
        src("dim_src", "dim_member", "dim_member (also the target: read before overwrite)"),
        flt("dim_cur", "dim_src", "current_flag = 'Y'", "LKP_DIM_CURRENT SQL override (WHERE current_flag = 'Y') as filter on the lookup source"),
        pre("dim_cur_h", "dim_cur", [("dim_hash", "md5(CONCAT(COALESCE(tier_code, ''), '|', COALESCE(postal_code, ''), '|', COALESCE(email, '')))"),
                                     ("dim_key", "member_key")]),
        jn("lkp_dim", "tracked", "dim_cur_h", "left", [("member_id", "member_id")], desc="LKP_DIM_CURRENT (join left)"),
        pre("chg", "lkp_dim", [("change_flag", "CASE WHEN dim_key IS NULL THEN 'NEW' WHEN dim_hash != tracked_hash THEN 'CHANGED' ELSE 'NOCHANGE' END")], "EXP_CHANGE"),
        flt("new_ver", "chg", "change_flag IN ('NEW', 'CHANGED')", "RTR_CHANGE NEW_VERSION"),
        sqln("new_keys", ["new_ver"], "SELECT CAST(%s AS BIGINT) - 1 + ROW_NUMBER() OVER (ORDER BY member_id) AS member_key, member_id, tier_code, postal_code, email, "
             "%s AS valid_from, DATE'9999-12-31' AS valid_to, 'Y' AS current_flag FROM new_ver" % (f"(SELECT MAX(member_key) + 1 FROM {FQ('dim_member')})", ) if False else
             "SELECT CAST((SELECT MAX(member_key) + 1 FROM %s) AS BIGINT) - 1 + ROW_NUMBER() OVER (ORDER BY member_id) AS member_key, member_id, tier_code, postal_code, email, "
             "(SELECT MAX(as_of) FROM %s) AS valid_from, DATE'9999-12-31' AS valid_to, 'Y' AS current_flag FROM new_ver" % (FQ('dim_member'), RC) if FIXED else
             "SELECT CAST((SELECT MAX(member_key) + 1 FROM %s) AS BIGINT) - 1 + ROW_NUMBER() OVER (ORDER BY member_id) AS member_key, member_id, tier_code, postal_code, email, "
             "DATE'%s' AS valid_from, DATE'9999-12-31' AS valid_to, 'Y' AS current_flag FROM new_ver" % (FQ('dim_member'), AS_OF),
             "SEQ_DIM_KEY (sql ROW_NUMBER, skill Step 7)"),
        flt("changed_only", "chg", "change_flag = 'CHANGED'", "RTR_CHANGE EXPIRE"),
        sqln("expire_rows", ["dim_src", "changed_only"],
             f"SELECT d.member_key, d.member_id, d.tier_code, d.postal_code, d.email, d.valid_from, " + (f"(SELECT MAX(as_of) FROM {RC}) - 1" if FIXED else f"DATE'{AS_OF}' - 1") + " AS valid_to, 'N' AS current_flag "
             "FROM dim_src d JOIN changed_only c ON d.member_key = c.dim_key WHERE d.current_flag = 'Y'",
             "UPD_EXPIRE as a rebuild row (valid_to = AS_OF - 1, current_flag N)"),
        sqln("unchanged", ["dim_src", "expire_rows"],
             "SELECT d.* FROM dim_src d LEFT ANTI JOIN expire_rows e ON d.member_key = e.member_key", "rows not touched by the run"),
        comb("final_rows", ["unchanged", "expire_rows", "new_keys"], "UNION ALL: final-state rebuild (skill Step 7)"),
        out("out_dim", "final_rows", "dim_member", "overwrite", desc="TGT_dim_member"),
    ]


# ---------------------------------------------------------------- M7 m_LO_MEMBER_SUMMARY
def m7():
    return [
        src("src_tier", "lo_member_tier"),
        src("src_exp", "lo_points_expiry"),
        jn("jnr_expiry", "src_tier", "src_exp", "left", [("member_id", "member_id")], desc="JNR_EXPIRY Detail Outer (master = tier)"),
        pre("exp_fill", "jnr_expiry", [("points_balance", "COALESCE(points_balance, 0)"), ("points_expired", "COALESCE(points_expired, 0)")]),
        src("src_offers", "partner_offers"),
        jn("lkp_offers", "exp_fill", "src_offers", "left", [("tier_code", "tier_code")], desc="LKP_OFFERS Return all (duplicates kept)"),
        sqln("summary_json", ["lkp_offers"],
             "SELECT member_id, tier_code, points_balance, points_expired, "
             "CAST(COUNT(offer_id) AS INT) AS offers_count, "
             "to_json(named_struct('member_id', member_id, 'tier', tier_code, 'points', named_struct('balance', CAST(points_balance AS BIGINT), 'expired', CAST(points_expired AS BIGINT)), "
             "'offers', array_sort(collect_list(offer_id)))) AS summary_json "
             "FROM lkp_offers GROUP BY member_id, tier_code, points_balance, points_expired",
             "AGG_OFFERS + HB_SUMMARY (Hierarchy Builder: no skill entry -> sql)"),
        src("src_api", "tier_api_mock"),
        jn("api_join", "summary_json", "src_api", "left", [("member_id", "member_id")],
           desc="WS_TIER_API: MANUAL in the skill; mock table used. REST call not converted"),
        pre("mismatch", "api_join", [("api_tier_code", "api_tier_code"), ("tier_mismatch", "CASE WHEN api_tier_code IS NOT NULL AND api_tier_code != tier_code THEN 'Y' ELSE 'N' END")]),
        sel("tgt_summary", "mismatch", ["member_id", "tier_code", "points_balance", "points_expired", "offers_count", "api_tier_code", "tier_mismatch", "summary_json"]),
        out("out_summary", "tgt_summary", "lo_member_summary", "overwrite", desc="TGT_lo_member_summary"),
    ]


MAPS = {"m_LO_EVENTS_FLATTEN": m1, "m_LO_MEMBER_MASKED": m2, "m_LO_POINTS_EARN": m3, "m_LO_TIER_REQUAL": m4,
        "m_LO_POINTS_EXPIRY": m5, "m_LO_MEMBER_SCD2": m6, "m_LO_MEMBER_SUMMARY": m7}

if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    for name, fn in MAPS.items():
        nodes = fn()
        ids = [n["id"] for n in nodes]
        assert len(ids) == len(set(ids)), f"{name}: duplicate ids {[i for i in ids if ids.count(i) > 1]}"
        spec = {"name": name, "readme": f"## {name} ({MODE})\nIDMC mapping {name}. See LEARNINGS.md.", "nodes": nodes}
        json.dump(spec, open(os.path.join(OUT, f"{name}.spec.json"), "w"), indent=1)
    print("specs ->", OUT, sorted(MAPS))
