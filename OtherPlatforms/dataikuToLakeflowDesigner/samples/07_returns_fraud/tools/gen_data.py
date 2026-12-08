#!/usr/bin/env python3
"""Synthetic RETURNS_FRAUD source data (seeded, stdlib only). Writes CSVs into ../data/.
Dirty on purpose: trailing spaces, mixed case, accents, punctuation, empty vs NULL, bad dates,
duplicate lookup codes, orphan store ids, unknown reason codes, duplicate late-arriving rows,
stores without coordinates, returns far from the store (both sides of the 5 km radius)."""
import csv, math, os, random, datetime as dt

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "data")
rng = random.Random(20261208)

FIRST = ["Jörg", "Zoë", "Søren", "Léa", "Ökan", "Ángel", "Mária", "Anna", "Lukas", "Mehmet", "Sophie", "Tobias",
         "Jana", "Felix", "Elif", "Niklas", "Katharina", "Stefan", "Ines", "Paul", "Miriam", "Dominik", "Yusuf", "Greta"]
LAST = ["Müller", "Schäfer", "O'Brien", "García", "Nørgaard", "Dubois", "Kowalczyk", "Schmidt", "Weber", "Fischer",
        "Becker", "Hoffmann", "Krüger", "Wagner", "Richter", "Neumann", "Braun", "Zimmermann", "Hartmann", "Çelik",
        "Jansen", "Lindström", "Brandt", "Vogt"]
STREETS = ["Hauptstr.", "Bahnhofstr.", "Lindenweg", "Gartenweg", "Dorfstr.", "Schillerplatz", "Ringstr.", "Am Markt"]
CITIES = [("Berlin", "10115"), ("Hamburg", "20095"), ("München", "80331"), ("Köln", "50667"), ("Essen", "45127"),
          ("Leipzig", "04109"), ("Bremen", "28195"), ("Dresden", "01067"), ("Hannover", "30159"), ("Nürnberg", "90402")]
UAS = ["Mozilla/5.0 (iPhone; CPU iPhone OS 17_2 like Mac OS X) AppleWebKit/605.1.15 Version/17.2 Mobile/15E148 Safari/604.1",
       "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/120.0.6099.193 Mobile Safari/537.36",
       "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/119.0 Safari/537.36",
       "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Edg/120.0.0.0 Safari/537.36",
       "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_1) AppleWebKit/605.1.15 Version/17.1 Safari/605.1.15",
       "Mozilla/5.0 (X11; Linux x86_64; rv:121.0) Gecko/20100101 Firefox/121.0"]
REASONS = [("R01", "Changed mind", "CUSTOMER"), ("R02", "Wrong size", "FIT"), ("R03", "Damaged in transit (old)", "QUALITY"),
           ("R04", "Item not as described", "QUALITY"), ("R05", "Arrived late", "LOGISTICS"), ("R06", "Duplicate order", "ORDER"),
           ("R07", "Missing parts", "QUALITY"), ("R08", "Better price elsewhere", "CUSTOMER"), ("R09", "Gift not wanted", "CUSTOMER"),
           ("R10", "Defective on arrival", "QUALITY"), ("R11", "Wrong colour", "FIT"), ("R12", "Expired product", "QUALITY"),
           ("R13", "Receipt lost", "ADMIN"), ("R14", "Price adjustment", "ORDER"), ("R15", "Store closed", "LOGISTICS"),
           ("R16", "Subscription cancelled", "ORDER"), ("R17", "Allergy concern", "QUALITY"), ("R18", "Packaging broken", "LOGISTICS"),
           ("R19", "Language of manual", "QUALITY"), ("R20", "Accidental order", "CUSTOMER"), ("R21", "Warranty claim", "QUALITY"),
           ("R22", "Other", "ADMIN")]
CODES = [r[0] for r in REASONS]
MP_REASON_BLANK_RATE = 0.08


def accent_ascii(s):
    return (s.replace("ö", "oe").replace("ä", "ae").replace("ü", "ue").replace("ß", "ss").replace("Ö", "Oe")
             .replace("Ä", "Ae").replace("Ü", "Ue"))


