#!/usr/bin/env python3
"""Seeded synthetic data for the IDMC loyalty test (infa_03). Writes ../data/*.csv and ../data/loyalty_events.json.

Dirty data on purpose: mixed-case / padded keys, NULL vs '' emails, bad timestamps (Feb 30), zero/NULL quantities,
VOID/NULL statuses, duplicate member rows, unknown stale tiers, malformed device JSON, late-arriving transactions
(before the watermark but never loaded), orphan member ids, a redemption burst (fraud), exact-tie redemption times.
Only stdlib. Deterministic: random.Random(20261207).
"""
import csv, datetime as dt, json, os, random

R = random.Random(20261207)
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")
HIST = os.path.join(DATA, "hist")
os.makedirs(HIST, exist_ok=True)

WM = "2026-10-31 00:00:00"           # $$LastRunTime seed in lo_watermark
AS_OF = "2026-12-07"

FIRST = ["Anna", "Busra", "Jan", "Ole", "Marta", "Tomasz", "Lena", "Yusuf", "Sofia", "Lukas", "Eva", "Mehmet", "Nina", "Paul", "Ilse"]
LAST = ["Mueller", "Schmidt", "O'Neil", "Meyer-Schmidt", "Yilmaz", "Kowalski", "Becker", "Fischer", "Wagner", "de Vries", "Koch", "Hoffmann"]
DOMAINS = ["example.com", "mail.example.de", "test.example.org"]
TIERS = ["BRONZE", "SILVER", "GOLD", "PLATINUM"]
CATS = ["GROCERY", "BEAUTY", "WINE", "GIFTCARD", "HOUSEHOLD"]


def ts_rand(lo, hi):
    span = int((hi - lo).total_seconds())
    return lo + dt.timedelta(seconds=R.randrange(span))


def fmt(t):
    return t.strftime("%Y-%m-%d %H:%M:%S")


def maybe(p, val, alt=None):
    return val if R.random() < p else alt


# ---------------------------------------------------------------- members (dirty CSV master, 600 + 40 dup rows)
members, member_ids = [], []
for i in range(1, 601):
    mid = f"M{1000 + i:05d}"
    member_ids.append(mid)
    first, last = R.choice(FIRST), R.choice(LAST)
    email = f"{first}.{last}{i}@{R.choice(DOMAINS)}".lower().replace("'", "").replace(" ", "")
    email = maybe(0.08, None, maybe(0.04, "", maybe(0.10, email.upper(), email + " ")))
    phone = R.choice([f"+49 170 {R.randrange(10**7):07d}", f"0170-{R.randrange(10**7):07d}", f"+43 664 {R.randrange(10**6):06d}"])
    phone = maybe(0.05, None, maybe(0.03, "", phone))
    card = None if R.random() < 0.40 else "".join(str(R.randrange(10)) for _ in range(16))
    if card and R.random() < 0.30:
        card = " ".join(card[k:k + 4] for k in range(0, 16, 4))
    postal = f"{R.randrange(10000, 99999)}"
    postal = maybe(0.05, " " + postal, maybe(0.02, None, postal))
    tier = R.choices(TIERS, weights=[45, 30, 17, 8])[0]
    tier_src = maybe(0.03, None, maybe(0.02, "XX", maybe(0.10, tier.lower() + " ", maybe(0.05, tier.capitalize(), tier))))
    key = mid if R.random() > 0.06 else (" " + mid.lower() + " " if R.random() < 0.5 else mid.lower())
    enrolled = dt.date(2018, 1, 1) + dt.timedelta(days=R.randrange(0, 8 * 365))
    upd = ts_rand(dt.datetime(2026, 1, 1), dt.datetime(2026, 12, 6, 23, 59))
    members.append({"member_id": key, "first_name": first.lower() if R.random() < 0.05 else first,
                    "last_name": last, "email": email, "phone": phone, "card_pan": card, "postal_code": postal,
                    "country_code": maybe(0.05, None, maybe(0.05, "de", "DE")), "tier_code": tier_src,
                    "status": R.choices(["ACTIVE", "INACTIVE"], weights=[92, 8])[0],
                    "enrolled_date": enrolled.isoformat(), "updated_at": fmt(upd)})
