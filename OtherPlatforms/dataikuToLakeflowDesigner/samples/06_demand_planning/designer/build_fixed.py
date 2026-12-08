#!/usr/bin/env python3
"""FIXED conversion of DEMAND_PLANNING. Same DAG as the baseline, with each baseline root cause fixed.

Generator: designer/skill_v2/designer_gen.py (copy of the Informatica v2 generator + templates, not edited).
Legacy 1.0.0 bodies (transform, join, pivot, sql) are used where they are verified; v2 bodies for
aggregate@2.0.0, combine@2.0.0, filter@3.0.0 (excluded_data port), output@4.0.0, python@2.0.0.

Fix list (see LEARNINGS.md for evidence):
  F1 Z-suffixed timestamps: parse as NTZ, convert UTC -> Europe/Berlin (DSS DateParser timezone).
  F2 DateDifference DAYS = elapsed days (TIMESTAMPDIFF seconds / 86400), not DATEDIFF calendar days.
  F3 Pivot with computeCount -> aggregate@2.0.0 with conditional expressions (SUM + COUNT per value).
  F4 Join maxMatches 1 on a non-equi promo window -> sql LEFT JOIN + QUALIFY on the sales line key.
  F5 Sort is kept as explicit ordering: MIN_BY/MAX_BY/SORT_ARRAY over (sale_ts, order_id, line_no).
  F6 ISO week label: ISO year = YEAR(week_start + 3), ISO week = WEEKOFYEAR (not YEAR()).
  F7 Split FILTER: filter@3.0.0 chain through excluded_data (first match wins, visual).
  F8 Stack: combine@2.0.0 with quantifier ALL, union_by_name; origin literal = DSS mapping value.
  F9 Distinct with count and PySpark plain groupBy: aggregate@2.0.0 (visual, no sql).
  F10 pandas baseline: NaN -> NULL and explicit Spark schema.
  F11 Week_end: DATEADD cast to DATE.
Usage: python3 build_fixed.py   -> designer/specs/*.json and designer/*.designer.ipynb
"""
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
GEN = os.path.join(HERE, "skill_v2", "designer_gen.py")
CAT, SCH = "daphnedemos_catalog", "mig_cx_dku_01"
VOL = f"/Volumes/{CAT}/{SCH}/raw/src"

SALES_RAW = ["order_id", "line_no", "store_code", "sku_raw", "channel", "status", "sale_ts", "receipt_ts", "qty",
             "unit_price", "discount_amt", "promo_code", "tender_cash", "tender_card"]
STORES_RAW = ["store_code", "store_name", "region", "format", "open_date", "active_flag"]
CH_VALUES = ["WEB", "STORE", "DRIVE", "DELIVERY", "B2B", "CALL", "pickup", "UNKNOWN"]
SALES_CLEAN = ["order_id", "line_no", "store_code", "region_code", "store_num", "sku_num", "channel", "sale_ts",
               "receipt_ts", "days_to_receipt", "day", "qty", "unit_price", "discount_amt", "has_disc", "net_amount",
               "promo_code", "dow_iso", "week_start", "is_weekend", "sku_prefix", "tender_cash", "tender_card"] + \
              [f"ch_{v}" for v in CH_VALUES]
STORES_DEDUP = ["store_code", "store_name", "region", "format", "open_date", "active_flag", "count"]
PRODUCTS = ["sku_num", "sku_code", "product_name", "category", "list_price", "brand", "supplier_code"]
PROMO = ["promo_id", "sku_num", "promo_start", "promo_end", "promo_type", "promo_pct"]
CLOSED = ["store_code", "closed_day"]
ENV_CODE = ('result = spark.createDataFrame([("2025-01-01", "2026-11-30", "FY27", 0.3, 3)], '
            '["min_order_date", "analysis_end", "snapshot_label", "ewm_alpha", "top_n"])')
ORDER_KEY = "STRUCT(sale_ts, order_id, line_no)"


