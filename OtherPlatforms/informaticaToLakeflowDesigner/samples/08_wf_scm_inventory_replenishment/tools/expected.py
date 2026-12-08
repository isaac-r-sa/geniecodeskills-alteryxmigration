#!/usr/bin/env python3
"""Independent reference implementation of wf_SCM_INVENTORY_REPLENISHMENT with PowerCenter semantics.
Reads ../data only (never the Designer output). Writes ../expected/<target>.csv for 11 targets.
Semantics decided up front (see LEARNINGS.md 'assumptions'):
  * Dynamic lookup cache: rows processed in feed_seq order; cache starts as the target table; a valid row whose
    compare-ports equal the cached row -> NewLookupRow 0 (no-op), else 1 (insert) / 2 (update) and the cache is updated.
  * Joiner Detail Outer (J1): keeps every MASTER row (master = yesterday). Joiner Master Outer (J2): keeps every DETAIL row.
  * Lookup range (supplier): all matches, cache order supplier_code, valid_from ASC, Use First Value -> first.
  * Lookup SQL override (location): WHERE active_flag='Y' ORDER BY loc_code, effective_from DESC, Use First Value.
  * Variable ports: previous row of the same SKU+location in snapshot order (missing days are not filled).
  * Rank: ties share a rank; all rows whose RANK() <= N are returned (inclusive).
  * MEDIAN / PERCENTILE(…, 90) : exact decimal median; percentile linear interpolation over non-null values.
  * ROUND: half away from zero (Decimal ROUND_HALF_UP on positive/negative values)."""
import csv, datetime as dt, glob, os, re, xml.etree.ElementTree as ET
from decimal import Decimal, ROUND_HALF_UP, ROUND_DOWN, InvalidOperation
from fractions import Fraction
HERE = os.path.dirname(os.path.abspath(__file__))
D = os.path.join(HERE, "..", "data")
E = os.path.join(HERE, "..", "expected")
os.makedirs(E, exist_ok=True)
LOAD_DATE = dt.date(2026, 12, 7)
YEST = LOAD_DATE - dt.timedelta(days=1)
MIN_ASN_ROWS = 100  # $$WF_MIN_ASN_ROWS, decision gate (checked in the workflow, not here)


def read(name):
    with open(os.path.join(D, name), newline="") as f:
        return list(csv.DictReader(f))


def write(name, header, rows):
    with open(os.path.join(E, name + ".csv"), "w", newline="") as f:
        cw = csv.writer(f)
        cw.writerow(header)
        for r in rows:
            cw.writerow(["" if v is None else v for v in r])
    print(f"{name}: {len(rows)} rows")


