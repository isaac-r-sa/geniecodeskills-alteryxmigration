#!/usr/bin/env python3
"""Seeded synthetic source data for the DSS project DEMAND_PLANNING (grocery demand forecast).
Usage: gen_data.py OUTDIR   -> writes sales_raw.csv, stores_raw.csv, products_curated.csv,
promo_calendar.csv, closed_store_days.csv. Everything is deterministic (SEED below).

Deliberate dirty data (the semantic traps):
  - store_code: leading space, lowercase, one orphan store (R09-S099 not in stores)
  - sku_raw: lowercase 'sku-', trailing/leading spaces, 'SKU-0012X' (fails the PATTERN filter)
  - channel: 12+ spelling variants with trailing spaces, empty and NULL values
  - status: 'completed ' (trailing space), 'Completed', 'COMPLETE_PARTIAL', CANCELLED, RETURNED, PENDING
  - sale_ts: local 'YYYY-MM-DD HH:MM:SS', German 'DD.MM.YYYY HH:MM', ISO with 'Z' (UTC, late-night
    Berlin lines therefore fall on the previous UTC date), and 31.02 invalid dates
  - qty: blank, -1 returns; discount_amt: blank / '0.00'; promo_code: blank vs 'NONE'
  - unit_price with x.xx5 boundaries (3-decimal values)
  - stores_raw: exact duplicate row, duplicate key with trailing space
  - products_curated (shared from MASTERDATA): exact duplicate row for sku 7; sku 31 never sold
  - promo_calendar (editable): overlapping promo windows for the same SKU (lowest promo_id wins)
  - closed_store_days: one key with trailing space (does not match in DSS, does not match in Spark)
"""
import csv
import datetime as dt
import os
import random
import sys
from zoneinfo import ZoneInfo

SEED = 20261208
BERLIN = ZoneInfo("Europe/Berlin")
START, END = dt.date(2025, 1, 1), dt.date(2026, 11, 30)
DAYS = [START + dt.timedelta(i) for i in range((END - START).days + 1)]

STORES = [  # store_code, name, region, format, open_date, active_flag (raw)
    ("R01-S001", "Hamburg Altona", "R01", "SUPER", "2009-03-01", "Y"),
    ("R01-S002", "Hamburg Harburg", "R01", "DISCOUNT", "2011-08-15", "Y"),
    ("R01-S003", "Kiel Mitte", "R01", "SUPER", "2014-02-10", "y"),
    ("R01-S004", "Luebeck Nord", "R01", "DISCOUNT", "2016-09-01", "N"),
    ("R02-S005", "Munich Ost", "R02", "SUPER", "2008-05-20", "Y"),
    ("R02-S006", "Munich West", "R02", "DISCOUNT", "2019-04-01", ""),
    ("R02-S007", "Augsburg", "R02", "SUPER", "2012-11-11", "Y"),
    ("R02-S008", "Nuernberg", "R02", "DISCOUNT", "2017-06-06", "Y"),
]
ORPHAN_STORE = "R09-S099"
N_SKU = 30

CHANNEL_RAW = (
    [("WEB", 22), ("web", 5), ("Web ", 3), ("ONLINE", 3), ("online", 2), ("APP", 2), ("mobile", 1),
     ("STORE", 20), ("store", 4), ("Store ", 3), ("kiosk", 1), ("POS", 2), ("DRIVE", 4),
     ("delivery", 3), ("B2B", 2), ("catering", 1), ("call", 1), ("pickup", 2), ("", 3), (None, 2)]
)
STATUS_RAW = [("COMPLETED", 55), ("completed ", 6), ("Completed", 6), ("COMPLETE_PARTIAL", 3),
              ("CANCELLED", 10), ("RETURNED", 8), ("PENDING", 12)]


def wchoice(rng, pairs):
    total = sum(w for _, w in pairs)
    r = rng.uniform(0, total)
    acc = 0
    for v, w in pairs:
        acc += w
        if r <= acc:
            return v
    return pairs[-1][0]


def fmt_local(t):
    return t.strftime("%Y-%m-%d %H:%M:%S")


