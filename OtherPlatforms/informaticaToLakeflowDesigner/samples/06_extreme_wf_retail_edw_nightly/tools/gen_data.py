#!/usr/bin/env python3
"""Deterministic synthetic data for the 'extreme' Informatica workflow wf_RETAIL_EDW_NIGHTLY (4 interdependent mappings).
Every table is written to data/<name>.csv and loaded as daphnedemos_catalog.migration_skill_x.src_<name>."""
import csv, os, random
from datetime import date, datetime, timedelta

random.seed(20261121)
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")
os.makedirs(OUT, exist_ok=True)


def w(name, header, rows):
    with open(os.path.join(OUT, name + ".csv"), "w", newline="") as f:
        cw = csv.writer(f); cw.writerow(header); cw.writerows(rows)
    print(f"{name:20s} {len(rows):6d}")


START, END = date(2025, 1, 1), date(2025, 12, 31)
days = (END - START).days + 1

# ---------------------------------------------------------------- customers (raw CRM extract, dirty)
FIRST = ["anna", "Ben", "CLARA", "david", "Eva", "felix", "Greta", "hannes", "Ines", "jonas", "Katrin", "lukas", "Mia", "noah"]
LAST = ["Müller", "schmidt", "Weber", "FISCHER", "Wagner", "becker", "Hoffmann", "Koch", "richter", "Klein", "o'neil", "van der berg"]
CTRY = ["DE", "de", "Germany", "AT", "Austria", "ch", "CH", "Schweiz", "NL", "nl", "", None]
SEG = ["RETAIL", "retail", "CORP", "SMB", "smb", "", None]
customers = []
for cid in range(1, 501):
    fn, ln = random.choice(FIRST), random.choice(LAST)
    email = None if cid % 37 == 0 else (f"  {fn}.{ln.replace(' ', '')}{cid}@Example.COM " if cid % 6 == 0 else f"{fn.lower()}.{ln.lower().replace(' ', '')}{cid}@example.com")
    c = random.choice(CTRY)
    s = random.choice(SEG)
    phone = None if cid % 5 == 0 else ("+49 " if cid % 2 else "0049-") + f"{random.randint(100, 999)} {random.randint(100000, 9999999)}"
    customers.append([cid, f" {fn}" if cid % 9 == 0 else fn, ln, email, c, s, phone,
                      (date(2018, 1, 1) + timedelta(days=random.randint(0, 2500))).strftime("%Y%m%d")])
w("customers", ["cust_id", "first_nm", "last_nm", "email_addr", "country_txt", "segment_cd", "phone", "created_yyyymmdd"], customers)

# ---------------------------------------------------------------- existing DIM_CUSTOMER (SCD1 target, current state)
def std_country(x):
    x = (x or "").strip().upper()
    return {"DE": "DE", "GERMANY": "DE", "AT": "AT", "AUSTRIA": "AT", "CH": "CH", "SCHWEIZ": "CH", "NL": "NL"}.get(x, "XX")
dim_c = []
for c in customers[:420]:
    cid = c[0]
    seg = (c[5] or "UNKNOWN").strip().upper() or "UNKNOWN"
    email = (c[3] or "").strip().lower() or None
    ctry = std_country(c[4])
    if cid % 11 == 0: seg = "LEGACY"            # will change -> DD_UPDATE
    if cid % 17 == 0: ctry = "XX"               # will change -> DD_UPDATE
    dim_c.append([1000 + cid, cid, email, seg, ctry, "2025-06-30"])
w("dim_customer", ["customer_sk", "customer_id", "email", "segment", "country", "last_update_dt"], dim_c)

# ---------------------------------------------------------------- product versions (effective-dated, overlapping on purpose)
CATS = {"Dairy": ["Milk", "Yogurt", "Cheese"], "Bakery": ["Bread", "Croissant"], "Produce": ["Apples", "Tomatoes", "Salad"],
        "Beverages": ["Water", "Juice", "Coffee"], "Electronics": ["Headphones", "Charger", "Speaker"]}
pv, pid, prod_base = [], 1, {}
for cat, names in CATS.items():
    for nm in names:
        for var in ["Basic", "Premium"]:
            base = round(random.uniform(0.6, 5.5), 2) if cat != "Electronics" else round(random.uniform(15, 150), 2)
            if var == "Premium": base = round(base * 1.7, 2)
            prod_base[pid] = (f"{nm} {var}", cat, base)
            # version 1 whole year; version 2 from a mid-year date (overlaps v1 -> multiple matches!), sometimes a 3rd
            vf2 = START + timedelta(days=random.randint(90, 250))
            pv.append([pid, 1, f"{nm} {var}", cat, base, round(base * 0.6, 2), "2024-01-01", "9999-12-31"])
            pv.append([pid, 2, f"{nm} {var}", cat, round(base * 1.08, 2), round(base * 0.62, 2), vf2.isoformat(), "9999-12-31"])
            if pid % 4 == 0:
                vf3 = vf2 + timedelta(days=random.randint(20, 60))
                pv.append([pid, 3, f"{nm} {var} NEW", cat, round(base * 1.15, 2), round(base * 0.63, 2), vf3.isoformat(), (vf3 + timedelta(days=45)).isoformat()])
            pid += 1
