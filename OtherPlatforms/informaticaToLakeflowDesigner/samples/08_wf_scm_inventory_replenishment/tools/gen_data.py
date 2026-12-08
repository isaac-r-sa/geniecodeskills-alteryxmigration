#!/usr/bin/env python3
"""Synthetic supply-chain source data for wf_SCM_INVENTORY_REPLENISHMENT (seed 20261207).
Writes ../data/*.csv (seed tables + feeds) and ../data/asn/*.xml (supplier ASN advance-shipping notices).
Dirty data on purpose: mixed-case / padded keys, duplicate product keys in one feed, invalid UPC/cost/SKU/qty/dates,
overlapping SCD2 supplier versions, duplicate location rows (one inactive), exact duplicate inventory snapshot rows,
missing snapshot days, shuffled row order."""
import csv, datetime as dt, os, random
HERE = os.path.dirname(os.path.abspath(__file__))
D = os.path.join(HERE, "..", "data")
os.makedirs(os.path.join(D, "asn"), exist_ok=True)
R = random.Random(20261207)
LOAD_DATE = dt.date(2026, 12, 7)
YEST = LOAD_DATE - dt.timedelta(days=1)
CATS = ["DAIRY", "BAKERY", "PRODUCE", "FROZEN", "BEVERAGE", "SNACKS", "HOUSEHOLD", "MEAT"]
BRANDS = ["HOUSE BRAND", "ORGANIC VALLEY", "FARM FRESH", "SUNRISE", "PANTRY PRIDE"]
SIZES = ["250G", "500G", "1KG", "6PK", "12OZ", "2L"]


def w(name, header, rows):
    with open(os.path.join(D, name), "w", newline="") as f:
        cw = csv.writer(f)
        cw.writerow(header)
        cw.writerows(rows)
    print("wrote", name, len(rows))


# ---------------------------------------------------------------- products (seed = existing dim_product, 800 keys)
seed_rows, prod = [], {}
for n in range(10001, 10801):
    key = f"SKU-{n}"
    cat, brand = CATS[n % 8], BRANDS[n % 5]
    cost = f"{1 + (n * 37 % 900) / 100:.2f}"
    upc = f"{4000000000 + n:012d}"
    status = "ACTIVE"
    name = f"Item {n} {SIZES[n % 6]}"
    prod[key] = dict(product_name=name, category=cat, brand=brand, unit_cost=cost, upc=upc, status=status)
    seed_rows.append([key, name, cat, brand, cost, upc, status, 0])
w("dim_product_seed.csv", ["product_key", "product_name", "category", "brand", "unit_cost", "upc", "status", "last_feed_seq"], seed_rows)

# ---------------------------------------------------------------- product feed (3,000 rows, duplicates per key)
keys_pool = [f"SKU-{n}" for n in range(10001, 11001)]  # 800 existing + 200 new
feed = []
for seq in range(1, 3001):
    key = R.choice(keys_pool)
    n = int(key[4:])
    base = prod.get(key, {"product_name": f"New Item {n}", "category": CATS[n % 8], "brand": BRANDS[n % 5],
                          "unit_cost": f"{2 + (n % 50) / 10:.2f}", "upc": f"{4000000000 + n:012d}"})
    r = R.random()
    sku_raw = (key if r < 0.80 else " " + key.lower() if r < 0.87 else key + " " if r < 0.94 else key.lower() if r < 0.97 else key[:-1] + "O" if False else "SKU-1O" + key[-3:])
    if r >= 0.97 and not sku_raw.startswith("SKU-1O"):
        sku_raw = key
    name_raw = base["product_name"] if R.random() < 0.6 else (base["product_name"] + "  " if R.random() < 0.5 else base["product_name"] + " " + R.choice(SIZES))
    cat_raw = base["category"] if R.random() < 0.7 else (base["category"].lower() if R.random() < 0.5 else base["category"].lower() + " ")
    brand_raw = "" if R.random() < 0.10 else base["brand"]
    x = R.random()
    if x < 0.60:
        cost_raw = base["unit_cost"]
    elif x < 0.80:
        cost_raw = f"{float(base['unit_cost']) + R.choice([-0.5, 0.25, 0.8, 1.1]):.2f}"
    elif x < 0.90:
        cost_raw = f"{float(base['unit_cost']) + R.randint(0, 9) / 1000 + 0.005:.3f}"  # 3-decimal rounding boundary
        cost_raw = cost_raw[:-1] + "5" if cost_raw[-1] != "5" else cost_raw
    elif x < 0.95:
        cost_raw = "N/A"
    elif x < 0.98:
        cost_raw = "-1.00"
    else:
        cost_raw = base["unit_cost"] + "0"  # 3 decimals, valid
    y = R.random()
    if y < 0.90:
        upc_raw = base["upc"]
    elif y < 0.95:
        upc_raw = base["upc"][:11] + "0" + base["upc"][11]  # still 13 digits
        upc_raw = upc_raw + "0"[:0] if False else "0" + base["upc"] if R.random() < 0.5 else base["upc"]
    elif y < 0.98:
        upc_raw = base["upc"][:9]  # 9 digits: invalid
    else:
        upc_raw = base["upc"][:10] + "X" + base["upc"][11]  # letter: invalid (whole-string REG_MATCH)
    z = R.random()
    status_raw = "ACTIVE" if z < 0.55 else "active " if z < 0.65 else "DISC" if z < 0.75 else "SUSPENDED" if z < 0.85 else "ON HOLD"
    feed.append([seq, sku_raw, name_raw, cat_raw, brand_raw, cost_raw, upc_raw, status_raw])