def main(out):
    os.makedirs(out, exist_ok=True)
    rng = random.Random(SEED)

    # ---- stores_raw (dupes + trailing space key)
    rows = []
    for s in STORES:
        rows.append(list(s))
    rows.append(list(STORES[0]))                       # exact duplicate
    dup = list(STORES[4]); dup[0] = dup[0] + " "       # duplicate key with trailing space
    rows.append(dup)
    with open(os.path.join(out, "stores_raw.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["store_code", "store_name", "region", "format", "open_date", "active_flag"])
        w.writerows(rows)

    # ---- products_curated (MASTERDATA shared dataset)
    cats = ["DAIRY", "BAKERY", "PRODUCE", "BEVERAGE", "FROZEN"]
    prods = []
    for n in range(1, N_SKU + 2):                      # sku 31 never sold
        prods.append([n, f"SKU-{n:05d}", f"Product {n:03d}", cats[n % 5], f"{rng.uniform(0.8, 19):.2f}",
                      f"Brand {chr(65 + n % 7)}", f"SUP{n % 4:02d}"])
    prods.append(list(prods[6]))                       # exact duplicate of sku 7
    with open(os.path.join(out, "products_curated.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["sku_num", "sku_code", "product_name", "category", "list_price", "brand", "supplier_code"])
        w.writerows(prods)

    # ---- promo_calendar (editable): overlapping windows allowed
    promos = []
    for pid in range(1, 25):
        sku = rng.randint(1, N_SKU)
        if pid in (3, 4):
            sku = 5                                    # force an overlap for sku 5
        start = rng.choice(DAYS[: -40])
        if pid in (3, 4):
            start = dt.date(2025, 11, 20) if pid == 3 else dt.date(2025, 11, 25)
        length = rng.randint(7, 21)
        end = min(start + dt.timedelta(length), END)
        promos.append([pid, sku, start.isoformat(), end.isoformat(),
                       rng.choice(["PERCENT", "BOGO", "BUNDLE"]), rng.choice(["0.10", "0.15", "0.20", "0.25"])])
    with open(os.path.join(out, "promo_calendar.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["promo_id", "sku_num", "promo_start", "promo_end", "promo_type", "promo_pct"])
        w.writerows(promos)

    # ---- closed_store_days (trailing space on one key)
    closed = []
    for _ in range(11):
        s = rng.choice(STORES)[0]
        closed.append([s, rng.choice(DAYS).isoformat()])
    closed.append(["R02-S005 ", dt.date(2026, 3, 3).isoformat()])
    with open(os.path.join(out, "closed_store_days.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["store_code", "closed_day"])
        w.writerows(closed)

    # ---- sales_raw
    sales = []
    seq = 0
    for d in DAYS:
        store_list = [s[0] for s in STORES]
        if rng.random() < 0.3:
            store_list = store_list + [ORPHAN_STORE]
        for store in store_list:
            for _o in range(rng.randint(1, 3)):
                seq += 1
                oid = f"O{seq:07d}"
                for ln in range(1, rng.randint(1, 3) + 1):
                    # store code raw form
                    r = rng.random()
                    if r < 0.03:
                        scode = " " + store
                    elif r < 0.05:
                        scode = store.lower()
                    else:
                        scode = store
                    # sku raw form
                    sku = rng.randint(1, N_SKU)
                    r = rng.random()
                    if r < 0.90:
                        skur = f"SKU-{sku:05d}"
                    elif r < 0.94:
                        skur = f"sku-{sku:05d}"
                    elif r < 0.97:
                        skur = f"SKU-{sku:05d} "
                    elif r < 0.98:
                        skur = f" SKU-{sku:05d}"
                    else:
                        skur = f"SKU-{sku:04d}X"
                    chan = wchoice(rng, CHANNEL_RAW)
                    status = wchoice(rng, STATUS_RAW)
                    # local berlin time 8:00-21:59 by default
                    hh = rng.randint(8, 21)
                    local = dt.datetime(d.year, d.month, d.day, hh, rng.randint(0, 59), rng.randint(0, 59), tzinfo=BERLIN)
                    r = rng.random()
                    if r < 0.02:
                        sale_ts = "31.02.%d %02d:%02d" % (d.year, hh, rng.randint(0, 59))
                    elif r < 0.12:
                        # late-night local time written as UTC 'Z': naive parse lands on the previous day
                        late = dt.datetime(d.year, d.month, d.day, rng.randint(0, 1), rng.randint(0, 59), rng.randint(0, 59), tzinfo=BERLIN)
                        utc = late.astimezone(ZoneInfo("UTC"))
                        sale_ts = utc.strftime("%Y-%m-%dT%H:%M:%SZ")
                        local = late
                    elif r < 0.30:
                        sale_ts = local.strftime("%d.%m.%Y %H:%M")
                    else:
                        sale_ts = fmt_local(local.replace(tzinfo=None))
                    # receipt
                    if rng.random() < 0.15:
                        receipt = ""
                    else:
                        rec = local.replace(tzinfo=None) + dt.timedelta(days=rng.randint(0, 6), hours=rng.randint(0, 23), minutes=rng.randint(0, 59))
                        receipt = fmt_local(rec)
                    # qty
                    r = rng.random()
                    if r < 0.05:
                        qty = ""
                    elif r < 0.10:
                        qty = "-1"
                    else:
                        qty = str(rng.randint(1, 5))
                    # unit price, some with x.xx5 boundaries
                    if rng.random() < 0.10:
                        unit = f"{rng.randint(200, 2400) / 100 + 0.005:.3f}"  # e.g. 2.345
                    else:
                        unit = f"{rng.uniform(0.5, 12):.2f}"
                    r = rng.random()
                    disc = "" if r < 0.5 else ("0.00" if r < 0.8 else f"{rng.uniform(0.1, 2.0):.2f}")
                    pr = rng.random()
                    if pr < 0.55:
                        promo = ""
                    else:
                        promo = rng.choice(["NONE", "NONE", "SUMMER10", "XMAS5", "BOGO"])
                    tc = "" if rng.random() < 0.10 else f"{rng.uniform(0, 40):.2f}"
                    tk = "" if rng.random() < 0.10 else f"{rng.uniform(0, 40):.2f}"
                    sales.append([oid, ln, scode, skur, chan if chan is not None else "", status, sale_ts, receipt,
                                  qty, unit, disc, promo, tc, tk])
    with open(os.path.join(out, "sales_raw.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["order_id", "line_no", "store_code", "sku_raw", "channel", "status", "sale_ts",
                    "receipt_ts", "qty", "unit_price", "discount_amt", "promo_code", "tender_cash", "tender_card"])
        w.writerows(sales)
    print(f"wrote {len(sales)} sales lines, {len(prods)} products, {len(promos)} promos to {out}")


if __name__ == "__main__":
    main(sys.argv[1])