w("product_versions", ["product_id", "version_no", "product_name", "category", "list_price", "std_cost", "valid_from", "valid_to"], pv)
NPROD = pid - 1

# ---------------------------------------------------------------- FX rates: business days only (weekend gaps on purpose)
fx = []
for i in range(-5, days):
    d = START + timedelta(days=i)
    if d.weekday() >= 5: continue
    if d in (date(2025, 4, 18), date(2025, 12, 25)): continue        # holidays: 3-day gaps
    fx.append(["USD", d.isoformat(), f"{0.90 + 0.05 * random.random():.6f}"])
    fx.append(["GBP", d.isoformat(), f"{1.15 + 0.06 * random.random():.6f}"])
    fx.append(["CHF", d.isoformat(), f"{1.02 + 0.04 * random.random():.6f}"])
w("fx_rates", ["from_ccy", "rate_date", "rate_to_eur"], fx)

# ---------------------------------------------------------------- three order feeds with different shapes
web, store, app = [], [], []
oid_web, oid_store, oid_app = 50000, 70000, 90000
for i in range(2400):
    d = START + timedelta(days=random.randint(0, days - 1))
    t = datetime(d.year, d.month, d.day, random.randint(0, 23), random.randint(0, 59), random.randint(0, 59))
    cust = random.randint(1, 520)                       # 501..520 = unknown customers -> SK -1
    r = random.random()
    if r < 0.45:
        oid_web += 1
        ts = t.strftime("%Y-%m-%d %H:%M:%S") if i % 8 else t.strftime("%d/%m/%Y %H:%M")    # two timestamp formats
        if i % 97 == 0: ts = "31/02/2025 10:00"                                             # invalid date
        st = random.choices(["SHIPPED", "CANCELLED", "PENDING"], [85, 10, 5])[0]
        promo = random.choice([None, "", "PROMO-SUMMER25", "promo-bf-2025", "X1"])
        web.append([oid_web, cust, ts, random.choice(["EUR", "EUR", "USD", "GBP", "CHF"]), promo, st])
    elif r < 0.85:
        oid_store += 1
        store.append([random.randint(1, 10), oid_store, d.isoformat(), str(cust) if i % 41 else " " + str(cust), "EUR", random.choices(["POSTED", "VOID"], [94, 6])[0]])
    else:
        oid_app += 1
        app.append([oid_app, cust, int(t.timestamp()), random.choice(["EUR", "CHF"]), random.choice(["Y", "N"])])
w("orders_web", ["web_order_id", "customer_no", "order_ts_txt", "currency", "promo_code", "order_status"], web)
w("orders_store", ["store_id", "receipt_no", "sale_date", "customer_ref", "currency", "receipt_status"], store)
w("orders_app", ["app_order_id", "cust", "epoch_s", "ccy", "is_test"], app)

# ---------------------------------------------------------------- order lines across all channels (+ orphans, bad qty)
lines = []
all_orders = [("WEB", o[0]) for o in web] + [("STORE", o[1]) for o in store] + [("APP", o[0]) for o in app]
for ch, oid in all_orders:
    for ln in range(1, random.randint(1, 6) + 1):
        p = random.randint(1, NPROD + 2)                   # NPROD+1..+2 = unknown products
        qty = random.choice([1, 1, 2, 3, 4, 6, 0, -1]) if ln < 6 else 1
        price = "" if random.random() < 0.06 else f"{prod_base.get(p, ('x', 'x', 9.99))[2] * random.choice([1, 1, 0.95, 1.1]):.2f}"
        lines.append([ch, oid, ln, p, qty, price, random.choice(["0", "0", "0", "0.05", "0.10", "0.25"])])
for k in range(25):                                         # orphan lines (no header): kept by Master Outer join
    lines.append(["WEB", 99000 + k, 1, random.randint(1, NPROD), 2, "3.50", "0"])
w("order_lines", ["channel_cd", "order_no", "line_no", "product_id", "qty", "unit_price", "disc_pct"], lines)

# ---------------------------------------------------------------- stores + wide quarterly targets (Normalizer input)
REG = ["North", "South", "East", "West"]
w("stores", ["store_id", "store_name", "region"], [[s, f"Filiale {s:02d}", REG[s % 4]] for s in range(1, 11)] + [[11, "Filiale 11 (closed)", "North"]])
tg = []
for s in range(1, 12):
    q = [round(random.uniform(1800, 4200), 2) for _ in range(4)]
    if s == 3: q[2] = ""                                       # missing Q3 target
    tg.append([s, 2025] + q)
w("store_targets", ["store_id", "fiscal_year", "tgt_q1", "tgt_q2", "tgt_q3", "tgt_q4"], tg)

# ---------------------------------------------------------------- sequence control (persisted Sequence Generator current values)
w("seq_control", ["seq_name", "current_value"], [["SEQ_CUSTOMER_SK", 1421], ["SEQ_FACT_SK", 5000001]])