w("product_feed.csv", ["feed_seq", "sku_raw", "product_name_raw", "category_raw", "brand_raw", "unit_cost_raw", "upc_raw", "status_raw"], feed)

# ---------------------------------------------------------------- supplier SCD2 (40 suppliers, 10 with an overlapping new version)
sup_rows = []
for i in range(1, 41):
    code = f"SUP{i:03d}"
    tier = "ABC"[i % 3]
    if i <= 10:  # overlap: v1 valid to 2026-11-30, v2 valid from 2026-11-15 (first value by valid_from wins)
        sup_rows.append([code, f"Supplier {i} Foods", tier, "2025-01-01", "2026-11-30", 1])
        sup_rows.append([code, f"Supplier {i} Foods", "AB"[i % 2], "2026-11-15", "9999-12-31", 2])
    elif i <= 20:
        sup_rows.append([code, f"Supplier {i} Foods", tier, "2025-01-01", "2026-11-14", 1])
        sup_rows.append([code, f"Supplier {i} Foods", "C", "2026-11-15", "9999-12-31", 2])
    else:
        sup_rows.append([code, f"Supplier {i} Foods", tier, "2024-06-01", "9999-12-31", 1])
w("dim_supplier.csv", ["supplier_code", "supplier_name", "supplier_tier", "valid_from", "valid_to", "version_no"], sup_rows)

# ---------------------------------------------------------------- location master (12 locations, 0001-0008 stores, 0009-0012 DCs)
loc_rows = []
for i in range(1, 13):
    code = f"{i:04d}"
    ltype = "STORE" if i <= 8 else "DC"
    loc_rows.append([code, f"Location {code}", f"REGION-OLD-{i % 3}", ltype, "Y", "2020-01-01"])
    if i <= 8:
        loc_rows.append([code, f"Location {code}", f"REGION-{'NORTH' if i % 2 else 'SOUTH'}", ltype, "Y", "2024-06-01"])
    else:
        loc_rows.append([code, f"Location {code}", "REGION-CLOSED", ltype, "N", "2026-01-01"])  # inactive, newest: must be ignored
w("loc_master.csv", ["loc_code", "loc_name", "loc_region", "loc_type", "active_flag", "effective_from"], loc_rows)

# ---------------------------------------------------------------- lead time master (56 of 60 SKUs; 4 missing on purpose)
lead_rows = []
for n in range(10001, 10061):
    if n in (10013, 10027, 10040, 10058):
        continue
    lead_rows.append([f"SKU-{n}", 1 + n % 10, n % 4])
w("lead_time_master.csv", ["sku_key", "lead_days", "safety_days"], lead_rows)

