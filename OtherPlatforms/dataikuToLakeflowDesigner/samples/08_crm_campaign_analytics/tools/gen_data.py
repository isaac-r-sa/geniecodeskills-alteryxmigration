#!/usr/bin/env python3
"""Synthetic grocery CRM + campaign data with deliberate dirt. Seeded, stdlib only.
Usage: gen_data.py <out_dir>   (writes crm_customers_raw.csv, crm_transactions_raw.csv,
campaign_contacts_raw.csv, conversions_raw.csv, campaign_calendar.csv)"""
import csv, os, random, sys
from datetime import date, datetime, timedelta

SEED = 20261208
rnd = random.Random(SEED)
OUT = sys.argv[1]
os.makedirs(OUT, exist_ok=True)

FIRST = ["Anna", "Ben", "Clara", "Dario", "Elif", "Felix", "Greta", "Hakan", "Ines", "Jonas", "Lea", "Mats", "Nora", "Oskar", "Pia"]
COUNTRY_RAW = ["DE", "de", " Germany ", "Deutschland", "AT", "austria", "Österreich", "CH", "NL", "at ", None]
COUNTRY_W = [22, 6, 4, 3, 14, 4, 2, 2, 1, 2, 1]
TIER_RAW = ["Gold", "silver", "", "PLATINUM", "bronze ", None, "Silver"]
TIER_W = [8, 6, 5, 2, 3, 2, 3]
N_CUST_BASE = 900          # C000001..C000900
N_CUST_ORPHAN = 100        # C000901..C001000 exist only in transactions


def noisy_id(n):
    r = rnd.random()
    s = f"C{n:06d}"
    if r < 0.85:
        return s
    if r < 0.90:
        return " " + s.lower() + " "
    if r < 0.95:
        return s + "  "
    return s.lower()


def fmt_date(d):
    return d.strftime("%Y-%m-%d") if rnd.random() < 0.7 else d.strftime("%d.%m.%Y")


# ---------------------------------------------------------------- customers
cust_rows = []
used_dup = set(rnd.sample(range(1, N_CUST_BASE + 1), 150))   # re-imported duplicates
row_id = 0
for n in range(1, N_CUST_BASE + 1):
    copies = 2 if n in used_dup else 1
    for c in range(copies):
        row_id += 1
        d0 = date(2019, 1, 1) + timedelta(days=rnd.randrange(0, 2860))
        if copies == 1 and rnd.random() < 0.05:
            sd = rnd.choice(["31.02.2025", "n/a", "2025-13-01"])
        else:
            sd = fmt_date(d0)
        if c == 1:   # later re-import: later date wins in TopN
            sd = fmt_date(d0 + timedelta(days=rnd.randrange(1, 400)))
            if sd.count("-") == 0 and sd.count(".") == 0:
                sd = d0.strftime("%Y-%m-%d")
        fn = rnd.choice(FIRST)
        r = rnd.random()
        if r < 0.06:
            fn = ""
        elif r < 0.08:
            fn = "   "
        cust_rows.append({
            "row_id": row_id,
            "customer_id": noisy_id(n),
            "first_name": fn,
            "country": rnd.choices(COUNTRY_RAW, COUNTRY_W)[0] or "",
            "signup_date": sd,
            "loyalty_tier": rnd.choices(TIER_RAW, TIER_W)[0] or "",
            "email": f"user{n}@example.test",
            "source_system": rnd.choice(["SFMC", "POS", "WEB"]),
        })
# a handful of rows with no customer key (must be removed)
for _ in range(6):
    row_id += 1
    cust_rows.append({"row_id": row_id, "customer_id": "", "first_name": "Ghost", "country": "DE",
                      "signup_date": "2024-05-05", "loyalty_tier": "Gold", "email": "", "source_system": "WEB"})
rnd.shuffle(cust_rows)