# duplicate member rows: an older version with a different postal code and tier
for mid in R.sample(member_ids, 40):
    base = next(m for m in members if m["member_id"].strip().upper() == mid)
    old = dict(base)
    old["postal_code"] = f"{R.randrange(10000, 99999)}"
    old["tier_code"] = R.choice(TIERS)
    old["updated_at"] = fmt(dt.datetime(2026, 1, 1) + dt.timedelta(days=R.randrange(200)))
    members.append(old)
R.shuffle(members)
with open(os.path.join(DATA, "members.csv"), "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(members[0].keys()))
    w.writeheader(); w.writerows(members)

# ---------------------------------------------------------------- reference tables
TIER_RULES = [("BRONZE", "0.00", "500.00", "1.00"), ("SILVER", "500.00", "1500.00", "1.25"),
              ("GOLD", "1500.00", "4000.00", "1.50"), ("PLATINUM", "4000.00", "", "2.00")]
with open(os.path.join(DATA, "tier_rules.csv"), "w", newline="") as f:
    w = csv.writer(f); w.writerow(["tier_code", "min_spend", "max_spend", "multiplier"]); w.writerows(TIER_RULES)

CAMPAIGNS = [("C01", "GROCERY", "2026-01-01", "2026-06-30", "1.50"),
             ("C02", "GROCERY", "2026-07-01", "2026-09-30", "2.00"),
             ("C03", "BEAUTY ", "2026-03-01", "", "1.25"),          # trailing space in the key, open-ended window
             ("C04", "WINE", "2026-10-01", "2026-12-31", "1.10")]
with open(os.path.join(DATA, "campaigns.csv"), "w", newline="") as f:
    w = csv.writer(f); w.writerow(["campaign_id", "category", "start_date", "end_date", "campaign_mult"]); w.writerows(CAMPAIGNS)

OFFERS = [("O01", "BRONZE", "Coffee voucher"), ("O02", "BRONZE", "Free delivery"), ("O03", "SILVER", "5 EUR off wine"),
          ("O04", "SILVER", "Double points weekend"), ("O05", "SILVER", "Free delivery"), ("O06", "GOLD", "Spa day"),
          ("O07", "GOLD", "Double points weekend"), ("O08", "GOLD", "Partner airline miles"), ("O09", "PLATINUM", "Concierge line"),
          ("O10", "PLATINUM", "Partner airline miles"), ("O11", "PLATINUM", "Spa day"), ("O12", "BRONZE", "Newsletter bonus")]
with open(os.path.join(DATA, "partner_offers.csv"), "w", newline="") as f:
    w = csv.writer(f); w.writerow(["offer_id", "tier_code", "offer_name"]); w.writerows(OFFERS)

with open(os.path.join(DATA, "tier_api_mock.csv"), "w", newline="") as f:
    w = csv.writer(f); w.writerow(["member_id", "api_tier_code"])
    for mid in member_ids:
        w.writerow([mid, R.choice(TIERS) if R.random() < 0.35 else R.choices(TIERS, weights=[45, 30, 17, 8])[0]])

with open(os.path.join(DATA, "lo_watermark.csv"), "w", newline="") as f:
    w = csv.writer(f); w.writerow(["process_name", "last_run_ts"]); w.writerow(["LO_EVENTS_FLATTEN", WM])

# ---------------------------------------------------------------- transactions (nested JSON, member -> transactions)
ev_members = []
txns_all = []   # flat list for the reference of hist (generator-side only)
late_ids = set()
tx_seq = 0
rd_seq = 0
for mid in member_ids:
    if R.random() < 0.15:
        continue                                   # members without any transactions
    n = R.choices([1, 2, 3, 4, 5, 6, 8, 10], weights=[25, 25, 18, 12, 8, 5, 4, 3])[0]
    txs = []
    for _ in range(n):
        tx_seq += 1
        ts = ts_rand(dt.datetime(2025, 3, 1), dt.datetime(2026, 12, 7))   # starts before the 12-month window so lots expire
        t = {"txn_id": f"T{tx_seq:07d}", "txn_ts": fmt(ts)}
        if R.random() < 0.01:
            t["txn_ts"] = t["txn_ts"].replace("-", "-", 1)[:5] + "02-30" + t["txn_ts"][10:]   # Feb 30: bad date
        t["store_id"] = maybe(0.03, f"s{R.randrange(1, 60):03d}", f"S{R.randrange(1, 60):03d}")
        t["status"] = R.choices(["POSTED", "posted ", "REVERSED", "VOID", None], weights=[80, 5, 3, 5, 7])[0]
        dev = R.random()
        if dev < 0.05:
            t["device"] = None
        elif dev < 0.08:
            t["device"] = '{"os":"iOS",'          # malformed -> NULL os / app_ver
        else:
            t["device"] = json.dumps({"os": R.choice(["iOS", "Android"]), "app_ver": R.choice(["5.2.1", "5.3.0", "4.9.9"])})
        lines = []
        for ln in range(1, R.choice([1, 2, 2, 3, 4]) + 1):
            qty = R.choices([1, 2, 3, 4, 5, 6, 0, None], weights=[30, 25, 15, 10, 8, 5, 1, 1])[0]
            unit = round(R.uniform(2.5, 240.0), 2)
            disc = maybe(0.10, None, round(R.choice([0, 0.5, 1.0, 2.25, 3.0]), 2))
            lines.append({"line_no": ln, "sku": f"SKU{R.randrange(1, 300):04d}",
                          "category": R.choice(CATS) if R.random() > 0.05 else maybe(0.5, None, "  "),
                          "qty": qty, "unit_price": unit, "discount_amt": disc,
                          "is_refund": R.choices(["N", "Y", None], weights=[90, 5, 5])[0]})
        t["line_items"] = lines
        if lines and R.random() < 0.10 or R.random() < 0.02:
            t["redemptions"] = [{"redeem_id": f"R{rd_seq + k + 1:07d}",
                                 "redeem_ts": fmt(ts + dt.timedelta(minutes=R.randrange(0, 600))),
                                 "reward_code": R.choice(["REW-A", "rew-b ", "REW-C"]),
                                 "points_used": 0 if R.random() < 0.01 else R.randrange(2, 17) * 50}
                                for k in range(R.choice([1, 1, 2]))]
            rd_seq += len(t["redemptions"])
        coupons = [None, None, None]
        if R.random() < 0.30:
            coupons[0] = "CPN-" + "".join(R.choice("ABCDEFGH") for _ in range(4))
            coupons[1] = R.choice(["", None, "CPN-ZZQQ"])
            coupons[2] = R.choice(["", "  ", None])
        t["coupon_1"], t["coupon_2"], t["coupon_3"] = coupons
        txs.append(t)
    ev_members.append({"member_id": (mid if R.random() > 0.05 else " " + mid.lower()), "transactions": txs})

# fraud bursts: three members each redeem 5 times within two hours on one day (ties included)
for em in R.sample(ev_members, 3):
    if not em["transactions"]:
        continue
    t0 = em["transactions"][-1]
    base = dt.datetime.strptime(t0["txn_ts"], "%Y-%m-%d %H:%M:%S") if t0["txn_ts"][5:7] != "02" else dt.datetime(2026, 11, 3, 12, 0)
    burst = []
    for k in range(5):
        rd_seq += 1
        burst.append({"redeem_id": f"R{rd_seq:07d}", "redeem_ts": fmt(base + dt.timedelta(minutes=[0, 0, 40, 75, 110][k])),
                      "reward_code": "REW-A", "points_used": 250})
    t0.setdefault("redemptions", []).extend(burst)
    t0["status"] = "POSTED"; t0["txn_ts"] = fmt(base)

# controlled rank tie at the Top-2 cutoff: member A 10500.00 (rank 1), members B and C 9999.00 each (both rank 2).
# RANK() <= 2 returns 3 rows; "at most N rows" would keep one of B/C. Members chosen among those with no transactions.
have = {em["member_id"].strip().upper() for em in ev_members}
free = sorted(m for m in member_ids if m not in have)
for who, amt in zip(free[:3], [10500.00, 9999.00, 9999.00]):
    tx_seq += 1
    ev_members.append({"member_id": who, "transactions": [{"txn_id": f"T{tx_seq:07d}", "txn_ts": "2026-06-15 12:00:00", "store_id": "S010",
        "status": "POSTED", "device": None, "line_items": [{"line_no": 1, "sku": "SKU0999", "category": "HOUSEHOLD", "qty": 1,
        "unit_price": amt, "discount_amt": 0, "is_refund": "N"}], "redemptions": [], "coupon_1": None, "coupon_2": None, "coupon_3": None}]})
# .xx5 rounding boundary: a SILVER member (multiplier 1.25, no campaign) buys 1 x 1.20 -> 1.50 points exactly, ROUND HALF_UP = 2.
# A double-precision pipeline computes 1.4999999... and rounds to 1.
_latest_tier = {}
for _m in members:
    _k = _m["member_id"].strip().upper()
    if _k not in _latest_tier or _m["updated_at"] > _latest_tier[_k][0]:
        _latest_tier[_k] = (_m["updated_at"], _m["tier_code"])
silver = sorted(k for k, (_, t) in _latest_tier.items() if t == "SILVER")[:2]
for who in silver:
    tx_seq += 1
    ev_members.append({"member_id": who, "transactions": [{"txn_id": f"T{tx_seq:07d}", "txn_ts": "2026-11-20 09:00:00", "store_id": "S011",
        "status": "POSTED", "device": None, "line_items": [{"line_no": 1, "sku": "SKU0777", "category": "HOUSEHOLD", "qty": 1,
        "unit_price": 1.20, "discount_amt": None, "is_refund": "N"}], "redemptions": [], "coupon_1": None, "coupon_2": None, "coupon_3": None}]})

# late-arriving: 12 valid transactions with txn_ts <= watermark that never reached the staging history
all_tx = [t for em in ev_members for t in em["transactions"]]
def valid_ts(s):
    try:
        dt.datetime.strptime(s, "%Y-%m-%d %H:%M:%S"); return True
    except ValueError:
        return False
cands = [t for t in all_tx if valid_ts(t["txn_ts"]) and t["txn_ts"] <= WM and t["status"] and t["status"].strip().upper() in ("POSTED", "REVERSED")]
for t in R.sample(cands, 12):
    late_ids.add(t["txn_id"])

with open(os.path.join(DATA, "loyalty_events.json"), "w") as f:
    json.dump(ev_members, f, indent=1)

# orphan member events (ids not in the master), appended as a separate member object
ev_members.append({"member_id": "M09999", "transactions": [
    {"txn_id": "T9999001", "txn_ts": "2026-11-20 10:15:00", "store_id": "S001", "status": "POSTED", "device": None,
     "line_items": [{"line_no": 1, "sku": "SKU0001", "category": "WINE", "qty": 2, "unit_price": 12.50, "discount_amt": 0, "is_refund": "N"}],
     "redemptions": [], "coupon_1": None, "coupon_2": None, "coupon_3": None}]})
with open(os.path.join(DATA, "loyalty_events.json"), "w") as f:
    json.dump(ev_members, f, indent=1)

# ---------------------------------------------------------------- hist seed: the staging state BEFORE this run
# = every valid transaction with txn_ts <= watermark that was loaded in an earlier run (late arrivals were not),
# passed through the same staging filters the mapping applies (status, qty, unit price, non-blank coupon, points > 0).
def norm_status(s):
    return s.strip().upper() if s is not None else None

def staged(keep_ts_rule):
    L, RD, CP = [], [], []
    for em in ev_members:
        mid = em["member_id"].strip().upper()
        for t in em["transactions"]:
            if not keep_ts_rule(t) or norm_status(t["status"]) not in ("POSTED", "REVERSED"):
                continue
            dev = {}
            try:
                dev = json.loads(t["device"]) if t["device"] else {}
            except (ValueError, TypeError):
                dev = None
            for ln in t["line_items"]:
                if ln["qty"] is None or ln["qty"] <= 0 or ln["unit_price"] is None:
                    continue
                net = round(ln["qty"] * ln["unit_price"] - (ln["discount_amt"] or 0), 2)
                L.append([t["txn_id"], ln["line_no"], mid, t["txn_ts"], (t["store_id"] or "").strip().upper(),
                          norm_status(t["status"]), ln["sku"], (ln["category"] or "").strip().upper() or "UNKNOWN",
                          ln["qty"], f"{ln['unit_price']:.2f}", ("" if ln["discount_amt"] is None else f"{ln['discount_amt']:.2f}"), f"{net:.2f}",
                          "Y" if (ln["is_refund"] or "N") == "Y" else "N",
                          (dev or {}).get("os") if dev else None, (dev or {}).get("app_ver") if dev else None])
            for rd in t.get("redemptions", []):
                if rd["points_used"] and rd["points_used"] > 0:
                    RD.append([rd["redeem_id"], t["txn_id"], mid, rd["redeem_ts"], rd["reward_code"].strip().upper(), rd["points_used"]])
            for k in (1, 2, 3):
                c = t.get(f"coupon_{k}")
                if c is not None and c.strip() != "":
                    CP.append([t["txn_id"], mid, k, c.strip().upper()])
    return L, RD, CP

L, RD, CP = staged(lambda t: valid_ts(t["txn_ts"]) and t["txn_ts"] <= WM and t["txn_id"] not in late_ids)
with open(os.path.join(HIST, "stg_txn_line_hist.csv"), "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["txn_id", "line_no", "member_id", "txn_ts", "store_id", "txn_status", "sku", "category", "qty", "unit_price", "discount_amt", "net_amount", "is_refund", "device_os", "device_app_ver"])
    w.writerows(L)
with open(os.path.join(HIST, "stg_redemption_hist.csv"), "w", newline="") as f:
    w = csv.writer(f); w.writerow(["redeem_id", "txn_id", "member_id", "redeem_ts", "reward_code", "points_used"]); w.writerows(RD)
with open(os.path.join(HIST, "stg_coupon_hist.csv"), "w", newline="") as f:
    w = csv.writer(f); w.writerow(["txn_id", "member_id", "occurrence_no", "coupon_code"]); w.writerows(CP)


# ---------------------------------------------------------------- SCD2 dimension seed (member_key, current rows as of the last run)
latest = {}
for m in members:
    k = m["member_id"].strip().upper()
    if k not in latest or m["updated_at"] > latest[k]["updated_at"]:
        latest[k] = m
dim_rows = []
key = 0
def norm_tier(x):
    return x.strip().upper() if x and x.strip() else x
for k in sorted(latest):
    m = latest[k]
    key += 1
    tier = norm_tier(m["tier_code"])
    email = (m["email"] or "").strip().lower() or None
    postal = (m["postal_code"] or "").strip() or None
    if R.random() < 0.25:                       # stale in the dimension -> CHANGED on this run
        tier = R.choice(TIERS)
    if R.random() < 0.05:                       # not yet in the dimension -> NEW on this run
        continue
    dim_rows.append([key, k, tier, postal, email, "2025-06-01", "9999-12-31", "Y"])
# 30 members with an earlier, already expired version
for k in R.sample(sorted(latest), 30):
    key += 1
    dim_rows.append([key, k, R.choice(TIERS), "00000", None, "2024-01-01", "2025-12-31", "N"])
R.shuffle(dim_rows)
with open(os.path.join(DATA, "dim_member_hist.csv"), "w", newline="") as f:
    w = csv.writer(f); w.writerow(["member_key", "member_id", "tier_code", "postal_code", "email", "valid_from", "valid_to", "current_flag"]); w.writerows(dim_rows)

print("members", len(members), "event members", len(ev_members), "txns", len(all_tx),
      "late", len(late_ids), "lines", sum(len(t["line_items"]) for em in ev_members for t in em["transactions"]))
