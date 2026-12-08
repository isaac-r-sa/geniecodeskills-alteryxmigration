#!/usr/bin/env python3
"""Independent reference for RETURNS_FRAUD with DSS semantics (plain Python, stdlib only).
Reads ../data/*.csv, writes ../expected/<target>.csv. Never reads Designer or Spark output.

DSS semantics assumed here (these are the contract the Designer conversion must reproduce):
- Prepare TRIM strips whitespace; FillEmpty / RemoveRowsOnEmpty treat NULL and '' as empty.
- JSONFlattener + ArrayFolder: one row per array element, reason_code = element, reason_item = 1-based index.
- Fuzzy join: normalised name + address (lower, accent fold, strip punctuation, collapse spaces);
  normalised Levenshtein distance = lev / max(len); candidate if name<=0.15 and addr<=0.25;
  best = min(name+addr), tie -> watch_id ascending; LEFT (unmatched rows kept, fuzzy_hit='N').
- Geo join: LEFT on purchase_id; haversine R=6371.0088 km; within_5km = 'Y' if dist<=5.0 else 'N' (NULL geo -> 'N').
- Join chain: INNER(reason) -> LEFT(customer, CONTAINS = case-insensitive substring of last name)
  -> RIGHT(store_regions on purchase store) -> postFilter return_id not null.
  FULL(channel_policy on return_source) -> postFilter return_id not null.
- Window W1: partition customer, order return_day, frame = VALUE RANGE 30 PRECEDING..CURRENT ROW
  (peers included). count(*) and sum(refund) ignore NULL; rank = 1 + count(day < d) (ties share rank).
- Window W2: partition customer, order (return_ts, return_id, reason_item NULL first); lag/lead of return_day.
- Split VALUES: online,marketplace -> 0 ; instore -> 1 ; everything else (incl. NULL/default) -> 2.
- Group: pre-filter refund_amount > 0. concat distinct = sorted distinct joined by '|'.
  first/last ordered by return_ts asc.
- Plugin fraud-score: see score(); bands HIGH>=0.8, MEDIUM>=0.4, else LOW.
- Split CENTILE 90 (nearest rank): threshold = sorted_asc[ceil(0.9*n)-1]; out0 = score >= threshold.
- Top N firstRows 40 by fraud_score desc, customer_id asc; lastRows 20 of the same ordering = out1 sample.
"""
import csv, json, math, os, re, datetime as dt
from decimal import Decimal, ROUND_HALF_UP
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")
EXP = os.path.join(HERE, "..", "expected")
VARS = {"analysis_start": "2025-05-01", "analysis_end": "2025-12-31", "fuzzy_name_threshold": 0.15,
        "fuzzy_addr_threshold": 0.25, "geo_radius_km": 5.0, "hi_value": 300, "fraud_top_n": 40}
HUB = (50.1109, 8.6821)
R_EARTH = 6371.0088
ACC = {"ö": "o", "ä": "a", "ü": "u", "ß": "s", "é": "e", "è": "e", "ê": "e", "ë": "e", "á": "a", "à": "a", "â": "a",
       "í": "i", "ì": "i", "î": "i", "ó": "o", "ò": "o", "ô": "o", "ú": "u", "ù": "u", "û": "u", "ç": "c", "ñ": "n",
       "ø": "o", "æ": "a"}


