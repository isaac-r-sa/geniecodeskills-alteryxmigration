#!/usr/bin/env python3
"""Independent reference implementation with DATAIKU DSS semantics (plain Python, stdlib only).
It reads ONLY the raw CSVs in data/ and never looks at Designer output.
Usage: expected.py <data_dir> <expected_out_dir>

DSS semantics encoded here (documented choices, see LEARNINGS.md):
  * TRIM strips whitespace; TO_UPPER / FillEmpty / FindReplace(LOWERCASE normalization) as the Prepare recipe.
  * round(x) = Java Math.round = floor(x + 0.5) on IEEE doubles (not banker's, not away-from-zero).
  * DateParser tries formats in order, strict parsing, unparsable -> null.
  * TopN: order by signup_date DESC nulls last, row_id DESC, first 1 per customer.
  * SQL NTILE / PERCENT_RANK / DENSE_RANK with explicit tie-breakers where the source is ambiguous.
  * Attribution window is INCLUSIVE: 0 <= order_ts - contact_ts <= 14 days.
  * Uplift uses ratio-of-sums (pooled rates), never an average of segment rates.
"""
import csv, math, os, sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from fractions import Fraction

DATA, OUT = sys.argv[1], sys.argv[2]
os.makedirs(OUT, exist_ok=True)
AS_OF = date(2026, 11, 30)
WIN_DAYS = 14