def alias_of(expr):
    return re.split(r"\s+AS\s+", expr, flags=re.I)[-1].strip()


class Spec:
    def __init__(self, name, readme):
        self.name, self.readme = name, readme
        self.nodes, self.schema = [], {}

    def add(self, node, cols):
        self.nodes.append(node)
        self.schema[node["id"]] = cols
        return node["id"]

    @staticmethod
    def src_id(src):
        return src if isinstance(src, str) else src["node"]

    def table(self, nid, table, cols):
        return self.add({"id": nid, "template": "source", "desc": f"table {table}",
                         "config": {"table_source": {"tableName": f"{CAT}.{SCH}.{table}"}}}, cols)

    def csv(self, nid, fname, cols):
        return self.add({"id": nid, "template": "source", "desc": f"file {fname}",
                         "config": {"file_source": {"path": f"{VOL}/{fname}", "format": "csv", "header": True}}}, cols)

    def env(self, nid="env_config"):
        return self.add({"id": nid, "template": "python", "desc": "project variables (standard + local)",
                         "config": {"code": ENV_CODE}}, ["min_order_date", "analysis_end", "snapshot_label", "ewm_alpha", "top_n"])

    def transform(self, nid, src, repl=None, add=None, keep=None, desc=""):
        cols = self.schema[self.src_id(src)]
        keep = cols if keep is None else keep
        repl = repl or {}
        add = add or []
        exprs = [repl.get(c, c) for c in keep] + add
        return self.add({"id": nid, "template": "transform", "version": "1.0.0", "desc": desc,
                         "config": {"expressions": exprs}, "inputs": [src]}, keep + [alias_of(a) for a in add])

    def filter(self, nid, src, cond, desc="", version=None):
        node = {"id": nid, "template": "filter", "desc": desc, "config": {"condition": cond}, "inputs": [src]}
        if version:
            node["version"] = version
        return self.add(node, self.schema[self.src_id(src)])

    def join(self, nid, left, right, jtype, cond, sel_right=None, repl_left=None, desc=""):
        keep = self.schema[left]
        repl_left = repl_left or {}
        sel_right = sel_right or []
        if jtype == "left_anti":
            exprs, cols = [], keep
        else:
            exprs = [repl_left.get(c, f"left.{c}") for c in keep] + [f"right.{c}" for c in sel_right]
            cols = keep + sel_right
        return self.add({"id": nid, "template": "join", "version": "1.0.0", "desc": desc,
                         "config": {"join_type": jtype, "join_conditions": cond, "expressions": exprs},
                         "inputs": [{"node": left, "input_port": "left"}, {"node": right, "input_port": "right"}]}, cols)

    def sql(self, nid, inputs, query, cols, desc=""):
        return self.add({"id": nid, "template": "sql", "version": "1.0.0", "desc": desc, "config": {"query": query},
                         "inputs": inputs}, cols)

    def py(self, nid, inputs, code, cols, desc=""):
        return self.add({"id": nid, "template": "python", "desc": desc, "config": {"code": code}, "inputs": inputs}, cols)

    def agg(self, nid, src, group_by, aggs, desc=""):
        """aggregate@2.0.0 (visual). aggs: list of (fn, expr, alias). group_by: list of column names."""
        cfg = {"group_bys": [{"expr": g} for g in group_by],
               "aggregations": [{"fn": fn, "columnExpr": {"expr": e, "type": "expr"}, "alias": a} for fn, e, a in aggs]}
        return self.add({"id": nid, "template": "aggregate", "desc": desc, "config": cfg, "inputs": [src]},
                        group_by + [a for _, _, a in aggs])

    def combine(self, nid, inputs, cols, desc="", **cfg):
        return self.add({"id": nid, "template": "combine", "desc": desc, "config": cfg, "inputs": inputs}, cols)

    def pivot(self, nid, src, cols, desc="", **cfg):
        return self.add({"id": nid, "template": "pivot", "version": "1.0.0", "desc": desc, "config": cfg, "inputs": [src]}, cols)

    def output(self, nid, src, table, desc=""):
        return self.add({"id": nid, "template": "output", "desc": desc,
                         "config": {"catalog": CAT, "schema": SCH, "table_name": table}, "inputs": [src]}, None)

    def write(self):
        os.makedirs(os.path.join(HERE, "specs"), exist_ok=True)
        path = os.path.join(HERE, "specs", self.name + ".json")
        with open(path, "w") as f:
            json.dump({"name": self.name, "readme": self.readme, "nodes": self.nodes}, f, indent=1)
        out = os.path.join(HERE, self.name + ".designer.ipynb")
        subprocess.run([sys.executable, GEN, path, out], check=True)
        return out