def rnd2(x):
    return None if x is None else Decimal(x).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def add_months(d, n):
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    nxt = dt.date(y + (m // 12), m % 12 + 1, 1)
    last = (nxt - dt.timedelta(days=1)).day
    return dt.date(y, m, min(d.day, last))


def dec_or_none(s):
    try:
        return Decimal(s.strip())
    except (InvalidOperation, AttributeError):
        return None


# ================================================================== M1 m_ASN_XML_LOAD
def parse_date(s):
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y%m%d"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


stg, asn_reject = [], []
asn_files = sorted(glob.glob(os.path.join(D, "asn", "*.xml")))
asn_headers = {}
for path in asn_files:
    root = ET.parse(path).getroot()
    h = root.find("Header")
    asn_no = h.findtext("AsnNo").strip()
    sup = h.findtext("SupplierCode").strip().upper()
    loc = h.findtext("LocCode").strip().zfill(4)
    ship_raw = h.findtext("ShipDate")
    ship_d = parse_date(ship_raw.strip())
    ship_ts = dt.datetime.strptime(h.findtext("ShipTs"), "%Y-%m-%d %H:%M:%S")
    rec_ts = dt.datetime.strptime(h.findtext("ReceiptTs"), "%Y-%m-%d %H:%M:%S")
    lines = root.find("Lines")
    for ln, line in enumerate(lines.findall("Line") if lines is not None else [], start=1):
        sku_raw = line.findtext("Sku") or ""
        qty_raw = line.findtext("Qty") or ""
        unit_raw = line.findtext("UnitCode") or ""
        sku = sku_raw.strip().replace("_", "-").upper()
        q = dec_or_none(qty_raw)
        if ship_d is None:
            reason = "BAD_SHIP_DATE"
        elif not re.fullmatch(r"SKU-[0-9]{5}", sku):
            reason = "BAD_SKU"
        elif q is None or q <= 0 or q != q.to_integral_value():
            reason = "BAD_QTY"
        else:
            reason = None
        if reason:
            asn_reject.append([asn_no, ln, sku_raw, qty_raw, ship_raw, reason])
        else:
            unit = unit_raw.strip().upper() or "EA"
            stg.append([asn_no, ln, sup, loc, ship_d.isoformat(), ship_ts.strftime("%Y-%m-%d %H:%M:%S"),
                        rec_ts.strftime("%Y-%m-%d %H:%M:%S"), sku, int(q), unit])
    asn_headers[asn_no] = sup
write("stg_asn_line", ["asn_no", "line_no", "supplier_code", "loc_code", "ship_date", "ship_ts", "receipt_ts",
                       "sku_key", "qty", "unit_code"], stg)
write("asn_reject", ["asn_no", "line_no", "sku_raw", "qty_raw", "ship_date_raw", "reject_reason"], asn_reject)
print("ASN lines in files:", sum(1 for _ in stg) + len(asn_reject), "| valid:", len(stg), "| rejected:", len(asn_reject))

# ================================================================== M2 m_PRODUCT_DYN_CACHE
seed = read("dim_product_seed.csv")
cache = {}
for r in seed:
    cache[r["product_key"]] = dict(product_name=r["product_name"], category=r["category"], brand=r["brand"],
                                   unit_cost=Decimal(r["unit_cost"]).quantize(Decimal("0.01")), upc=r["upc"],
                                   status=r["status"], last_feed_seq=int(r["last_feed_seq"]))
feed = read("product_feed.csv")
prod_reject, applied = [], {"INSERT": 0, "UPDATE": 0, "NOCHANGE": 0}
for r in sorted(feed, key=lambda x: int(x["feed_seq"])):
    seq = int(r["feed_seq"])
    key = r["sku_raw"].strip().upper()
    upc = r["upc_raw"].strip()
    cost_d = dec_or_none(r["unit_cost_raw"])
    if not re.fullmatch(r"SKU-[0-9]{5}", key):
        reason = "BAD_SKU"
    elif not re.fullmatch(r"[0-9]{12,13}", upc):
        reason = "BAD_UPC"
    elif cost_d is None or cost_d < 0:
        reason = "BAD_COST"
    else:
        reason = None
    if reason:
        prod_reject.append([seq, r["sku_raw"], r["product_name_raw"], r["category_raw"], r["brand_raw"],
                            r["unit_cost_raw"], r["upc_raw"], r["status_raw"], reason])
        continue
    status_map = {"ACTIVE": "ACTIVE", "DISC": "DISCONTINUED", "SUSPENDED": "SUSPENDED"}
    vals = dict(product_name=r["product_name_raw"].strip(), category=r["category_raw"].strip().upper(),
                brand=(r["brand_raw"].strip().upper() or "UNBRANDED"),
                unit_cost=rnd2(cost_d), upc=upc, status=status_map.get(r["status_raw"].strip().upper(), "UNKNOWN"))
    cur = cache.get(key)
    if cur is None:
        applied["INSERT"] += 1
        cache[key] = dict(vals, last_feed_seq=seq)
    else:
        same = all(cur[k] == vals[k] for k in vals)
        if same:
            applied["NOCHANGE"] += 1
        else:
            applied["UPDATE"] += 1
            cache[key] = dict(vals, last_feed_seq=seq)
print("dynamic cache actions:", applied)
out = []
for k in sorted(cache):
    c = cache[k]
    out.append([k, c["product_name"], c["category"], c["brand"], f"{c['unit_cost']:.2f}", c["upc"], c["status"], c["last_feed_seq"]])
write("dim_product", ["product_key", "product_name", "category", "brand", "unit_cost", "upc", "status", "last_feed_seq"], out)
write("dim_product_reject", ["feed_seq", "sku_raw", "product_name_raw", "category_raw", "brand_raw", "unit_cost_raw",
                             "upc_raw", "status_raw", "reject_reason"], prod_reject)

# ================================================================== M3 m_ASN_ENRICH
sup_rows = read("dim_supplier.csv")
sup_by = {}
for r in sup_rows:
    sup_by.setdefault(r["supplier_code"].strip().upper(), []).append(r)
for k in sup_by:
    sup_by[k].sort(key=lambda r: r["valid_from"])  # cache order: supplier_code, valid_from ASC
loc_rows = read("loc_master.csv")
loc_active = {}
for r in loc_rows:
    if r["active_flag"] == "Y":  # Lookup SQL override: WHERE active_flag = 'Y' ORDER BY loc_code, effective_from DESC
        loc_active.setdefault(r["loc_code"], []).append(r)
for k in loc_active:
    loc_active[k].sort(key=lambda r: r["effective_from"], reverse=True)

enriched = []
for asn_no, ln, sup, loc, ship_s, ship_ts_s, rec_ts_s, sku, qty, unit in stg:
    ship_d = dt.date.fromisoformat(ship_s)
    sv = next((r for r in sup_by.get(sup, []) if r["valid_from"] <= ship_s <= r["valid_to"]), None)
    lv = loc_active.get(loc, [None])[0]
    ship_ts = dt.datetime.strptime(ship_ts_s, "%Y-%m-%d %H:%M:%S")
    rec_ts = dt.datetime.strptime(rec_ts_s, "%Y-%m-%d %H:%M:%S")
    lead_h = rnd2(Decimal((rec_ts - ship_ts).total_seconds()) / Decimal(3600))
    enriched.append([asn_no, ln, sup, sv["supplier_name"] if sv else "", sv["supplier_tier"] if sv else "",
                     loc, lv["loc_region"] if lv else "", lv["loc_type"] if lv else "", ship_s, sku, qty, unit,
                     f"{lead_h:.2f}", add_months(ship_d, 1).isoformat(), re.fullmatch(r"ASN-[0-9]{4}-([0-9]{6})", asn_no).group(1)])
write("asn_line_enriched", ["asn_no", "line_no", "supplier_code", "supplier_name", "supplier_tier", "loc_code",
                            "loc_region", "loc_type", "ship_date", "sku_key", "qty", "unit_code", "lead_hours",
                            "next_review_dt", "asn_seq"], enriched)

# ================================================================== M4 m_INV_SNAPSHOT_DELTA_DOS
snap_all = read("inv_snapshot_stage.csv")
seen, snap = set(), []
for r in snap_all:  # Sorter Distinct over all ports
    t = tuple(r.values())
    if t not in seen:
        seen.add(t)
        snap.append(r)
print("inventory rows:", len(snap_all), "after distinct:", len(snap))
yest = {(r["sku_key"], r["loc_code"]): int(r["on_hand_qty"]) for r in snap if r["snapshot_date"] == YEST.isoformat()}
today = {(r["sku_key"], r["loc_code"]): int(r["on_hand_qty"]) for r in snap if r["snapshot_date"] == LOAD_DATE.isoformat()}
prod_by_key = {r[0]: r for r in out}
# J1 Joiner Sorted Input, Detail Outer: master = yesterday -> keep every master row
j1 = [(k[0], k[1], yest[k], today.get(k)) for k in sorted(yest)]
# J2 Joiner Master Outer: master = dim_product -> keep every detail (J1) row
delta = []
for sku, loc, y, t in j1:
    p = prod_by_key.get(sku)
    pname = p[1] if p else None
    tq = t if t is not None else None
    delta.append([sku, loc, pname or "", y, "" if tq is None else tq,
                  (tq if tq is not None else 0) - y, "Y" if tq is None else "N"])
write("inv_delta_daily", ["sku_key", "loc_code", "product_name", "yest_qty", "today_qty", "delta_qty", "missing_today_flag"], delta)

# Pipeline C: variable ports over full history sorted by sku, loc, snapshot_date
hist = sorted(snap, key=lambda r: (r["sku_key"], r["loc_code"], r["snapshot_date"]))
dos_rows, prev_key, prev_qty, prev_streak = [], None, None, 0
for r in hist:
    key = (r["sku_key"], r["loc_code"])
    on = int(r["on_hand_qty"])
    same = key == prev_key
    pq = prev_qty if same else None
    consumed = (pq - on) if (same and pq is not None and pq > on) else 0
    dos = rnd2(Decimal(on) / Decimal(consumed)) if consumed > 0 else None
    if on <= 0:
        streak = (prev_streak + 1) if (same and prev_qty is not None and prev_qty <= 0) else 1
    else:
        streak = 0
    dos_rows.append([r["sku_key"], r["loc_code"], r["snapshot_date"], on, consumed,
                     "" if dos is None else f"{dos:.2f}", streak])
    prev_key, prev_qty, prev_streak = key, on, streak
write("inv_dos_oos", ["sku_key", "loc_code", "snapshot_date", "on_hand_qty", "consumed_qty", "days_of_supply", "oos_streak"], dos_rows)

# ================================================================== M5 m_STORE_REPLEN_KPI (today's snapshot)
today_rows = [r for r in dos_rows if r[2] == LOAD_DATE.isoformat()]


def median_exact(vals):
    v = sorted(vals)
    n = len(v)
    if n == 0:
        return None
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2


def pct_linear(vals, p):
    v = sorted(vals)
    n = len(v)
    if n == 0:
        return None
    idx = Fraction(n - 1) * Fraction(p, 100)
    lo = int(idx // 1)
    frac = idx - lo
    if lo + 1 >= n:
        return v[-1]
    return v[lo] + (v[lo + 1] - v[lo]) * Decimal(frac.numerator) / Decimal(frac.denominator)


kpi, ranks = [], []
for loc in sorted({r[1] for r in today_rows}):
    rs = [r for r in today_rows if r[1] == loc]
    dos_vals = [Decimal(r[5]) for r in rs if r[5] != ""]
    med = median_exact(dos_vals)
    p90 = pct_linear(dos_vals, 90)
    skus = sorted(r[0] for r in rs)
    kpi.append([loc, len(rs), sum(1 for r in rs if int(r[3]) <= 0), sum(1 for r in rs if r[6] > 2),
                rnd2(med) if med is not None else "", rnd2(p90) if p90 is not None else "",
                skus[0], skus[-1], max(r[6] for r in rs)])
    # TOP 3 by oos_streak (only rows out of stock), RANK() <= 3 inclusive
    cand = sorted([r for r in rs if r[6] > 0], key=lambda r: -r[6])
    for i, r in enumerate(cand):
        rank = 1 + sum(1 for x in cand if x[6] > r[6])
        if rank <= 3:
            ranks.append([loc, "TOP_OOS_STREAK", rank, r[0], r[6], r[5]])
    # BOTTOM 2 by days_of_supply (non-null only), RANK() ASC <= 2 inclusive
    cand2 = sorted([r for r in rs if r[5] != ""], key=lambda r: Decimal(r[5]))
    for r in cand2:
        rank = 1 + sum(1 for x in cand2 if Decimal(x[5]) < Decimal(r[5]))
        if rank <= 2:
            ranks.append([loc, "BOTTOM_DOS", rank, r[0], r[6], r[5]])
write("store_replen_kpi", ["loc_code", "n_skus", "oos_skus", "oos_skus_gt2", "median_dos", "p90_dos", "first_sku",
                           "last_sku", "max_oos_streak"], kpi)
write("store_sku_rank", ["loc_code", "rank_kind", "rank_index", "sku_key", "oos_streak", "days_of_supply"], ranks)

# ================================================================== M6 m_REORDER_POINT_SP
lead = {r["sku_key"]: r for r in read("lead_time_master.csv")}
rop, rop_reject = [], []
for r in today_rows:
    sku, loc, snap_d, on, cons, dos = r[0], r[1], r[2], int(r[3]), int(r[4]), r[5]
    lt = lead.get(sku)
    if lt is None:
        rop_reject.append([sku, loc, snap_d, "NO_LEAD_TIME"])
        continue
    lead_days, safety = int(lt["lead_days"]), int(lt["safety_days"])
    point = -((-cons * (lead_days + safety)))  # CEIL(daily * (lead + safety))
    dos_1dp = "" if dos == "" else str(Decimal(dos).quantize(Decimal("0.1"), rounding=ROUND_DOWN))
    d = dt.date.fromisoformat(snap_d)
    rop.append([sku, loc, snap_d, cons, lead_days, safety, point, dos_1dp,
                d.replace(day=1).isoformat(), add_months(d, 1).isoformat()])
write("reorder_point", ["sku_key", "loc_code", "snapshot_date", "daily_demand", "lead_days", "safety_days",
                        "reorder_point", "dos_1dp", "month_start", "next_review_dt"], rop)
write("reorder_point_reject", ["sku_key", "loc_code", "snapshot_date", "reject_reason"], rop_reject)