def noisy_name(n):
    r = rng.random()
    if r < 0.30:
        return n.upper()
    if r < 0.45:
        return accent_ascii(n)
    if r < 0.55:
        return n.replace(" ", "  ").replace("O'", "O")
    if r < 0.63:
        i = rng.randrange(1, len(n) - 1)
        return n[:i] + n[i + 1:]               # one-char typo (deletion)
    if r < 0.70:
        parts = n.split(" ")
        return f"{parts[-1]}, {parts[0]}" if len(parts) > 1 else n   # inverted: usually misses the fuzzy threshold
    return n + " "


def noisy_addr(a):
    r = rng.random()
    if r < 0.5:
        return a.replace("str.", "strasse").replace("Str.", "Strasse")
    if r < 0.7:
        return accent_ascii(a)
    if r < 0.8:
        return a.upper()
    return a


def ts_iso(d):
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def ts_sql(d):
    return d.strftime("%Y-%m-%d %H:%M:%S")


def jitter(lat, lon, km):
    dlat = km / 111.0
    dlon = km / (111.0 * math.cos(math.radians(lat)))
    return round(lat + rng.uniform(-dlat, dlat), 6), round(lon + rng.uniform(-dlon, dlon), 6)


def write(name, header, rows):
    with open(os.path.join(OUT, name), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    print(f"{name:28s} {len(rows)} rows")


def main():
    os.makedirs(OUT, exist_ok=True)
    # ---------------------------------------------------------------- stores (40)
    stores = []
    for i in range(1, 41):
        sid = f"S{i:03d}"
        city, plz = CITIES[i % len(CITIES)]
        lat, lon = round(rng.uniform(48.5, 53.5), 6), round(rng.uniform(7.0, 13.5), 6)
        name = f"Store {city} {i:02d}"
        if sid == "S033":
            name = name + "  "                      # trailing spaces
        if sid == "S037":
            lat, lon = "", ""                       # no coordinates -> NULL geo point
        stores.append([sid, name, f"{rng.choice(STREETS)} {rng.randint(1, 120)}", city, plz, lat, lon,
                       "OPEN" if i % 9 else "REFIT"])
    write("stores.csv", ["store_id", "store_name", "address", "city", "postcode", "lat", "lon", "store_status"], stores)
    geo = {s[0]: (float(s[5]), float(s[6])) if s[5] != "" else None for s in stores}

    regions = []
    for s in stores:
        if s[0] in ("S038", "S039", "S040"):      # not in the region table -> RIGHT join drops their returns
            continue
        regions.append([s[0], "NORTH" if float(s[5] or 0) > 51 else "SOUTH"])
    write("store_regions.csv", ["store_id", "region"], regions)

    write("channel_policy.csv", ["channel", "max_days_to_return", "policy_note", "valid_from", "valid_to"],
          [["online", 30, "Ship-back label issued", "2025-01-01", "2026-12-31"],
           ["instore", 14, "Receipt required", "2025-01-01", "2026-12-31"],
           ["marketplace", 45, "Marketplace policy", "2025-01-01", "2025-09-30"],   # policy lapsed: WITHIN_RANGE misses
           ["archive", 0, "Read-only archive channel (no rows yet)", "2019-01-01", "2019-12-31"]])

    # ---------------------------------------------------------------- reason codes (dup R03, R99)
    rc = [[c, d, cat, "2020-01-01"] for c, d, cat in REASONS]
    rc[2] = ["R03", "Damaged in transit (old)", "QUALITY", "2023-01-01"]
    rc.append(["R03", "Damaged on arrival", "QUALITY", "2025-03-01"])
    rc.append(["R99", "Unspecified", "ADMIN", "2020-01-01"])
    write("reason_codes.csv", ["code", "description", "category", "effective_from"], rc)

    # ---------------------------------------------------------------- customers (900 + 60 dirty duplicates)
    customers = []
    for i in range(1, 901):
        cid = f"C{i:06d}"
        fn, ln = rng.choice(FIRST), rng.choice(LAST)
        street, (city, plz) = rng.choice(STREETS), rng.choice(CITIES)
        addr = f"{street} {rng.randint(1, 200)}, {plz} {city}"
        seg = rng.choice(["Gold", "Silver", "Bronze", "Bronze", ""])
        country = rng.choice(["DE", "DE", "DE", "AT", "CH"])
        tenure = rng.choice([f"{rng.randint(2015, 2025)}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}",
                             f"{rng.randint(1, 28):02d}.{rng.randint(1, 12):02d}.{rng.randint(2015, 2025)}"])
        if rng.random() < 0.01:
            tenure = "31.02.2021"                  # bad date -> NULL
        customers.append([cid, f"{fn} {ln}", addr, f"{fn.lower()}.{ln.lower()}{i}@example.org".replace("'", ""),
                          seg, country, tenure, (fn, ln)])
    dups = []
    for c in rng.sample(customers, 60):
        d = list(c[:7])
        d[1] = " " + d[1] + " "                    # spaces only: identical after TRIM
        d[4] = d[4].lower()                        # case only: identical after UPPER
        d[5] = " " + d[5].lower() if rng.random() < 0.5 else d[5]
        dups.append(d)
    cust_rows = [c[:7] for c in customers] + dups
    rng.shuffle(cust_rows)
    write("customers_raw.csv", ["customer_id", "full_name", "address", "email", "segment", "country", "tenure_start"], cust_rows)
    cust_by_id = {c[0]: c for c in customers}

    # ---------------------------------------------------------------- purchases (6000)
    start, end = dt.datetime(2025, 5, 1), dt.datetime(2025, 11, 30)
    purchases = []
    for i in range(1, 6001):
        cid = f"C{rng.randint(1, 900):06d}"
        sid = f"S{rng.randint(1, 40):03d}" if rng.random() > 0.02 else "S999"   # orphan store
        ts = start + dt.timedelta(seconds=rng.randrange(int((end - start).total_seconds())))
        amt = "" if rng.random() < 0.01 else f"{rng.uniform(4, 480):.2f}"
        cur = "USD" if rng.random() < 0.03 else "EUR"
        purchases.append([f"P{i:06d}", cid, sid, ts_sql(ts), amt, cur, ts])
    write("purchases.csv", ["purchase_id", "customer_id", "store_id", "purchase_ts", "amount", "currency"],
          [p[:6] for p in purchases])
    pur_by_id = {p[0]: p for p in purchases}
    usable = [p for p in purchases if p[2] != "S999" and p[5] == "EUR" and p[4] != ""]

    # ---------------------------------------------------------------- returns
    def ret_date(p):
        return p[6] + dt.timedelta(days=rng.randint(1, 60), seconds=rng.randrange(86400))

    online, instore, market, legacy = [], [], [], []
    for i, p in enumerate(rng.sample(usable, 900), 1):
        cust = cust_by_id[p[1]]
        d = ret_date(p)
        store = geo.get(p[2])
        if store and rng.random() < 0.75:
            lat, lon = jitter(store[0], store[1], rng.uniform(0.2, 3.0))
        elif store and rng.random() < 0.5:
            lat, lon = jitter(store[0], store[1], rng.uniform(6.0, 25.0))
        else:
            lat, lon = "", ""
        ip = f"{rng.choice([85, 91, 176, 2, 46])}.{rng.randint(0, 255)}.{rng.randint(0, 255)}.{rng.randint(1, 254)}"
        k = rng.choice([1, 1, 2, 3])
        reasons = rng.sample(CODES, k)
        code = reasons[0]
        payload = {"reason": {"code": code, "detail": "auto"}, "reasons": reasons,
                   "refund": {"amount": f"{rng.uniform(10, 420):.2f}", "restock_fee": rng.choice(["0.00", "5.00", "9.90"])}}
        import json
        online.append([f"ON{i:06d}", p[0], noisy_name(cust[7][0] + " " + cust[7][1]), noisy_addr(cust[2]),
                       ts_iso(d), ip, rng.choice(UAS), lat, lon, json.dumps(payload, ensure_ascii=False, separators=(",", ":"))])
    for i, p in enumerate(rng.sample(usable, 1200), 1):
        cust = cust_by_id[p[1]]
        d = ret_date(p)
        store = geo.get(p[2])
        if store is None:
            lat, lon = "", ""
        elif rng.random() < 0.8:
            lat, lon = jitter(store[0], store[1], rng.uniform(0.1, 4.8))
        elif rng.random() < 0.5:
            lat, lon = jitter(store[0], store[1], rng.uniform(4.9, 5.2))   # boundary band
        else:
            lat, lon = jitter(store[0], store[1], rng.uniform(5.3, 30.0))
        code = rng.choice(CODES) if rng.random() > 0.03 else "RX7"       # RX7: not in lookup
        amt = "" if rng.random() < 0.02 else f"{rng.uniform(5, 399):.2f}"
        instore.append([f"IS{i:06d}", p[0], p[2], noisy_name(cust[7][0] + " " + cust[7][1]), noisy_addr(cust[2]),
                        ts_sql(d), amt, code, lat, lon])
    instore += rng.sample(instore, 15)                                  # late-arriving exact duplicates
    for i, p in enumerate(rng.sample(usable, 500), 1):
        cust = cust_by_id[p[1]]
        d = ret_date(p)
        code = "" if rng.random() < MP_REASON_BLANK_RATE else rng.choice(CODES)
        market.append([f"MP{i:06d}", p[0], noisy_name(cust[7][0] + " " + cust[7][1]), noisy_addr(cust[2]),
                       d.strftime("%Y-%m-%d"), f"{rng.uniform(5, 300):.2f}", code])
    for i, p in enumerate(rng.sample(usable, 300), 1):
        cust = cust_by_id[p[1]]
        d = ret_date(p)
        ds = d.strftime("%d.%m.%Y")
        if rng.random() < 0.04:
            ds = "31.02.2025"                                           # bad date: row dropped in prep
        legacy.append([f"LG{i:06d}", p[0], p[2], noisy_name(cust[7][0] + " " + cust[7][1]), noisy_addr(cust[2]),
                       ds, f"{rng.uniform(3, 250):.2f}", rng.choice(CODES)])
    write("returns_online_raw.csv", ["return_id", "purchase_id", "customer_name", "ship_address", "return_ts", "client_ip",
                                     "user_agent", "return_lat", "return_lon", "return_payload"], online)
    write("returns_instore.csv", ["return_id", "purchase_id", "store_id", "customer_name", "customer_address", "return_ts",
                                  "refund_amount", "reason_code", "return_lat", "return_lon"], instore)
    write("returns_marketplace_raw.csv", ["return_id", "purchase_id", "buyer_name", "buyer_address", "return_date",
                                          "refund_amount", "reason_code"], market)
    write("returns_legacy_raw.csv", ["ret_no", "purchase_id", "store_id", "cust_nm", "cust_addr", "ret_dt", "amt", "rsn"], legacy)

    # ---------------------------------------------------------------- watchlist (250): 40 real customers + noise
    wl = []
    real = rng.sample(customers, 40)
    for c in real:
        n = c[7][0] + " " + c[7][1]
        nm = n.upper() if rng.random() < 0.3 else accent_ascii(n) if rng.random() < 0.5 else n.replace("ü", "u.")
        wl.append([f"W{len(wl) + 1:04d}", nm, noisy_addr(c[2]), rng.choice(["HIGH", "MED"])])
    for _ in range(210):
        wl.append([f"W{len(wl) + 1:04d}", f"{rng.choice(FIRST)} {rng.choice(LAST)}",
                   f"{rng.choice(STREETS)} {rng.randint(1, 200)}, {rng.choice(CITIES)[1]} {rng.choice(CITIES)[0]}",
                   rng.choice(["HIGH", "MED", "LOW"])])
    write("watchlist_raw.csv", ["watch_id", "name", "address", "risk_flag"], wl)


if __name__ == "__main__":
    main()
