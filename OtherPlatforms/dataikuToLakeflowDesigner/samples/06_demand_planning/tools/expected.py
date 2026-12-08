#!/usr/bin/env python3
"""Independent reference implementation of the DEMAND_PLANNING flow with DSS semantics.
Reads the RAW csv files in DATA_DIR (not the Designer output) and writes expected/<target>.csv.
Usage: expected.py DATA_DIR OUT_DIR

Semantic decisions (each one is a potential trap, see LEARNINGS.md):
  - DSS TRIM/TO_UPPER are applied before FilterOnValue/FindReplace/Distinct/joins; joins compare exact strings.
  - FilterOnValue SUBSTRING / PATTERN with LOWERCASE normalization: pattern is matched on lower(value).
  - FindReplace (12 pairs, FULL_STRING, LOWERCASE) keeps unmatched values unchanged; FillEmpty fills NULL and ''.
  - DateParser tries formats in order; strings with an explicit zone (Z / +hh:mm) are converted to Europe/Berlin wall time.
  - DateDifference DAYS = trunc(elapsed seconds / 86400) (NOT calendar-date difference).
  - round(x) = Java Math.round = floor(x + 0.5); net = round((qty*unit - disc)*100)/100 in double arithmetic.
  - datePart dayofweek is ISO (Mon=1..Sun=7).
  - Join maxMatches=1 on a non-equi promo window: lowest promo_id wins when windows overlap.
  - Group concat keeps every value (duplicates included) in the order of the input, which is sorted by (sale_ts, order_id, line_no).
  - Group first/last follow the same input order. stddev is sample stddev, null for n < 2.
  - Window lag/lead/cumsum/frame are ROW based within the partition (no calendar gaps filled).
  - Week labels: ISO year + ISO week ('YYYY-Www'), not calendar year.
  - Pivot count = number of rows (including rows with a NULL amount); pivot sum ignores NULL, null when all NULL.
  - Top N per group: ties broken by sku_num ascending.
  - Split FILTER: first matching rule wins; default = remainder.
  - Partitioned store_28d: window [day-27, day] inclusive, one row per store and calendar day (zero when no sales).
  - Pandas baseline: groupby(store, sku).shift(1); rolling(4, min_periods=1).mean().shift(1); ewm(alpha=0.3, adjust=False).mean().shift(1).
  - Snowflake SUM(...)::NUMBER(12,2) rounds half-up.
RANDOM split and Sample/Filter (seeded in DSS) cannot be reproduced bit-for-bit; only their row counts are emitted to props.json.
"""
import csv
import datetime as dt
import math
import os
import re
import statistics
import sys
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from zoneinfo import ZoneInfo

BERLIN = ZoneInfo("Europe/Berlin")
START, END = dt.date(2025, 1, 1), dt.date(2026, 11, 30)
DAYS = [START + dt.timedelta(i) for i in range((END - START).days + 1)]
SNAPSHOT_LABEL = "FY27"
ALPHA = 0.3
BIG_BASKET = 40.0
CHANNEL_MAP = {"web": "WEB", "online": "WEB", "app": "WEB", "mobile": "WEB", "store": "STORE", "kiosk": "STORE",
               "pos": "STORE", "drive": "DRIVE", "delivery": "DELIVERY", "b2b": "B2B", "catering": "B2B", "call": "CALL"}
assert len(CHANNEL_MAP) == 12
CH_VALUES = ["WEB", "STORE", "DRIVE", "DELIVERY", "B2B", "CALL", "pickup", "UNKNOWN"]
SKU_PAT = re.compile(r"\s*sku-\d{5}\s*", re.I)


def read(d, name):
    with open(os.path.join(d, name), newline="") as f:
        return list(csv.DictReader(f))


def blank(s):
    return s is None or s.strip() == ""


def parse_local(s):
    """DateParser with formats [yyyy-MM-dd HH:mm:ss, dd.MM.yyyy HH:mm, yyyy-MM-dd'T'HH:mm:ssXXX], tz Europe/Berlin."""
    if blank(s):
        return None
    for fn in (
        lambda v: dt.datetime.strptime(v, "%Y-%m-%d %H:%M:%S"),
        lambda v: dt.datetime.strptime(v, "%d.%m.%Y %H:%M"),
        lambda v: dt.datetime.strptime(v, "%Y-%m-%dT%H:%M:%S%z").astimezone(BERLIN).replace(tzinfo=None),
    ):
        try:
            return fn(s)
        except ValueError:
            continue
    return None