def ts_expr():
    """F1: sale_ts with explicit zone handling, NTZ result. Local strings are wall clock; Z strings are UTC -> Berlin."""
    return ("CASE WHEN sale_ts LIKE '%Z' THEN "
            "CONVERT_TIMEZONE('UTC', 'Europe/Berlin', CAST(TRY_TO_TIMESTAMP(sale_ts, \"yyyy-MM-dd'T'HH:mm:ssXXX\") AS TIMESTAMP_NTZ)) "
            "ELSE COALESCE(CAST(TRY_TO_TIMESTAMP(sale_ts, 'yyyy-MM-dd HH:mm:ss') AS TIMESTAMP_NTZ), "
            "CAST(TRY_TO_TIMESTAMP(sale_ts, 'dd.MM.yyyy HH:mm') AS TIMESTAMP_NTZ)) END AS sale_ts")


# ============================================================ Z1 Clean
def build_z1():
    s = Spec("z1_clean", "# DEMAND_PLANNING / Clean (fixed, Informatica v2 generator)\n"
                         "Outputs: sales_clean, tender_pivot, stores_dedup, distinct_sku_channel.\n\n"
                         "Timezone: Z-suffixed sale_ts converted UTC -> Europe/Berlin (NTZ). "
                         "DateDifference DAYS = elapsed days. Pivot = aggregate with conditional expressions.")
    src_sales = s.csv("src_sales_raw", "sales_raw.csv", SALES_RAW)
    src_stores = s.csv("src_stores_raw", "stores_raw.csv", STORES_RAW)
    src_map = s.table("src_channel_map", "channel_map", ["src_value", "channel_out"])

    p_keys = s.transform("p_keys_normalize", src_sales, desc="Step group normalize_keys (TRIM, UPPER); disabled steps skipped", repl={
        "store_code": "UPPER(TRIM(store_code)) AS store_code", "sku_raw": "TRIM(sku_raw) AS sku_raw",
        "channel": "TRIM(channel) AS channel", "status": "TRIM(status) AS status"})
    f_status = s.filter("f_status_complete", p_keys, "LOWER(status) LIKE '%complet%'", "FilterOnValue SUBSTRING + LOWERCASE")
    f_sku = s.filter("f_sku_pattern", f_status, r"LOWER(sku_raw) RLIKE '^\\s*sku-\\d{5}\\s*$'", "FilterOnValue PATTERN + LOWERCASE")
    p_digits = s.transform("p_sku_digits", f_sku, add=[r"REGEXP_EXTRACT(sku_raw, '(\\d{5})', 1) AS sku_digits"], desc="RegexpExtractor")
    p_skunum = s.transform("p_sku_num", p_digits, add=["CAST(sku_digits AS INT) AS sku_num", "SUBSTRING(sku_raw, 1, 3) AS sku_prefix"],
                           desc="toNumber / substring (0-based DSS -> 1-based Spark)")
    j_chan = s.join("j_channel_map", p_skunum, src_map, "left", "LOWER(left.channel) = right.src_value",
                    repl_left={"channel": "COALESCE(right.channel_out, left.channel) AS channel"},
                    desc="FindReplace 12 pairs -> mapping join (kept from baseline, verified correct)")
    p_chan = s.transform("p_channel_fill", j_chan, repl={
        "channel": "CASE WHEN channel IS NULL OR channel = '' THEN 'UNKNOWN' ELSE channel END AS channel"})
    p_store = s.transform("p_store_split", p_chan, add=[
        "ELEMENT_AT(SPLIT(store_code, '-'), 1) AS region_code", "ELEMENT_AT(SPLIT(store_code, '-'), 2) AS store_num",
        "IF(discount_amt IS NULL, 0, 1) AS has_disc"], desc="ColumnSplitter + isBlank before the fill")
    p_fill = s.transform("p_fill_numeric", p_store, repl={
        "qty": "COALESCE(qty, 0) AS qty", "discount_amt": "COALESCE(discount_amt, 0) AS discount_amt",
        "promo_code": "CASE WHEN promo_code IS NULL OR promo_code = '' THEN 'NONE' ELSE promo_code END AS promo_code"})
    # F1: timezone-aware parse
    p_dates = s.transform("p_parse_dates", p_fill, repl={
        "sale_ts": ts_expr(),
        "receipt_ts": "CAST(TRY_TO_TIMESTAMP(receipt_ts, 'yyyy-MM-dd HH:mm:ss') AS TIMESTAMP_NTZ) AS receipt_ts"},
        desc="DateParser x3 formats + timezone Europe/Berlin (Z converted from UTC)")
    f_ts = s.filter("f_sale_ts_not_null", p_dates, "sale_ts IS NOT NULL", "RemoveRowsOnEmpty")
    # F2: DSS DateDifference DAYS = elapsed days (truncated), not calendar days
    p_time = s.transform("p_derive_time", f_ts, add=[
        "CAST(TIMESTAMPDIFF(SECOND, sale_ts, receipt_ts) / 86400 AS INT) AS days_to_receipt",
        "CAST(sale_ts AS DATE) AS day"], desc="DateDifference DAYS (elapsed) + day")
    p_cal = s.transform("p_calendar", p_time, add=["WEEKDAY(day) + 1 AS dow_iso", "DATE_SUB(day, WEEKDAY(day)) AS week_start",
                                                   "IF(WEEKDAY(day) + 1 >= 6, 1, 0) AS is_weekend"],
                        desc="ISO dayofweek = WEEKDAY + 1")
    p_net = s.transform("p_net_amount", p_cal, add=["FLOOR((qty * unit_price - discount_amt) * 100 + 0.5) / 100 AS net_amount"],
                        desc="GREL round() -> FLOOR(x + 0.5)")
    p_unf = s.transform("p_unfold_channel", p_net, add=[f"CASE WHEN channel = '{v}' THEN 1 ELSE 0 END AS ch_{v}" for v in CH_VALUES],
                        desc="Unfold dummy columns")
    p_sel = s.transform("p_select_clean", p_unf, keep=SALES_CLEAN, desc="column selection")
    s.output("out_sales_clean", p_sel, "sales_clean")

    fold = s.pivot("fold_tenders", p_sel, [c for c in SALES_CLEAN if c not in ("tender_cash", "tender_card")] + ["tender_type", "tender_amount"],
                   desc="Fold multiple columns -> pivot mode unpivot", mode="unpivot",
                   unpivot_columns=[{"expr": "tender_cash"}, {"expr": "tender_card"}],
                   key_column_name="tender_type", value_column_name="tender_amount")
    sel_t = s.transform("p_tender_keep", fold, keep=["order_id", "line_no", "store_code", "day", "tender_type", "tender_amount"])
    # F3: pivot with SUM and COUNT per explicit value -> one aggregate with conditional expressions
    aggs = []
    for tt in ("tender_cash", "tender_card"):
        aggs.append(("SUM", f"CASE WHEN tender_type = '{tt}' THEN tender_amount END", f"{tt}_tender_amount_sum"))
    for tt in ("tender_cash", "tender_card"):
        aggs.append(("COUNT", f"CASE WHEN tender_type = '{tt}' THEN 1 END", f"{tt}_count"))
    pv = s.agg("pivot_tender", sel_t, ["store_code", "day"], aggs, desc="Pivot SUM + computeCount as conditional aggregates")
    s.output("out_tender_pivot", pv, "tender_pivot")

    cs = s.transform("p_clean_stores", src_stores, repl={
        "store_code": "UPPER(TRIM(store_code)) AS store_code",
        "active_flag": "COALESCE(NULLIF(UPPER(TRIM(active_flag)), ''), 'N') AS active_flag"})
    # F9: Distinct with count -> aggregate@2.0.0 (visual)
    dd = s.agg("aggregate_dedupe_stores", cs, ["store_code", "store_name", "region", "format", "open_date", "active_flag"],
               [("COUNT", "store_code", "count")], desc="Distinct with count")
    s.output("out_stores_dedup", dd, "stores_dedup")
    dsc = s.agg("aggregate_distinct_sku_channel", p_sel, ["sku_num", "channel"], [("COUNT", "sku_num", "count")], desc="Distinct with count")
    s.output("out_distinct_sku_channel", dsc, "distinct_sku_channel")
    return s.write()