with open(os.path.join(OUT, "crm_customers_raw.csv"), "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(cust_rows[0].keys()))
    w.writeheader()
    for r in cust_rows:
        w.writerow({k: ("" if v is None else v) for k, v in r.items()})

# ---------------------------------------------------------------- transactions
txn_rows = []
START = date(2025, 12, 1)
for i in range(1, 9001):
    r = rnd.random()
    if r < 0.90:
        n = rnd.randrange(1, N_CUST_BASE + 1)
    elif r < 0.98:
        n = rnd.randrange(N_CUST_BASE + 1, N_CUST_BASE + N_CUST_ORPHAN + 1)   # orphans
    else:
        n = None
    cid = noisy_id(n) if n else ""
    d = START + timedelta(days=rnd.randrange(0, 365))
    rd = rnd.random()
    if rd < 0.80:
        ds = d.strftime("%Y-%m-%d")
    elif rd < 0.95:
        ds = d.strftime("%d.%m.%Y")
    elif rd < 0.99:
        ds = d.strftime("%Y-%m-%d")
    else:
        ds = rnd.choice(["2026-02-30", "not a date"])
    if rnd.random() < 0.04:  # late-arriving rows dated after the as-of
        ds = "2026-12-03"
    cents = rnd.randrange(50, 25000)
    amt = cents / 100.0
    if rnd.random() < 0.15:                       # three decimals -> .xx5 rounding boundary
        amt = round(amt / 10.0, 3) + rnd.choice([0.0, 0.005, -0.0])
        amt = float(f"{amt:.3f}")
    if rnd.random() < 0.03:                       # refund
        amt = -amt
    amt_s = f"{amt:.3f}" if abs(amt * 1000 - round(amt * 1000)) < 1e-9 and round(amt * 100) != amt * 100 else f"{amt:.2f}"
    txn_rows.append({
        "txn_id": f"T{i:08d}",
        "customer_id": cid,
        "txn_date": ds,
        "store_id": rnd.choice(["S01", "S02", "S03", "S04", "s05", " S06", "S07", "S08"]),
        "amount_eur": amt_s,
        "channel": rnd.choice(["WEB", "STORE", "APP", "web", " store ", "", "APP"]),
    })
with open(os.path.join(OUT, "crm_transactions_raw.csv"), "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(txn_rows[0].keys()))
    w.writeheader()
    w.writerows(txn_rows)

# ---------------------------------------------------------------- campaigns
CAL = [
    ("CMP_SPRING26", date(2026, 3, 1), date(2026, 4, 30)),
    ("CMP_SUMMER26", date(2026, 6, 1), date(2026, 7, 31)),
    ("CMP_LOYALTY_X", date(2026, 9, 1), date(2026, 10, 31)),
]
with open(os.path.join(OUT, "campaign_calendar.csv"), "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["campaign_id", "campaign_start", "campaign_end"])
    for c, s, e in CAL:
        w.writerow([c, s.isoformat(), e.isoformat()])

contact_rows = []
for i in range(1, 4001):
    camp, s, e = rnd.choice(CAL)
    n = rnd.randrange(1, N_CUST_BASE + 1) if rnd.random() < 0.97 else rnd.randrange(N_CUST_BASE + 1, N_CUST_BASE + N_CUST_ORPHAN + 1)
    span = (e - s).days + 1
    ts = datetime(s.year, s.month, s.day) + timedelta(days=rnd.randrange(0, span), seconds=rnd.randrange(0, 86400))
    if rnd.random() < 0.10:                       # sent before the campaign window
        ts = ts - timedelta(days=rnd.randrange(1, 20))
    if rnd.random() < 0.04:                       # exact-boundary timestamps (14d grid)
        ts = datetime(s.year, s.month, s.day, 9, 0, 0)
    f = rnd.random()
    flag = "T" if f < 0.70 else ("H" if f < 0.85 else ("t " if f < 0.90 else "X"))
    contact_rows.append({
        "contact_id": f"K{i:06d}",
        "campaign_id": camp if rnd.random() < 0.97 else camp.lower(),
        "customer_id": noisy_id(n),
        "contact_ts": ts.strftime("%Y-%m-%d %H:%M:%S"),
        "channel": rnd.choice(["EMAIL", "SMS", "DM"]),
        "treatment_flag": flag,
    })
with open(os.path.join(OUT, "campaign_contacts_raw.csv"), "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(contact_rows[0].keys()))
    w.writeheader()
    w.writerows(contact_rows)

conv_rows = []
for i in range(1, 2501):
    n = rnd.randrange(1, N_CUST_BASE + 1) if rnd.random() < 0.97 else rnd.randrange(N_CUST_BASE + 1, N_CUST_BASE + N_CUST_ORPHAN + 1)
    ts = datetime(2026, 2, 1) + timedelta(days=rnd.randrange(0, 303), seconds=rnd.randrange(0, 86400))
    if rnd.random() < 0.06:                       # exactly 14 days after a contact grid point
        ts = datetime(2026, 3, 15, 9, 0, 0) + timedelta(days=rnd.choice([0, 14]))
    amt = round(rnd.uniform(3, 180), 2)
    if rnd.random() < 0.02:
        amt = -round(rnd.uniform(3, 60), 2)
    if rnd.random() < 0.05:
        amt = round(rnd.randrange(300, 9000) / 100.0 + 0.005, 3)  # .xx5 amounts
    conv_rows.append({
        "order_id": f"O{i:07d}",
        "customer_id": noisy_id(n),
        "order_ts": ts.strftime("%Y-%m-%d %H:%M:%S"),
        "order_amount": f"{amt:.3f}" if round(amt, 2) != amt else f"{amt:.2f}",
    })
with open(os.path.join(OUT, "conversions_raw.csv"), "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(conv_rows[0].keys()))
    w.writeheader()
    w.writerows(conv_rows)

print("customers", len(cust_rows), "txns", len(txn_rows), "contacts", len(contact_rows), "orders", len(conv_rows))