def read(name):
    with open(os.path.join(DATA, name), newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def s(v):
    """DSS TRIM + empty->NULL."""
    if v is None:
        return None
    v = v.strip()
    return v if v != "" else None


def num(v):
    v = s(v)
    return None if v is None else float(v)


def dec2(v):
    return None if v is None else float(Decimal(str(v)).quantize(Decimal("0.01"), ROUND_HALF_UP))


def parse_date_dmy(v):
    try:
        return dt.datetime.strptime(v, "%d.%m.%Y").date()
    except (ValueError, TypeError):
        return None


def parse_ts(v):
    return dt.datetime.strptime(v, "%Y-%m-%d %H:%M:%S")


def haversine(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * R_EARTH * math.asin(math.sqrt(h))


def norm(txt):
    t = (txt or "").lower()
    t = "".join(ACC.get(ch, ch) for ch in t)
    t = re.sub(r"[^a-z0-9 ]", "", t)
    return re.sub(r" +", " ", t).strip()


def lev(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def ndist(a, b):
    m = max(len(a), len(b))
    return lev(a, b) / m if m else 0.0


# ------------------------------------------------------------------ prep
def prep_stores():
    out = {}
    for r in read("stores.csv"):
        out[r["store_id"]] = {"store_id": r["store_id"], "store_name": r["store_name"].strip(),
                              "lat": num(r["lat"]), "lon": num(r["lon"])}
    return out


def prep_customers():
    seen, out = {}, {}
    for r in read("customers_raw.csv"):
        fn = r["full_name"].strip()
        seg = s(r["segment"])
        row = {"customer_id": r["customer_id"], "full_name": fn, "segment": (seg or "UNKNOWN").upper(),
               "last_name": fn.split(" ")[-1], "country": r["country"].strip().upper()}
        if row["customer_id"] in seen:
            assert seen[row["customer_id"]] == row, f"dirty dups must be identical after prep: {row}"
            continue
        seen[row["customer_id"]] = row
        out[row["customer_id"]] = row
    return out


def join_purchase_store(stores):
    out = {}
    for r in read("purchases.csv"):
        if r["currency"].strip() != "EUR":
            continue                                   # pre-filter
        st = stores.get(r["store_id"].strip())
        if st is None:
            continue                                   # INNER: orphan store S999 dropped
        out[r["purchase_id"]] = {"purchase_id": r["purchase_id"], "customer_id": r["customer_id"].strip(),
                                 "purchase_store_id": st["store_id"], "store_lat": st["lat"], "store_lon": st["lon"]}
    return out


def online_rows():
    rows = []
    for r in read("returns_online_raw.csv"):
        p = json.loads(r["return_payload"])
        amt = float(p["refund"]["amount"]) - float(p["refund"]["restock_fee"])
        lat, lon = num(r["return_lat"]), num(r["return_lon"])
        ip = r["client_ip"]
        country = {"85": "DE", "91": "HU", "176": "AT", "2": "GB", "46": "SE"}.get(ip.split(".")[0])
        ua = r["user_agent"]
        fam = ("Edge" if "Edg/" in ua else "Mobile Safari" if "iPhone" in ua else "Chrome Mobile" if "Android" in ua
               else "Chrome" if "Chrome" in ua else "Firefox" if "Firefox" in ua else "Safari")
        base = {"return_id": r["return_id"], "return_source": "online", "purchase_id": r["purchase_id"].strip(),
                "customer_name": r["customer_name"], "customer_address": r["ship_address"],
                "return_ts": dt.datetime.strptime(r["return_ts"], "%Y-%m-%dT%H:%M:%SZ"),
                "refund_amount": dec2(amt), "store_id": None, "return_lat": lat, "return_lon": lon,
                "device_family": fam, "ip_country": country,
                "pl_reason_code_R03": 1 if p["reason"]["code"] == "R03" else 0,
                "hub_distance_km": None if lat is None or lon is None else round(haversine((lat, lon), HUB), 3),
                "geo_class": "GEO" if lat is not None else "NO_GEO"}
        for i, code in enumerate(p["reasons"], 1):      # ArrayFolder: one row per element
            rows.append(dict(base, reason_code=code, reason_item=i))
    return rows


def instore_rows():
    rows = []
    for r in read("returns_instore.csv"):
        rows.append({"return_id": r["return_id"], "return_source": "instore", "purchase_id": r["purchase_id"].strip(),
                     "customer_name": r["customer_name"], "customer_address": r["customer_address"],
                     "return_ts": parse_ts(r["return_ts"]), "refund_amount": dec2(num(r["refund_amount"])),
                     "reason_code": s(r["reason_code"]), "reason_item": None, "store_id": r["store_id"].strip(),
                     "return_lat": num(r["return_lat"]), "return_lon": num(r["return_lon"]),
                     "device_family": None, "ip_country": None, "pl_reason_code_R03": None, "hub_distance_km": None,
                     "geo_class": None})
    return rows


def marketplace_rows():
    rows = []
    for r in read("returns_marketplace_raw.csv"):
        d = dt.datetime.strptime(r["return_date"], "%Y-%m-%d")
        rows.append({"return_id": r["return_id"], "return_source": "marketplace", "purchase_id": r["purchase_id"].strip(),
                     "customer_name": r["buyer_name"], "customer_address": r["buyer_address"], "return_ts": d,
                     "refund_amount": dec2(num(r["refund_amount"])), "reason_code": s(r["reason_code"]) or "R99",
                     "reason_item": None, "store_id": None, "return_lat": None, "return_lon": None,
                     "device_family": None, "ip_country": None, "pl_reason_code_R03": None, "hub_distance_km": None,
                     "geo_class": None})
    return rows


def legacy_rows():
    rows = []
    for r in read("returns_legacy_raw.csv"):
        d = parse_date_dmy(r["ret_dt"])
        if d is None:
            continue                                   # bad date: RemoveRowsOnEmpty on parsed date
        rows.append({"return_id": r["ret_no"], "return_source": "legacy", "purchase_id": r["purchase_id"].strip(),
                     "customer_name": r["cust_nm"], "customer_address": r["cust_addr"],
                     "return_ts": dt.datetime.combine(d, dt.time()), "refund_amount": dec2(num(r["amt"])),
                     "reason_code": s(r["rsn"]), "reason_item": None, "store_id": r["store_id"].strip(),
                     "return_lat": None, "return_lon": None, "device_family": None, "ip_country": None,
                     "pl_reason_code_R03": None, "hub_distance_km": None, "geo_class": None})
    return rows


def fuzzy(rows, watch):
    out = []
    wl = [(w["watch_id"], w["risk_flag"], norm(w["name"]), norm(w["address"])) for w in watch]
    for r in rows:
        rn, ra = norm(r["customer_name"]), norm(r["customer_address"])
        best = None
        for wid, risk, wn, wa in wl:
            nd = ndist(rn, wn)
            if nd > VARS["fuzzy_name_threshold"]:
                continue
            ad = ndist(ra, wa)
            if ad > VARS["fuzzy_addr_threshold"]:
                continue
            key = (nd + ad, wid)
            if best is None or key < best[0]:
                best = (key, wid, risk)
        o = dict(r)
        o.update({"watch_id": best[1] if best else None, "watch_risk": best[2] if best else None,
                  "fuzzy_hit": "Y" if best else "N"})
        out.append(o)
    return out


def geo(rows, purch):
    out = []
    for r in rows:
        p = purch.get(r["purchase_id"])
        o = dict(r)
        o["purchase_store_id"] = p["purchase_store_id"] if p else None
        o["customer_id"] = p["customer_id"] if p else None
        d = None
        if p and r["return_lat"] is not None and p["store_lat"] is not None:
            d = haversine((r["return_lat"], r["return_lon"]), (p["store_lat"], p["store_lon"]))
        o["store_distance_km"] = None if d is None else round(d, 3)
        o["within_5km"] = "Y" if d is not None and d <= VARS["geo_radius_km"] else "N"
        out.append(o)
    return out


def reason_dedup():
    grp = defaultdict(list)
    for r in read("reason_codes.csv"):
        grp[r["code"]].append(r)
    out = {}
    for code, lst in grp.items():
        lst.sort(key=lambda x: x["effective_from"])
        out[code] = {"reason_code": code, "reason_text": lst[-1]["description"], "reason_category": lst[0]["category"],
                     "n_versions": len(lst)}
    return out


def join_chain(rows, reasons, custs, regions, policy):
    # 1) INNER reason
    a1 = []
    for r in rows:
        rr = reasons.get(r["reason_code"])
        if rr is None:
            continue
        o = dict(r)
        o["reason_text"] = rr["reason_text"]
        a1.append(o)
    # 2) LEFT customers on id AND CONTAINS(name, last name)
    a2 = []
    for r in a1:
        c = custs.get(r["customer_id"]) if r["customer_id"] else None
        if c and r["customer_name"] and c["last_name"].lower() in r["customer_name"].lower():
            o = dict(r); o["cust_segment"] = c["segment"]
        else:
            o = dict(r); o["cust_segment"] = None
        a2.append(o)
    # 3) RIGHT store_regions on purchase_store_id (drops left rows without region; keeps region rows w/o returns)
    a3 = []
    by_store = defaultdict(list)
    for r in a2:
        by_store[r["purchase_store_id"]].append(r)
    for sid, reg in regions.items():
        if sid in by_store:
            for r in by_store[sid]:
                o = dict(r); o["store_region"] = reg
                a3.append(o)
        else:
            a3.append({"return_id": None, "store_region": reg})
    a3 = [r for r in a3 if r["return_id"] is not None]           # postFilter
    # 4) FULL channel_policy on return_source
    a4 = []
    for r in a3:                                                 # FULL join, condition: channel = source AND day WITHIN_RANGE valid_from..valid_to
        rd = r["return_ts"].date()
        hit = [p for c, p in policy.items() if c == r["return_source"] and p["vf"] <= rd <= p["vt"]]
        o = dict(r); o["policy_max_days"] = hit[0]["max"] if hit else None
        a4.append(o)
    return a4                                                    # right-only policy rows -> return_id NULL -> dropped


def scored_window(rows):
    # prep_scored: refund_band (Binner) and return_day
    for r in rows:
        r["event_seq"] = int((r["return_ts"] - dt.datetime(1970, 1, 1)).total_seconds()) * 100 + (r["reason_item"] or 0)
        rf = r["refund_amount"]
        r["refund_band"] = None if rf is None else ("LOW" if rf < 50 else "MID" if rf < 200 else "HIGH")
        r["return_day"] = r["return_ts"].date()
    # W1: value-range frame 30 preceding, rank by day
    bycust = defaultdict(list)
    for r in rows:
        bycust[r["customer_id"]].append(r)
    for cid, lst in bycust.items():
        for r in lst:
            d = r["return_day"]
            win = [x for x in lst if d - dt.timedelta(days=30) <= x["return_day"] <= d]
            vals = [x["refund_amount"] for x in win if x["refund_amount"] is not None]
            r["returns_30d"] = len(win)
            r["refund_30d"] = dec2(sum(vals)) if vals else None
            r["rank_day"] = 1 + sum(1 for x in lst if x["return_day"] < d)
        # W2: lag / lead over event_seq (unique per customer, asserted)
        # exact late-arriving duplicates share event_seq (identical rows -> deterministic multiset); distinct events must not
        assert len({(x["event_seq"], x["return_id"]) for x in lst}) == len({x["event_seq"] for x in lst}), "event_seq collision"
        ordered = sorted(lst, key=lambda x: x["event_seq"])
        for i, r in enumerate(ordered):
            r["prev_return_day"] = ordered[i - 1]["return_day"] if i > 0 else None
            r["next_return_day"] = ordered[i + 1]["return_day"] if i + 1 < len(ordered) else None
    return rows


def split_branch(r):
    src = r["return_source"]
    if src in ("online", "marketplace"):
        return 0
    if src == "instore":
        return 1
    return 2


def score(p):
    s_ = (min(p["count"], 10) * 0.1 + p["high_value_returns"] * 0.15
          + (0.2 if p["purchase_store_id_distinct"] >= 3 else 0)
          + (0.25 if (p["store_distance_km_avg"] is not None and p["store_distance_km_avg"] > 5) else 0))
    return float(Decimal(str(round(s_, 6))).quantize(Decimal("0.01"), ROUND_HALF_UP))


def write(name, cols, rows):
    with open(os.path.join(EXP, name + ".csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in rows:
            w.writerow(["" if r.get(c) is None else (r[c] if isinstance(r[c], str) else
                                                    (r[c].isoformat() if isinstance(r[c], dt.date) and not isinstance(r[c], dt.datetime)
                                                     else (f"{r[c]:.2f}" if isinstance(r[c], float) and c not in ("store_distance_km", "hub_distance_km", "store_distance_km_avg") else str(r[c]))))
                        for c in cols])
    print(f"{name:26s} {len(rows)} rows")


def main():
    os.makedirs(EXP, exist_ok=True)
    stores = prep_stores()
    custs = prep_customers()
    purch = join_purchase_store(stores)
    regions = {r["store_id"]: r["region"] for r in read("store_regions.csv")}
    policy = {r["channel"]: {"max": int(r["max_days_to_return"]), "vf": dt.date.fromisoformat(r["valid_from"]),
                             "vt": dt.date.fromisoformat(r["valid_to"])} for r in read("channel_policy.csv")}
    reasons = reason_dedup()
    watch = read("watchlist_raw.csv")

    stacked = online_rows() + instore_rows() + marketplace_rows() + legacy_rows()     # UNION of schemas
    fz = fuzzy(stacked, watch)
    geo_out = geo(fz, purch)
    joined = join_chain(geo_out, reasons, custs, regions, policy)
    scored = scored_window(joined)

    # --- T1/T2: split VALUES, stack branches 0 and 1
    b = defaultdict(list)
    for r in scored:
        b[split_branch(r)].append(r)
    cols1 = ["return_id", "reason_item", "return_source", "purchase_id", "customer_id", "purchase_store_id", "store_id",
             "return_ts", "return_day", "refund_amount", "refund_band", "reason_code", "reason_text", "cust_segment",
             "store_region", "policy_max_days", "store_distance_km", "within_5km", "watch_id", "fuzzy_hit",
             "device_family", "ip_country", "pl_reason_code_R03", "hub_distance_km", "geo_class", "returns_30d", "refund_30d",
             "rank_day", "prev_return_day", "next_return_day"]
    for r in b[0]:
        r["split_branch"] = "remote"
    for r in b[1]:
        r["split_branch"] = "store"
    returns_scored = b[0] + b[1]
    def fmt_ts(rows):
        return [dict(r, return_ts=r["return_ts"].strftime("%Y-%m-%d %H:%M:%S")) for r in rows]
    write("returns_scored", cols1 + ["split_branch"], fmt_ts(returns_scored))
    write("returns_quarantine", cols1, fmt_ts(b[2]))

    # --- T3: Group customer_id (pre-filter refund_amount > 0)
    g = defaultdict(list)
    for r in returns_scored:                                   # DSS: customer_profile reads returns_scored (not quarantine)
        if r["refund_amount"] is not None and r["refund_amount"] > 0:
            g[r["customer_id"]].append(r)
    prof = []
    for cid, lst in g.items():
        rf = [x["refund_amount"] for x in lst]
        ordered = sorted(lst, key=lambda x: x["event_seq"])
        dist = [x["store_distance_km"] for x in lst if x["store_distance_km"] is not None]
        rd = [Decimal(str(x)) for x in rf]                    # exact decimal sum/avg (Spark DECIMAL semantics)
        prof.append({"customer_id": cid, "count": len(lst), "refund_amount_sum": sum(rd).quantize(Decimal("0.01")),
                     "refund_amount_avg": (sum(rd) / len(rd)).quantize(Decimal("0.000001")), "refund_amount_max": max(rd),
                     "purchase_store_id_distinct": len({x["purchase_store_id"] for x in lst}),
                     "reason_code_concat": "|".join(sorted({x["reason_code"] for x in lst})),
                     "purchase_store_id_first": ordered[0]["purchase_store_id"],
                     "reason_code_last": ordered[-1]["reason_code"],
                     "high_value_returns": sum(1 for x in rf if x >= VARS["hi_value"]),
                     "store_distance_km_avg": (sum(Decimal(str(d)) for d in dist) / len(dist)).quantize(Decimal("0.000001")) if dist else None})
    prof.sort(key=lambda x: x["customer_id"])
    cols3 = ["customer_id", "count", "refund_amount_sum", "refund_amount_avg", "refund_amount_max",
             "purchase_store_id_distinct", "reason_code_concat", "purchase_store_id_first", "reason_code_last",
             "high_value_returns", "store_distance_km_avg"]
    write("customer_return_profile", cols3, prof)

    # --- T4: plugin fraud-score
    for p in prof:
        p["fraud_score"] = score(p)
        p["risk_band"] = "HIGH" if p["fraud_score"] >= 0.8 else "MEDIUM" if p["fraud_score"] >= 0.4 else "LOW"
    cols4 = cols3 + ["fraud_score", "risk_band"]
    write("customer_scored", cols4, prof)

    # --- split CENTILE 90 (nearest rank) ; top 40 / last 20 by fraud_score desc, customer_id asc
    scores = sorted(p["fraud_score"] for p in prof)
    thr = scores[math.ceil(0.9 * len(scores)) - 1]
    out0 = [p for p in prof if p["fraud_score"] >= thr]
    out1 = [p for p in prof if p["fraud_score"] < thr]
    order = sorted(out0, key=lambda x: (-x["fraud_score"], x["customer_id"]))
    top = order[: VARS["fraud_top_n"]]
    for i, p in enumerate(top, 1):
        p["top_rank"] = i
    cases = sorted({p["customer_id"]: p for p in top}.values(), key=lambda x: x["customer_id"])
    write("fraud_cases", cols4 + ["top_rank"], cases)

    order1 = sorted(out1, key=lambda x: (-x["fraud_score"], x["customer_id"]))
    last = order1[-20:]
    for i, p in enumerate(last):
        p["top_rank"] = i + 1                       # DSS lastRows: row number relative to the returned rows
    write("fraud_low_risk_sample", cols4 + ["top_rank"], sorted(last, key=lambda x: x["customer_id"]))

    # --- python 2 outputs from returns_scored
    alerts = [r for r in returns_scored if r["refund_amount"] is not None and r["refund_amount"] >= VARS["hi_value"]
              and (r["fuzzy_hit"] == "Y" or r["within_5km"] == "N")]
    write("fraud_alerts", ["return_id", "reason_item", "purchase_id", "customer_id", "refund_amount", "watch_id",
                           "store_distance_km", "within_5km", "fuzzy_hit"], alerts)
    byst = defaultdict(lambda: {"ret": set(), "alert": set()})
    for r in returns_scored:
        byst[r["purchase_store_id"]]["ret"].add(r["return_id"])
    for r in returns_scored:
        if r["refund_amount"] is not None and r["refund_amount"] >= VARS["hi_value"] and (r["fuzzy_hit"] == "Y" or r["within_5km"] == "N"):
            byst[r["purchase_store_id"]]["alert"].add(r["return_id"])
    summ = [{"store_id": k, "returns_n": len(v["ret"]), "alerts_n": len(v["alert"])} for k, v in sorted(byst.items())]
    write("store_risk_summary", ["store_id", "returns_n", "alerts_n"], summ)

    # --- pyspark store_return_kpis
    kp = defaultdict(lambda: {"ret": set(), "w5": set(), "amt": Decimal("0")})
    for r in returns_scored:
        k = kp[r["purchase_store_id"]]
        k["ret"].add(r["return_id"])
        if r["within_5km"] == "Y":
            k["w5"].add(r["return_id"])
        if r["refund_amount"] is not None:
            k["amt"] += Decimal(str(r["refund_amount"]))
    kpis = [{"store_id": k, "returns_n": len(v["ret"]), "refund_total": f"{v['amt']:.2f}", "within_5km_n": len(v["w5"])}
            for k, v in sorted(kp.items())]
    write("store_return_kpis", ["store_id", "returns_n", "refund_total", "within_5km_n"], kpis)

    # --- R recipe weekly_return_rate (Monday week start)
    wk = defaultdict(set)
    for r in returns_scored:
        d = r["return_day"]
        mon = d - dt.timedelta(days=d.weekday())
        wk[mon].add(r["return_id"])
    weekly = [{"week_start": k.isoformat(), "returns_n": len(v)} for k, v in sorted(wk.items())]
    write("weekly_return_rate", ["week_start", "returns_n"], weekly)

    # --- SQL script fraud_daily_panel: stores x days, distinct returns (DISTINCT ON return_id, min reason_item)
    pick = {}
    for r in sorted(returns_scored, key=lambda x: (x["return_id"], x["reason_item"] is None, x["reason_item"] or 0)):
        pick.setdefault(r["return_id"], r)
    cnt = defaultdict(set)
    dam = defaultdict(set)
    for rid, r in pick.items():
        rd = r["return_day"].isoformat()
        if rd < VARS["analysis_start"] or rd > VARS["analysis_end"]:
            continue
        k = (r["purchase_store_id"], rd)
        cnt[k].add(rid)
        if r["reason_text"] and "damag" in r["reason_text"].lower():
            dam[k].add(rid)
    panel = []
    d0 = dt.date.fromisoformat(VARS["analysis_start"])
    d1 = dt.date.fromisoformat(VARS["analysis_end"])
    days = [(d0 + dt.timedelta(days=i)).isoformat() for i in range((d1 - d0).days + 1)]
    for st in sorted(stores):
        for day in days:
            k = (st, day)
            panel.append({"store_id": st, "panel_date": day, "returns_n": len(cnt[k]), "damaged_n": len(dam[k])})
    write("fraud_daily_panel", ["store_id", "panel_date", "returns_n", "damaged_n"], panel)


if __name__ == "__main__":
    main()