# ============================================================ Z2 Features
def build_z2():
    s = Spec("z2_features", "# DEMAND_PLANNING / Features (fixed)\n"
                            "Joins with pre-filters, promo window join with a tie-break (maxMatches 1), anti join, "
                            "ordered group, window with ISO week label, FILTER split as a filter chain, stack, top N, sample.")
    src_sc = s.table("src_sales_clean", "sales_clean", SALES_CLEAN)
    src_st = s.table("src_stores_dedup", "stores_dedup", STORES_DEDUP)
    src_pr = s.table("src_products", "products_curated", PRODUCTS)
    src_pm = s.table("src_promo_calendar", "promo_calendar", PROMO)
    src_cl = s.table("src_closed_store_days", "closed_store_days", CLOSED)
    env = s.env("env_config")

    f_qty = s.filter("f_qty_nonzero", src_sc, "qty <> 0", "Join pre-filter on left input")
    f_act = s.filter("f_active_stores", src_st, "active_flag = 'Y'", "Join pre-filter on store input")
    # maxMatches 1 on the product side: one row per sku (MIN is deterministic on the duplicate)
    dd_pr = s.agg("aggregate_dedupe_products", src_pr, ["sku_num"], [
        ("MIN", "sku_code", "sku_code"), ("MIN", "product_name", "product_name"), ("MIN", "category", "category"),
        ("MIN", "list_price", "list_price"), ("MIN", "brand", "brand"), ("MIN", "supplier_code", "supplier_code")],
        desc="maxMatches 1: one row per sku before the join")
    j1 = s.join("j_store", f_qty, f_act, "left", "left.store_code = right.store_code", ["store_name", "format"], desc="LEFT")
    j2 = s.join("j_product", j1, dd_pr, "left", "left.sku_num = right.sku_num",
                ["product_name", "category", "list_price", "brand"], desc="LEFT")
    promo_cols = ["promo_id", "promo_type", "promo_pct"]
    # F4: non-equi promo window, one match per sales line (lowest promo_id), NULLS LAST
    j3 = s.sql("sql_promo_window_join", [j2, src_pm],
               """
        SELECT l.*, p.promo_id, p.promo_type, p.promo_pct
        FROM j_product l
        LEFT JOIN src_promo_calendar p
               ON l.sku_num = p.sku_num
              AND l.day >= p.promo_start
              AND l.day <= p.promo_end
        QUALIFY ROW_NUMBER() OVER (PARTITION BY l.order_id, l.line_no ORDER BY p.promo_id ASC NULLS LAST) = 1
        """, s.schema[j2] + promo_cols, desc="non-equi join + maxMatches 1 (tie-break on promo_id)")
    enr = s.transform("p_enrich_features", j3, add=["unit_price - list_price AS price_gap", "IF(promo_id IS NULL, 0, 1) AS promo_flag"])
    s.output("out_sales_enriched", enr, "sales_enriched")
    anti = s.join("j_closed_anti", enr, src_cl, "left_anti",
                  "left.store_code = right.store_code AND left.day = right.closed_day", desc="LEFT ANTI")
    s.output("out_sales_open", anti, "sales_open")

    gw_cols = ["sku_num", "store_code", "week_start", "net_amount_sum", "net_amount_avg", "net_amount_stddev", "qty_sum",
               "qty_max", "qty_min", "unit_price_first", "channel_last", "order_id_distinct", "count", "promo_code_concat"]
    # F5: Sort is replaced by explicit ordering inside the aggregate (MIN_BY/MAX_BY/SORT_ARRAY on the DSS sort keys)
    gw = s.sql("sql_group_week", [anti], f"""
        SELECT sku_num, store_code, week_start,
               SUM(net_amount) AS net_amount_sum, AVG(net_amount) AS net_amount_avg, STDDEV(net_amount) AS net_amount_stddev,
               SUM(qty) AS qty_sum, MAX(qty) AS qty_max, MIN(qty) AS qty_min,
               MIN_BY(unit_price, {ORDER_KEY}) AS unit_price_first,
               MAX_BY(channel, {ORDER_KEY}) AS channel_last,
               COUNT(DISTINCT order_id) AS order_id_distinct, COUNT(*) AS count,
               ARRAY_JOIN(TRANSFORM(SORT_ARRAY(COLLECT_LIST(STRUCT(sale_ts, order_id, line_no, promo_code))),
                                    x -> x.promo_code), '|') AS promo_code_concat
        FROM j_closed_anti
        GROUP BY sku_num, store_code, week_start
        HAVING SUM(net_amount) > 0""", gw_cols, desc="Group with ordered first/last/concat")
    gc = s.transform("p_group_calc", gw, add=["IF(promo_code_concat = 'NONE', 0, 1) AS has_promo",
                                             "IF(qty_sum = 0, 0, net_amount_sum / qty_sum) AS net_per_unit"])
    s.output("out_weekly_store_sku", gc, "weekly_store_sku")

    wcols = gw_cols + ["has_promo", "net_per_unit"]
    win = s.sql("sql_window_weekly", [gc], """
        SELECT *,
               LAG(net_amount_sum, 1)  OVER w AS net_amount_sum_lag1,
               LAG(net_amount_sum, 2)  OVER w AS net_amount_sum_lag2,
               LAG(net_amount_sum, 52) OVER w AS net_amount_sum_lag52,
               LEAD(net_amount_sum, 1) OVER w AS net_amount_sum_lead1,
               SUM(qty_sum) OVER (PARTITION BY sku_num, store_code ORDER BY week_start ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS qty_sum_sum,
               DATEDIFF(week_start, LAG(week_start, 1) OVER w) AS week_start_lagdiff1,
               AVG(net_amount_sum) OVER (PARTITION BY sku_num, store_code ORDER BY week_start ROWS BETWEEN 3 PRECEDING AND CURRENT ROW) AS r4_net_amount_sum_avg,
               RANK() OVER (PARTITION BY store_code, week_start ORDER BY net_amount_sum DESC) AS rank,
               DENSE_RANK() OVER (PARTITION BY store_code, week_start ORDER BY net_amount_sum DESC) AS dense_rank,
               CONCAT(YEAR(DATE_ADD(week_start, 3)), '-W', LPAD(WEEKOFYEAR(week_start), 2, '0')) AS week
        FROM p_group_calc
        WINDOW w AS (PARTITION BY sku_num, store_code ORDER BY week_start)""",
                 wcols + ["net_amount_sum_lag1", "net_amount_sum_lag2", "net_amount_sum_lag52", "net_amount_sum_lead1",
                          "qty_sum_sum", "week_start_lagdiff1", "r4_net_amount_sum_avg", "rank", "dense_rank", "week"],
                 desc="Window (ISO week label)")
    s.output("out_weekly_demand_features", win, "weekly_demand_features")

    s28 = s.sql("sql_store_28d", [src_sc, env], """
        WITH cal AS (
          SELECT EXPLODE(SEQUENCE(to_date(min_order_date), to_date(analysis_end), INTERVAL 1 DAY)) AS day FROM env_config),
        stores AS (SELECT DISTINCT store_code FROM src_sales_clean)
        SELECT s.store_code, c.day,
               COALESCE(SUM(x.net_amount), 0) AS net_28d,
               COUNT(DISTINCT x.order_id) AS orders_28d,
               COUNT(DISTINCT x.sku_num) AS skus_28d
        FROM stores s
        CROSS JOIN cal c
        LEFT JOIN src_sales_clean x
               ON x.store_code = s.store_code AND x.day BETWEEN DATE_SUB(c.day, 27) AND c.day
        GROUP BY s.store_code, c.day""", ["store_code", "day", "net_28d", "orders_28d", "skus_28d"],
                desc="Rolling 28-day KPIs (partition dependency manual: all days built)")
    s.output("out_store_28d", s28, "store_28d")

    # F7: FILTER split as a chain: each rule reads the excluded port of the previous rule (first match wins)
    f_web = s.filter("split_web", anti, "channel = 'WEB'", "Split rule 1", version="3.0.0")
    f_store = s.filter("split_store", {"node": f_web, "output_port": "excluded_data"},
                       "channel = 'STORE' OR channel = 'DRIVE'", "Split rule 2 (excluded of rule 1)", version="3.0.0")
    f_big = s.filter("split_big", {"node": f_store, "output_port": "excluded_data"}, "net_amount >= 40", "Split rule 3", version="3.0.0")
    s.output("out_split_web", f_web, "split_web")
    s.output("out_split_store", f_store, "split_store")
    s.output("out_split_big", f_big, "split_big")
    s.output("out_split_other", {"node": f_big, "output_port": "excluded_data"}, "split_other")
    # the excluded port is consumed by the output node above; the default output is the remainder

    base = ["order_id", "line_no", "store_code", "sku_num", "day", "channel", "net_amount"]
    # F8: Stack with DSS origin mapping values and combine@2.0.0 (UNION ALL, by name)
    st_w = s.transform("p_stack_web", f_web, keep=base, add=["'WEB_SPLIT' AS source_split"], desc="Stack input alignment")
    st_s = s.transform("p_stack_store", f_store, keep=base, add=["'STORE_SPLIT' AS source_split"], desc="Stack input alignment")
    cmb = s.combine("combine_stack", [st_w, st_s], base + ["source_split"], desc="Stack: UNION ALL by name",
                    operator="UNION", quantifier="ALL", union_by_name=True)
    s.output("out_channel_stack", cmb, "channel_stack")

    tr = s.filter("split_train", anti, "PMOD(XXHASH64(order_id, line_no), 100) < 80", "RANDOM split -> hash (not DSS seeded)")
    ho = s.filter("split_holdout", anti, "PMOD(XXHASH64(order_id, line_no), 100) >= 80", "RANDOM split -> hash")
    s.output("out_train_sales", tr, "train_sales")
    s.output("out_holdout_sales", ho, "holdout_sales")

    tn = s.sql("sql_topn_store_week", [gc], """
        SELECT *, ROW_NUMBER() OVER (PARTITION BY store_code, week_start ORDER BY net_amount_sum DESC, sku_num ASC) AS top_rank
        FROM p_group_calc
        QUALIFY ROW_NUMBER() OVER (PARTITION BY store_code, week_start ORDER BY net_amount_sum DESC, sku_num ASC) <= 3""",
               wcols + ["top_rank"], desc="Top N per group")
    s.output("out_top_skus_per_store", tn, "top_skus_per_store")
    sa = s.filter("sample_audit", gc, "PMOD(XXHASH64(sku_num, store_code, week_start), 100) < 5", "Sample -> hash (not DSS seeded)")
    s.output("out_sample_audit", sa, "sample_audit")
    return s.write()