# ---------------------------------------------------------------- inventory snapshots (60 SKUs x 8 stores x 14 days)
snap = []
days = [LOAD_DATE - dt.timedelta(days=k) for k in range(13, -1, -1)]
for n in range(10001, 10061):
    for loc in range(1, 9):
        code = f"{loc:04d}"
        qty = R.randint(20, 120)
        oos_left = 0
        for d in days:
            if oos_left == 0 and R.random() < 0.10:
                oos_left = R.randint(1, 5)
            if oos_left > 0:
                q = 0
                oos_left -= 1
            else:
                q = max(1, qty + R.randint(-15, 25))
                qty = q
                if q < 8:
                    qty = R.randint(20, 90)
            if R.random() < 0.03:
                continue  # missing snapshot day
            row = [d.isoformat(), f"SKU-{n}", code, q, R.randint(0, 40), f"SNAP_{d:%Y%m%d}"]
            snap.append(row)
            if R.random() < 0.02:
                snap.append(list(row))  # exact duplicate extract row
R.shuffle(snap)
w("inv_snapshot_stage.csv", ["snapshot_date", "sku_key", "loc_code", "on_hand_qty", "on_order_qty", "batch_id"], snap)

# ---------------------------------------------------------------- supplier ASN XML (one file per ASN, ~260 files)
def xml_escape(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

asn_meta = []
for seq in range(1, 261):
    asn_no = f"ASN-2026-{seq:06d}"
    sup = f"SUP{R.randint(1, 40):03d}"
    sup_txt = sup if R.random() < 0.85 else sup.lower() if R.random() < 0.6 else sup + " "
    loc = R.randint(1, 12)
    loc_txt = f"{loc:04d}" if R.random() < 0.6 else str(loc) if R.random() < 0.7 else f" {loc} "
    ship = dt.date(2026, 11, 10) + dt.timedelta(days=R.randint(0, 27))
    if R.random() < 0.02:
        ship_txt = "2026-13-45"
    else:
        f = R.random()
        ship_txt = ship.isoformat() if f < 0.60 else ship.strftime("%d/%m/%Y") if f < 0.85 else ship.strftime("%Y%m%d")
    ship_ts = dt.datetime(ship.year, ship.month, ship.day, R.randint(5, 22), R.randint(0, 59), 0)
    lead_h = R.randint(4, 96) + R.choice([0, 0.25, 0.5])
    rec_ts = ship_ts + dt.timedelta(minutes=round(lead_h * 60))
    lines = []
    nlines = 0 if R.random() < 0.05 else R.randint(1, 6)
    for _ in range(nlines):
        k = R.randint(10001, 10800) if R.random() < 0.97 else R.randint(10801, 11000)
        s = f"SKU-{k}"
        sr = R.random()
        if sr < 0.80:
            sku_txt = s
        elif sr < 0.88:
            sku_txt = s.lower().replace("-", "_")
        elif sr < 0.94:
            sku_txt = " " + s
        else:
            sku_txt = "SKU-1O" + s[-3:]  # letter O: invalid
        qr = R.random()
        qty_txt = str(R.randint(1, 60)) if qr < 0.90 else "0" if qr < 0.93 else "-4" if qr < 0.96 else "X12"
        unit_txt = R.choice(["CS", "EA", "CS", "EA", ""])
        lines.append((sku_txt, qty_txt, unit_txt))
    line_xml = "".join(
        f"      <Line><Sku>{xml_escape(a)}</Sku><Qty>{b}</Qty><UnitCode>{c}</UnitCode></Line>\n" for a, b, c in lines)
    lines_xml = f"    <Lines>\n{line_xml}    </Lines>\n" if lines else "    <Lines/>\n"
    doc = (f'<?xml version="1.0" encoding="UTF-8"?>\n<AdvanceShipNotice version="2.1">\n  <Header>\n'
           f"    <AsnNo>{asn_no}</AsnNo>\n    <SupplierCode>{xml_escape(sup_txt)}</SupplierCode>\n"
           f"    <LocCode>{xml_escape(loc_txt)}</LocCode>\n    <ShipDate>{ship_txt}</ShipDate>\n"
           f"    <ShipTs>{ship_ts:%Y-%m-%d %H:%M:%S}</ShipTs>\n    <ReceiptTs>{rec_ts:%Y-%m-%d %H:%M:%S}</ReceiptTs>\n"
           f"  </Header>\n{lines_xml}</AdvanceShipNotice>\n")
    with open(os.path.join(D, "asn", f"asn_{seq:04d}.xml"), "w") as fh:
        fh.write(doc)
    asn_meta.append(asn_no)
print("wrote data/asn/*.xml", len(asn_meta))