def parse_receipt(s):
    if blank(s):
        return None
    try:
        return dt.datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def fts(t):
    return None if t is None else t.strftime("%Y-%m-%d %H:%M:%S")


def fd(d):
    return None if d is None else d.isoformat()


def iso_week_label(d):
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def dec2(x):
    if x is None:
        return None
    return float(Decimal(repr(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


# ----------------------------------------------------------------------------- Z1
def build_stores_clean(stores_raw):
    out = []
    for r in stores_raw:
        active = (r["active_flag"] or "").strip().upper()
        if active == "":
            active = "N"
        out.append({"store_code": r["store_code"].strip().upper(), "store_name": r["store_name"],
                    "region": r["region"], "format": r["format"], "open_date": r["open_date"],
                    "active_flag": active})
    return out


def build_stores_dedup(stores_clean):
    cnt = defaultdict(int)
    keyed = {}
    for r in stores_clean:
        k = tuple(r[c] for c in ["store_code", "store_name", "region", "format", "open_date", "active_flag"])
        cnt[k] += 1
        keyed[k] = r
    out = []
    for k, n in cnt.items():
        row = dict(zip(["store_code", "store_name", "region", "format", "open_date", "active_flag"], k))
        row["count"] = n
        out.append(row)
    return out


def build_sales_clean(rows):
    out = []
    for r in rows:
        store = r["store_code"].strip().upper()
        sku_raw = r["sku_raw"].strip()
        chan = (r["channel"] or "").strip()
        status = r["status"].strip()
        if "complet" not in status.lower():          # FilterOnValue SUBSTRING, LOWERCASE
            continue
        if not SKU_PAT.fullmatch(sku_raw):            # FilterOnValue PATTERN, LOWERCASE
            continue
        sku_num = int(re.search(r"(\d{5})", sku_raw).group(1))
        chan_m = CHANNEL_MAP.get(chan.lower(), chan)  # FindReplace, LOWERCASE match, unmatched kept
        if chan_m == "":                              # FillEmptyWithValue
            chan_m = "UNKNOWN"
        parts = store.split("-")
        region, store_num = (parts[0], parts[1]) if len(parts) == 2 else (None, None)
        sale = parse_local(r["sale_ts"])
        if sale is None:                              # RemoveRowsOnEmpty on sale_ts
            continue
        receipt = parse_receipt(r["receipt_ts"])
        days_to = None
        if receipt is not None:
            days_to = int((receipt - sale).total_seconds() / 86400)   # trunc toward zero
        qty = 0 if blank(r["qty"]) else int(r["qty"])
        unit = float(r["unit_price"])
        has_disc = 0 if blank(r["discount_amt"]) else 1          # isBlank before the fill
        disc = 0.0 if blank(r["discount_amt"]) else float(r["discount_amt"])
        net = math.floor((qty * unit - disc) * 100 + 0.5) / 100
        promo = "NONE" if blank(r["promo_code"]) else r["promo_code"]
        day = sale.date()
        dow = day.isoweekday()
        row = {
            "order_id": r["order_id"], "line_no": int(r["line_no"]), "store_code": store,
            "region_code": region, "store_num": store_num, "sku_num": sku_num, "channel": chan_m,
            "sale_ts": fts(sale), "receipt_ts": fts(receipt), "days_to_receipt": days_to,
            "day": fd(day), "qty": qty, "unit_price": unit, "discount_amt": disc, "has_disc": has_disc,
            "net_amount": net, "promo_code": promo, "dow_iso": dow,
            "week_start": fd(day - dt.timedelta(days=dow - 1)), "is_weekend": 1 if dow >= 6 else 0,
            "sku_prefix": sku_raw[0:3],
            "tender_cash": None if blank(r["tender_cash"]) else float(r["tender_cash"]),
            "tender_card": None if blank(r["tender_card"]) else float(r["tender_card"]),
        }
        for v in CH_VALUES:
            row[f"ch_{v}"] = 1 if chan_m == v else 0
        row["_sale"] = sale
        out.append(row)
    return out


def build_tender_pivot(sc):
    sums, cnts = defaultdict(dict), defaultdict(lambda: defaultdict(int))
    keys, seen = [], set()
    for r in sc:
        k = (r["store_code"], r["day"])
        if k not in seen:
            seen.add(k)
            keys.append(k)
        for tt, col in (("tender_cash", "tender_cash"), ("tender_card", "tender_card")):
            cnts[k][tt] += 1
            v = r[col]
            if v is not None:
                sums[k][tt] = sums[k].get(tt, 0.0) + v
    out = []
    for k in keys:
        row = {"store_code": k[0], "day": k[1]}
        for tt in ("tender_cash", "tender_card"):
            row[f"{tt}_tender_amount_sum"] = sums[k].get(tt)
        for tt in ("tender_cash", "tender_card"):
            row[f"{tt}_count"] = cnts[k][tt]
        out.append(row)
    return out


def build_distinct_sku_channel(sc):
    c = defaultdict(int)
    for r in sc:
        c[(r["sku_num"], r["channel"])] += 1
    return [{"sku_num": k[0], "channel": k[1], "count": n} for k, n in sorted(c.items())]


# ----------------------------------------------------------------------------- Z2
def build_sales_enriched(sc, stores_dedup, products, promos):
    active = {r["store_code"]: r for r in stores_dedup if r["active_flag"] == "Y"}
    prod = {}
    for p in products:
        prod.setdefault(int(p["sku_num"]), p)            # sku 7 exact duplicate
    out = []
    for r in sc:
        if r["qty"] == 0:                                # pre-filter qty <> 0
            continue
        row = dict(r)
        s = active.get(r["store_code"])
        row["store_name"] = s["store_name"] if s else None
        row["format"] = s["format"] if s else None
        p = prod.get(r["sku_num"])
        row["product_name"] = p["product_name"] if p else None
        row["category"] = p["category"] if p else None
        row["list_price"] = float(p["list_price"]) if p else None
        row["brand"] = p["brand"] if p else None
        cands = [q for q in promos if q["sku"] == r["sku_num"] and q["start"] <= dt.date.fromisoformat(r["day"]) <= q["end"]]
        pick = min(cands, key=lambda q: q["id"]) if cands else None   # maxMatches 1 => lowest promo_id
        row["promo_id"] = pick["id"] if pick else None
        row["promo_type"] = pick["type"] if pick else None
        row["promo_pct"] = pick["pct"] if pick else None
        row["price_gap"] = None if row["list_price"] is None else r["unit_price"] - row["list_price"]
        row["promo_flag"] = 0 if pick is None else 1
        out.append(row)
    return out


def build_sales_open(se, closed):
    cl = set(closed)
    return [r for r in se if (r["store_code"], r["day"]) not in cl]


def build_weekly(so):
    srt = sorted(so, key=lambda r: (r["_sale"], r["order_id"], r["line_no"]))   # Sort recipe
    groups = defaultdict(list)
    for r in srt:
        groups[(r["sku_num"], r["store_code"], r["week_start"])].append(r)
    out = []
    for k, rows in groups.items():
        nets = [r["net_amount"] for r in rows]
        net_sum = sum(nets)
        if not net_sum > 0:                              # post-filter
            continue
        qtys = [r["qty"] for r in rows]
        concat = "|".join(r["promo_code"] for r in rows)
        qty_sum = sum(qtys)
        out.append({
            "sku_num": k[0], "store_code": k[1], "week_start": k[2],
            "net_amount_sum": net_sum, "net_amount_avg": sum(nets) / len(nets),
            "net_amount_stddev": statistics.stdev(nets) if len(nets) > 1 else None,
            "qty_sum": qty_sum, "qty_max": max(qtys), "qty_min": min(qtys),
            "unit_price_first": rows[0]["unit_price"], "channel_last": rows[-1]["channel"],
            "order_id_distinct": len({r["order_id"] for r in rows}), "count": len(rows),
            "promo_code_concat": concat, "has_promo": 0 if concat == "NONE" else 1,
            "net_per_unit": 0 if qty_sum == 0 else net_sum / qty_sum,
        })
    out.sort(key=lambda r: (r["sku_num"], r["store_code"], r["week_start"]))
    return out


def build_window_weekly(wk):
    series = defaultdict(list)
    for r in wk:
        series[(r["sku_num"], r["store_code"])].append(r)
    out = []
    for k, rows in series.items():
        rows.sort(key=lambda r: r["week_start"])
        vals = [r["net_amount_sum"] for r in rows]
        run = 0
        for i, r in enumerate(rows):
            run_q = sum(x["qty_sum"] for x in rows[: i + 1])
            lo = max(0, i - 3)
            r4 = sum(vals[lo: i + 1]) / (i + 1 - lo)
            ws = dt.date.fromisoformat(r["week_start"])
            prev_ws = dt.date.fromisoformat(rows[i - 1]["week_start"]) if i >= 1 else None
            o = dict(r)
            o["net_amount_sum_lag1"] = vals[i - 1] if i >= 1 else None
            o["net_amount_sum_lag2"] = vals[i - 2] if i >= 2 else None
            o["net_amount_sum_lag52"] = vals[i - 52] if i >= 52 else None
            o["net_amount_sum_lead1"] = vals[i + 1] if i + 1 < len(vals) else None
            o["qty_sum_sum"] = run_q
            o["week_start_lagdiff1"] = (ws - prev_ws).days if prev_ws else None
            o["r4_net_amount_sum_avg"] = r4
            o["week"] = iso_week_label(ws)
            out.append(o)
    # rank within (store, week) by net desc, ties share rank
    by_sw = defaultdict(list)
    for o in out:
        by_sw[(o["store_code"], o["week_start"])].append(o)
    for grp in by_sw.values():
        for o in grp:
            v = o["net_amount_sum"]
            o["rank"] = 1 + sum(1 for x in grp if x["net_amount_sum"] > v)
            o["dense_rank"] = 1 + len({x["net_amount_sum"] for x in grp if x["net_amount_sum"] > v})
    out.sort(key=lambda r: (r["sku_num"], r["store_code"], r["week_start"]))
    return out


def build_store_28d(sc):
    by = defaultdict(list)
    stores = set()
    for r in sc:
        by[(r["store_code"], dt.date.fromisoformat(r["day"]))].append(r)
        stores.add(r["store_code"])
    out = []
    for s in sorted(stores):
        for d in DAYS:
            rows = []
            for back in range(28):
                rows += by.get((s, d - dt.timedelta(days=back)), [])
            out.append({"store_code": s, "day": d.isoformat(),
                        "net_28d": sum(r["net_amount"] for r in rows),
                        "orders_28d": len({r["order_id"] for r in rows}),
                        "skus_28d": len({r["sku_num"] for r in rows})})
    return out


def split_rules(so):
    web, store, big, other = [], [], [], []
    for r in so:
        if r["channel"] == "WEB":
            web.append(r)
        elif r["channel"] in ("STORE", "DRIVE"):
            store.append(r)
        elif r["net_amount"] >= BIG_BASKET:
            big.append(r)
        else:
            other.append(r)
    return web, store, big, other


def build_stack_channel(web, store):
    cols = ["order_id", "line_no", "store_code", "sku_num", "day", "channel", "net_amount"]
    out = []
    for name, rows, origin in (("split_web", web, "WEB_SPLIT"), ("split_store", store, "STORE_SPLIT")):
        for r in rows:
            o = {c: r[c] for c in cols}
            o["source_split"] = origin
            out.append(o)
    return out


def build_topn(wk):
    groups = defaultdict(list)
    for r in wk:
        groups[(r["store_code"], r["week_start"])].append(r)
    out = []
    for grp in groups.values():
        grp.sort(key=lambda r: (-r["net_amount_sum"], r["sku_num"]))
        for i, r in enumerate(grp[:3]):
            o = dict(r)
            o["top_rank"] = i + 1
            out.append(o)
    out.sort(key=lambda r: (r["store_code"], r["week_start"], r["top_rank"]))
    return out


# ----------------------------------------------------------------------------- Z3
def build_baseline(wk):
    series = defaultdict(list)
    for r in wk:
        series[(r["store_code"], r["sku_num"])].append(r)
    out = []
    for k, rows in series.items():
        rows.sort(key=lambda r: r["week_start"])
        xs = [r["net_amount_sum"] for r in rows]
        ewm = []
        for i, x in enumerate(xs):
            ewm.append(x if i == 0 else (1 - ALPHA) * ewm[-1] + ALPHA * x)
        for i, r in enumerate(rows):
            lag1 = xs[i - 1] if i >= 1 else None
            roll = (sum(xs[max(0, i - 4): i]) / len(xs[max(0, i - 4): i])) if i >= 1 else None
            fc = ewm[i - 1] if i >= 1 else None
            out.append({"sku_num": r["sku_num"], "store_code": r["store_code"], "week_start": r["week_start"],
                        "net_amount_sum": r["net_amount_sum"], "net_lag1": lag1, "roll4_prev": roll,
                        "forecast_ewm": fc, "abs_err": None if fc is None else abs(r["net_amount_sum"] - fc)})
    out.sort(key=lambda r: (r["store_code"], r["sku_num"], r["week_start"]))
    return out


def build_store_week_rollup(wk):
    g = defaultdict(list)
    for r in wk:
        g[(r["store_code"], r["week_start"])].append(r)
    out = []
    for k, rows in sorted(g.items()):
        nets = [r["net_amount_sum"] for r in rows]
        out.append({"store_code": k[0], "week_start": k[1], "net_total": sum(nets),
                    "skus": len({r["sku_num"] for r in rows}), "avg_net_per_sku": sum(nets) / len(nets),
                    "any_promo": max(r["has_promo"] for r in rows)})
    return out


def build_promo_lift(se):
    g = defaultdict(lambda: {"net": 0.0, "promo": 0})
    for r in se:
        k = (r["sku_num"], r["store_code"], r["week_start"])
        g[k]["net"] += r["net_amount"]
        g[k]["promo"] = max(g[k]["promo"], r["promo_flag"])
    best = {}
    for (sku, store, wk), v in g.items():
        net = dec2(v["net"])
        key = (sku, wk)
        cand = (-net, store)
        if key not in best or cand < best[key][0]:
            best[key] = (cand, {"sku_num": sku, "week_start": wk, "store_code": store, "net_week": net,
                                "price_mode": "PROMO" if v["promo"] == 1 else "REGULAR",
                                "week_end": (dt.date.fromisoformat(wk) + dt.timedelta(days=6)).isoformat(),
                                "snapshot_label": SNAPSHOT_LABEL})
    return sorted((v[1] for v in best.values()), key=lambda r: (r["sku_num"], r["week_start"]))


# ----------------------------------------------------------------------------- output
def write(out, name, rows, cols):
    path = os.path.join(out, name + ".csv")
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in rows:
            vals = []
            for c in cols:
                v = r.get(c)
                if v is None:
                    vals.append("")
                elif isinstance(v, float):
                    vals.append(repr(v))
                else:
                    vals.append(str(v))
            w.writerow(vals)
    return len(rows)


def main(data, out):
    os.makedirs(out, exist_ok=True)
    stores_raw = read(data, "stores_raw.csv")
    products = read(data, "products_curated.csv")
    promos_raw = read(data, "promo_calendar.csv")
    closed_raw = read(data, "closed_store_days.csv")
    sales_raw = read(data, "sales_raw.csv")

    promos = [{"id": int(p["promo_id"]), "sku": int(p["sku_num"]), "start": dt.date.fromisoformat(p["promo_start"]),
               "end": dt.date.fromisoformat(p["promo_end"]), "type": p["promo_type"], "pct": float(p["promo_pct"])}
              for p in promos_raw]
    closed = [(c["store_code"], c["closed_day"]) for c in closed_raw]   # exact keys: trailing space never matches

    stores_clean = build_stores_clean(stores_raw)
    stores_dedup = build_stores_dedup(stores_clean)
    sc = build_sales_clean(sales_raw)
    tender = build_tender_pivot(sc)
    dsc = build_distinct_sku_channel(sc)
    se = build_sales_enriched(sc, stores_dedup, products, promos)
    so = build_sales_open(se, closed)
    wk = build_weekly(so)
    wf = build_window_weekly(wk)
    s28 = build_store_28d(sc)
    web, store, big, other = split_rules(so)
    stack = build_stack_channel(web, store)
    topn = build_topn(wk)
    base = build_baseline(wk)
    rollup = build_store_week_rollup(wk)
    lift = build_promo_lift(se)

    sales_cols = ["order_id", "line_no", "store_code", "region_code", "store_num", "sku_num", "channel", "sale_ts",
                  "receipt_ts", "days_to_receipt", "day", "qty", "unit_price", "discount_amt", "has_disc", "net_amount",
                  "promo_code", "dow_iso", "week_start", "is_weekend", "sku_prefix", "tender_cash", "tender_card"] + \
                 [f"ch_{v}" for v in CH_VALUES]
    wk_cols = ["sku_num", "store_code", "week_start", "net_amount_sum", "net_amount_avg", "net_amount_stddev",
               "qty_sum", "qty_max", "qty_min", "unit_price_first", "channel_last", "order_id_distinct", "count",
               "promo_code_concat", "has_promo", "net_per_unit"]
    se_cols = sales_cols + ["store_name", "format", "product_name", "category", "list_price", "brand", "promo_id",
                            "promo_type", "promo_pct", "price_gap", "promo_flag"]
    counts = {}
    counts["sales_clean"] = write(out, "sales_clean", sc, sales_cols)
    counts["tender_pivot"] = write(out, "tender_pivot", tender, ["store_code", "day", "tender_cash_tender_amount_sum",
                                                               "tender_card_tender_amount_sum", "tender_cash_count", "tender_card_count"])
    counts["stores_dedup"] = write(out, "stores_dedup", stores_dedup, ["store_code", "store_name", "region", "format",
                                                                       "open_date", "active_flag", "count"])
    counts["distinct_sku_channel"] = write(out, "distinct_sku_channel", dsc, ["sku_num", "channel", "count"])
    counts["sales_enriched"] = write(out, "sales_enriched", se, se_cols)
    counts["sales_open"] = write(out, "sales_open", so, se_cols)
    counts["weekly_store_sku"] = write(out, "weekly_store_sku", wk, wk_cols)
    counts["weekly_demand_features"] = write(out, "weekly_demand_features", wf, wk_cols + [
        "net_amount_sum_lag1", "net_amount_sum_lag2", "net_amount_sum_lag52", "net_amount_sum_lead1", "qty_sum_sum",
        "week_start_lagdiff1", "r4_net_amount_sum_avg", "rank", "dense_rank", "week"])
    counts["store_28d"] = write(out, "store_28d", s28, ["store_code", "day", "net_28d", "orders_28d", "skus_28d"])
    counts["split_web"] = write(out, "split_web", web, se_cols)
    counts["split_store"] = write(out, "split_store", store, se_cols)
    counts["split_big"] = write(out, "split_big", big, se_cols)
    counts["split_other"] = write(out, "split_other", other, se_cols)
    counts["channel_stack"] = write(out, "channel_stack", stack, ["order_id", "line_no", "store_code", "sku_num", "day",
                                                                  "channel", "net_amount", "source_split"])
    counts["top_skus_per_store"] = write(out, "top_skus_per_store", topn, wk_cols + ["top_rank"])
    counts["baseline_forecast"] = write(out, "baseline_forecast", base, ["sku_num", "store_code", "week_start",
                                                                         "net_amount_sum", "net_lag1", "roll4_prev",
                                                                         "forecast_ewm", "abs_err"])
    counts["store_week_rollup"] = write(out, "store_week_rollup", rollup, ["store_code", "week_start", "net_total",
                                                                           "skus", "avg_net_per_sku", "any_promo"])
    counts["promo_lift"] = write(out, "promo_lift", lift, ["sku_num", "week_start", "store_code", "net_week",
                                                           "price_mode", "week_end", "snapshot_label"])
    # non-reproducible DSS random operators: only counts (property checks)
    props = {"sales_open_rows": len(so), "holdout_fraction_target": 0.20, "sample_fraction_target": 0.05}
    with open(os.path.join(out, "props.txt"), "w") as f:
        for k, v in props.items():
            f.write(f"{k}={v}\n")
    for k, v in counts.items():
        print(f"{k:28s} {v}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