# ============================================================ Z3 Publish
def build_z3():
    s = Spec("z3_publish", "# DEMAND_PLANNING / Publish (fixed)\nPandas EWM baseline (python), store x week rollup "
                           "(aggregate, visual), Snowflake promo SQL rewritten.")
    src_w = s.table("src_weekly_store_sku", "weekly_store_sku", [])
    src_e = s.table("src_sales_enriched", "sales_enriched", [])
    s.env("env_config")
    fc_cols = ["sku_num", "store_code", "week_start", "net_amount_sum", "net_lag1", "roll4_prev", "forecast_ewm", "abs_err"]
    bf = s.py("baseline_forecast", [src_w], """import math
import pandas as pd
pdf = data[0].toPandas()
pdf["week_start"] = pd.to_datetime(pdf["week_start"])
pdf = pdf.sort_values(["store_code", "sku_num", "week_start"])
alpha = 0.3
g = pdf.groupby(["store_code", "sku_num"])["net_amount_sum"]
pdf["net_lag1"] = g.shift(1)
pdf["roll4_prev"] = g.transform(lambda x: x.rolling(4, min_periods=1).mean().shift(1))
pdf["forecast_ewm"] = g.transform(lambda x: x.ewm(alpha=alpha, adjust=False).mean().shift(1))
pdf["abs_err"] = (pdf["net_amount_sum"] - pdf["forecast_ewm"]).abs()
out = pdf[["sku_num", "store_code", "week_start", "net_amount_sum", "net_lag1", "roll4_prev", "forecast_ewm", "abs_err"]].astype(object)
out = out.where(pd.notnull(out), None)
out["week_start"] = [w.date() for w in pd.to_datetime(out["week_start"])]
schema = ("sku_num INT, store_code STRING, week_start DATE, net_amount_sum DOUBLE, net_lag1 DOUBLE, "
          "roll4_prev DOUBLE, forecast_ewm DOUBLE, abs_err DOUBLE")
result = spark.createDataFrame(out.values.tolist(), schema)
""", fc_cols, desc="pandas EWM (no SQL form) -> python operator; NaN -> NULL; explicit schema")
    s.output("out_baseline_forecast", bf, "baseline_forecast")
    rl = s.agg("aggregate_store_week_rollup", src_w, ["store_code", "week_start"], [
        ("SUM", "net_amount_sum", "net_total"), ("COUNT_DISTINCT", "sku_num", "skus"),
        ("AVG", "net_amount_sum", "avg_net_per_sku"), ("MAX", "has_promo", "any_promo")],
        desc="PySpark groupBy -> aggregate@2.0.0 (visual)")
    s.output("out_store_week_rollup", rl, "store_week_rollup")
    pl = s.sql("sql_promo_lift", [src_e, "env_config"], """
        WITH wk AS (
          SELECT sku_num, store_code, week_start,
                 CAST(SUM(net_amount) AS DECIMAL(12,2)) AS net_week,
                 MAX(promo_flag) AS promo_any
          FROM src_sales_enriched
          GROUP BY sku_num, store_code, week_start)
        SELECT sku_num, week_start, store_code, net_week,
               IF(promo_any = 1, 'PROMO', 'REGULAR') AS price_mode,
               CAST(DATEADD(day, 6, week_start) AS DATE) AS week_end,
               snapshot_label
        FROM wk CROSS JOIN env_config
        QUALIFY ROW_NUMBER() OVER (PARTITION BY sku_num, week_start ORDER BY net_week DESC, store_code) = 1""",
               ["sku_num", "week_start", "store_code", "net_week", "price_mode", "week_end", "snapshot_label"],
               desc="Snowflake SQL rewritten; week_end cast to DATE")
    s.output("out_promo_lift", pl, "promo_lift")
    return s.write()


if __name__ == "__main__":
    for f in (build_z1(), build_z2(), build_z3()):
        print("wrote", f)