def rd(name):
    with open(os.path.join(DATA, name), newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def half_up(x, places=2):
    """Java Math.round(x * 10^p) / 10^p semantics."""
    m = 10 ** places
    return math.floor(x * m + 0.5) / m


def norm_key(s):
    return (s or "").strip().upper()


def parse_date(s):
    s = (s or "").strip()
    for fmt in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def write(name, cols, rows):
    with open(os.path.join(OUT, name + ".csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in rows:
            w.writerow(["" if r.get(c) is None else r.get(c) for c in cols])
    print(f"{name:24s} {len(rows):6d} rows")


# ============================================================ CRM_CORE
# ---- prep_customers (Prepare recipe)
CUST_MAP = {"germany": "DE", "deutschland": "DE", "austria": "AT", "österreich": "AT"}
customers = []
for r in rd("crm_customers_raw.csv"):
    cid = norm_key(r["customer_id"])                       # TRIM, TO_UPPER
    if cid == "":                                          # RemoveRowsOnEmpty customer_id
        continue
    fn = (r["first_name"] or "").strip()                   # TRIM; COALESCE(TRIM(first_name), '')
    country = (r["country"] or "").strip()                 # TRIM
    if country == "":                                      # FillEmptyWithValue 'XX'
        country = "XX"
    mapped = CUST_MAP.get(country.lower(), country)        # FindReplace, normalization LOWERCASE
    country_iso = mapped.upper()                           # TO_UPPER country_iso
    sd = parse_date(r["signup_date"])                      # DateParser [yyyy-MM-dd, dd.MM.yyyy]
    tier = (r["loyalty_tier"] or "").strip()               # TRIM
    if tier == "":                                         # FillEmptyWithValue 'STANDARD'
        tier = "STANDARD"
    tier = tier.upper()
    tier_rank = 4 if tier == "PLATINUM" else 3 if tier == "GOLD" else 2 if tier == "SILVER" else 1
    display = ("Guest" if fn == "" else fn) + " - " + cid
    tenure = (AS_OF - sd).days if sd else None
    customers.append({
        "row_id": int(r["row_id"]), "customer_id": cid, "first_name": fn, "country_iso": country_iso,
        "signup_date": sd.isoformat() if sd else None, "_sd": sd, "loyalty_tier": tier, "tier_rank": tier_rank,
        "display_name": display, "tenure_days": tenure, "signup_year": sd.year if sd else None,
    })

# ---- topn_customer_latest: per customer_id, signup_date DESC NULLS LAST, row_id DESC, first 1
by_c = defaultdict(list)
for c in customers:
    by_c[c["customer_id"]].append(c)
dedup = []
for cid, rows in by_c.items():
    rows.sort(key=lambda x: (x["_sd"] is None, -(x["_sd"].toordinal()) if x["_sd"] else 0, -x["row_id"]))
    dedup.append(rows[0])
dedup.sort(key=lambda x: x["customer_id"])
COLS_DEDUP = ["row_id", "customer_id", "first_name", "country_iso", "signup_date", "loyalty_tier", "tier_rank",
              "display_name", "tenure_days", "signup_year"]
write("crm_customers_dedup", COLS_DEDUP, dedup)
sig = {c["customer_id"]: c for c in dedup}

# ---- prep_txn
txns = []
for r in rd("crm_transactions_raw.csv"):
    cid = norm_key(r["customer_id"])
    if cid == "":                                          # RemoveRowsOnEmpty customer_id
        continue
    d = parse_date(r["txn_date"])                          # DateParser
    if d is None:                                          # RemoveRowsOnEmpty txn_date
        continue
    store = norm_key(r["store_id"])
    ch = norm_key(r["channel"])
    if ch == "":                                           # FillEmpty channel 'UNKNOWN'
        ch = "UNKNOWN"
    amt = float(r["amount_eur"])
    amt_r = half_up(amt, 2)                                # round(amount*100)/100
    txns.append({"txn_id": r["txn_id"], "customer_id": cid, "txn_date": d, "store_id": store,
                 "amount_eur": amt_r, "channel": ch, "is_refund": 1 if amt < 0 else 0})

# ---- join_txn_customer (LEFT join on customer_id; computed column uses unselected signup_date)
joined = []
for t in txns:
    c = sig.get(t["customer_id"])
    joined.append(dict(t, country_iso=c["country_iso"] if c else None,
                       tier_rank=c["tier_rank"] if c else None,
                       tenure_at_txn=(t["txn_date"] - c["_sd"]).days if (c and c["_sd"]) else None,
                       _sd=c["_sd"] if c else None))

# ---- window_txn_running: partition customer, order txn_date ASC, txn_id ASC, ROWS frame
by_cust = defaultdict(list)
for j in joined:
    by_cust[j["customer_id"]].append(j)
for cust, rows in by_cust.items():
    rows.sort(key=lambda x: (x["txn_date"], x["txn_id"]))
    running = 0.0
    prev = None
    for i, x in enumerate(rows):
        running = running + x["amount_eur"]
        x["amount_eur_running"] = running
        x["txn_gap_days"] = (x["txn_date"] - prev).days if prev is not None else None   # lag(txn_date,1)
        x["row_number"] = i + 1
        prev = x["txn_date"]

# ---- group_rfm (keys customer_id, country_iso)
grp = defaultdict(list)
for j in joined:
    grp[(j["customer_id"], j["country_iso"])].append(j)
groups = []
for (cust, ctry), rows in grp.items():
    amts = [x["amount_eur"] for x in rows]
    gaps = [x["txn_gap_days"] for x in rows if x["txn_gap_days"] is not None]
    groups.append({
        "customer_id": cust, "country_iso": ctry,
        "txn_date_max": max(x["txn_date"] for x in rows),
        "count": len(rows),
        "amount_eur_sum": sum(amts),
        "amount_eur_avg": sum(amts) / len(amts),
        "amount_eur_running_max": max(x["amount_eur_running"] for x in rows),
        "store_id_distinct": len({x["store_id"] for x in rows}),
        "is_refund_sum": sum(x["is_refund"] for x in rows),
        "avg_gap_days": (sum(gaps) / len(gaps)) if gaps else None,
    })


# ---- sql_rfm_scores (NTILE(5) with customer_id tie-breaker, PERCENT_RANK, DENSE_RANK)
def ntile(rows, key, k=5):
    rows = sorted(rows, key=key)
    n = len(rows)
    q, r = divmod(n, k)
    sizes = [q + 1] * r + [q] * (k - r)
    out, i = {}, 0
    for b, sz in enumerate(sizes, start=1):
        for _ in range(sz):
            out[id(rows[i])] = b
            i += 1
    return out


for g in groups:
    g["amount_sum"] = half_up(g["amount_eur_sum"], 2)
    g["avg_amount"] = g["amount_eur_avg"]
    g["n_txn"] = g["count"]
    g["refund_count"] = g["is_refund_sum"]
    g["spend_running_max"] = g["amount_eur_running_max"]
allg = groups
rn = ntile(allg, key=lambda g: (g["txn_date_max"], g["customer_id"]))
fn_ = ntile(allg, key=lambda g: (g["n_txn"], g["customer_id"]))
mn = ntile(allg, key=lambda g: (g["amount_sum"], g["customer_id"]))
amounts_sorted = sorted(g["amount_sum"] for g in allg)
n_all = len(allg)
for g in allg:
    g["r_score"], g["f_score"], g["m_score"] = rn[id(g)], fn_[id(g)], mn[id(g)]
    below = sum(1 for a in amounts_sorted if a < g["amount_sum"])
    g["m_pct"] = 0.0 if n_all == 1 else (below) / (n_all - 1)           # rank = 1 + below -> (rank-1)/(n-1)
    distinct_above = len({a for a in amounts_sorted if a > g["amount_sum"]})
    g["value_dense_rank"] = distinct_above + 1
    g["rfm_code"] = f"{g['r_score']}{g['f_score']}{g['m_score']}"
COLS_RFM = ["customer_id", "country_iso", "txn_date_max", "n_txn", "amount_sum", "avg_amount", "spend_running_max",
            "store_id_distinct", "refund_count", "avg_gap_days", "r_score", "f_score", "m_score", "rfm_code",
            "m_pct", "value_dense_rank"]
allg.sort(key=lambda g: (g["customer_id"], g["country_iso"] or ""))
write("crm_rfm", COLS_RFM, allg)

# ============================================================ CAMPAIGN_ANALYTICS
cal = {r["campaign_id"]: (date.fromisoformat(r["campaign_start"]), date.fromisoformat(r["campaign_end"]))
       for r in rd("campaign_calendar.csv")}

# ---- conversions_clean (order_amount rounded half-up)
convs = []
for r in rd("conversions_raw.csv"):
    ts = datetime.strptime(r["order_ts"].strip(), "%Y-%m-%d %H:%M:%S")
    convs.append({"order_id": r["order_id"].strip(), "customer_id": norm_key(r["customer_id"]),
                  "order_ts": ts, "order_amount": half_up(float(r["order_amount"]), 2)})
rfm_by_c = {g["customer_id"]: g for g in allg}
conv_known = [dict(c, country_iso=rfm_by_c[c["customer_id"]]["country_iso"]) for c in convs
              if c["customer_id"] in rfm_by_c and rfm_by_c[c["customer_id"]]["country_iso"] is not None]
write("conversions_clean", ["order_id", "customer_id", "order_ts", "order_amount"],
      [dict(c, order_ts=c["order_ts"].isoformat(sep=" ")) for c in sorted(convs, key=lambda x: x["order_id"])])

# ---- contacts_clean + split FILTER rules (first match, exclusive)
contacts = []
for r in rd("campaign_contacts_raw.csv"):
    cid = norm_key(r["customer_id"])
    if cid == "":
        continue
    contacts.append({"contact_id": r["contact_id"].strip(), "campaign_id": norm_key(r["campaign_id"]),
                     "customer_id": cid,
                     "contact_ts": datetime.strptime(r["contact_ts"].strip(), "%Y-%m-%d %H:%M:%S"),
                     "channel": norm_key(r["channel"]), "treatment_flag": norm_key(r["treatment_flag"])})
treated = [c for c in contacts if c["treatment_flag"] == "T"]          # output 0
holdout = [c for c in contacts if c["treatment_flag"] == "H"]          # output 1 (not used downstream)
# campaign_treated = DISTINCT (campaign_id, customer_id) over treated contacts
ct = {}
for c in treated:
    ct[(c["campaign_id"], c["customer_id"])] = True
campaign_treated = [{"campaign_id": k[0], "customer_id": k[1]} for k in sorted(ct)]
write("campaign_treated", ["campaign_id", "customer_id"], campaign_treated)

# ---- campaign_control: CROSS JOIN calendar x CRM customers (country known) LEFT ANTI campaign_treated
control = []
for camp in sorted(cal):
    for g in allg:
        if g["country_iso"] is None:          # pre-filter on the right side of the join
            continue
        if (camp, g["customer_id"]) in ct:
            continue
        control.append({"campaign_id": camp, "customer_id": g["customer_id"], "country_iso": g["country_iso"],
                        "m_score": g["m_score"]})
write("campaign_control", ["campaign_id", "customer_id", "country_iso", "m_score"], control)

# ---- attribution per country instance (application instantiated with country = DE / AT)
def attribution(cc):
    conv_cc = [c for c in conv_known if c["country_iso"] == cc]
    touch_cc = [t for t in treated if rfm_by_c.get(t["customer_id"], {}).get("country_iso") == cc]
    by_cust_t = defaultdict(list)
    for t in touch_cc:
        by_cust_t[t["customer_id"]].append(t)
    pairs = []   # (conv, touch)  non-equi: contact_ts <= order_ts <= contact_ts + 14d
    for c in conv_cc:
        for t in by_cust_t.get(c["customer_id"], []):
            lag = c["order_ts"] - t["contact_ts"]
            if timedelta(0) <= lag <= timedelta(days=WIN_DAYS):
                pairs.append((c, t, lag))
    per_order = defaultdict(list)
    for p in pairs:
        per_order[p[0]["order_id"]].append(p)
    touch_rows, asof_rows = [], []
    for oid, ps in per_order.items():
        n = len(ps)
        # last touch = max contact_ts, tie -> max contact_id (ROW_NUMBER ... DESC, contact_id DESC)
        ps_sorted = sorted(ps, key=lambda p: (p[1]["contact_ts"], p[1]["contact_id"]), reverse=True)
        last_id = ps_sorted[0][1]["contact_id"]
        for c, t, lag in ps:
            touch_rows.append({
                "order_id": oid, "contact_id": t["contact_id"], "campaign_id": t["campaign_id"],
                "customer_id": c["customer_id"], "country_iso": cc, "n_touches": n,
                "last_touch_flag": 1 if t["contact_id"] == last_id else 0,
                "touch_lag_seconds": int(lag.total_seconds()),
                "linear_credit_eur": half_up(c["order_amount"] / n, 2),
            })
        last = ps_sorted[0]
        asof_rows.append({"order_id": oid, "customer_id": last[0]["customer_id"],
                          "contact_id": last[1]["contact_id"], "campaign_id": last[1]["campaign_id"]})
    return touch_rows, asof_rows


for cc in ("DE", "AT"):
    tr, ar = attribution(cc)
    tcols = ["order_id", "contact_id", "campaign_id", "customer_id", "country_iso", "n_touches", "last_touch_flag",
             "touch_lag_seconds", "linear_credit_eur"]
    write(f"attribution_touch_{cc.lower()}", tcols, sorted(tr, key=lambda r: (r["order_id"], r["contact_id"])))
    write(f"asof_last_touch_{cc.lower()}", ["order_id", "customer_id", "contact_id", "campaign_id"],
          sorted(ar, key=lambda r: r["order_id"]))

# ---- campaign_uplift (SQL script target). Observation window per campaign: [start, end + 14d] by order date.
conv_by_c = defaultdict(list)
for c in conv_known:
    conv_by_c[c["customer_id"]].append(c)


def converted_in_window(camp, cust):
    s, e = cal[camp]
    hi = e + timedelta(days=WIN_DAYS)
    hits = [c for c in conv_by_c.get(cust, []) if s <= c["order_ts"].date() <= hi]
    return len(hits) > 0, sum(c["order_amount"] for c in hits)


agg = defaultdict(lambda: {"tn": 0, "tc": 0, "trev_cents": 0, "cn": 0, "cc": 0})
for camp in cal:
    for cust in {ct_c for (cp, ct_c) in ct if cp == camp}:
        g = rfm_by_c.get(cust)
        if not g or g["country_iso"] is None:
            continue
        conv_flag, rev = converted_in_window(camp, cust)
        k = (camp, g["m_score"])
        agg[k]["tn"] += 1
        agg[k]["tc"] += 1 if conv_flag else 0
        agg[k]["trev_cents"] += int(round(rev * 100))
for row in control:
    conv_flag, _ = converted_in_window(row["campaign_id"], row["customer_id"])
    k = (row["campaign_id"], row["m_score"])
    agg[k]["cn"] += 1
    agg[k]["cc"] += 1 if conv_flag else 0

def round_away(fr, places=2):
    """SQL-recipe ROUND (Redshift/Spark): exact decimal, HALF AWAY FROM ZERO. Not the Prepare round()."""
    m = 10 ** places
    sign = -1 if fr < 0 else 1
    q = math.floor(abs(fr) * m + Fraction(1, 2))
    return float(sign * Fraction(q, m))


uplift = []
for camp in sorted(cal):
    segs = sorted({m for (cp, m) in agg if cp == camp})
    def emit(seg, a):
        tn, tc, cn, cc_ = a["tn"], a["tc"], a["cn"], a["cc"]
        tr = Fraction(100 * tc, tn)            # exact ratio of sums, no float
        cr = Fraction(100 * cc_, cn)
        cents = a["trev_cents"]
        uplift.append({"campaign_id": camp, "segment": seg, "treated_n": tn, "treated_conv": tc,
                       "treated_rate_pct": round_away(tr, 2), "control_n": cn, "control_conv": cc_,
                       "control_rate_pct": round_away(cr, 2), "uplift_pp": round_away(tr - cr, 2),
                       "treated_rev_per_cust": round_away(Fraction(cents, 100 * tn), 2)})
    for m in segs:
        emit(m, agg[(camp, m)])
    # ratio of sums over segments (pooled), NOT average of segment rates
    tot = {"tn": 0, "tc": 0, "cn": 0, "cc": 0, "trev_cents": 0}
    for m in segs:
        for f in tot:
            tot[f] += agg[(camp, m)][f]
    emit(0, tot)
write("campaign_uplift", ["campaign_id", "segment", "treated_n", "treated_conv", "treated_rate_pct", "control_n",
                          "control_conv", "control_rate_pct", "uplift_pp", "treated_rev_per_cust"], uplift)
