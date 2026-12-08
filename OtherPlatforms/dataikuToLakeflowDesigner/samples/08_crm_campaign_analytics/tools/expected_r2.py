#!/usr/bin/env python3
"""Round-2 reference (DSS semantics, plain Python). Reads raw CSVs in data/ and the round-1 reference
outputs in expected/ (crm_rfm, crm_customers_dedup, campaign_uplift, campaign_treated, attribution_touch_*).
Writes expected/r2_*.csv. Usage: expected_r2.py <data_dir> <expected_dir>

Semantics chosen here (documented, see round2/LEARNINGS section R2):
  * Stack (DSS vstack) unions BY NAME, keeps origin column.
  * Split FILTER rules are ordered and exclusive (first match wins), default dropped.
  * Top N with ties = keep every row whose RANK() (ordered by channel asc, per campaign) <= 1.
  * Sample first N = first N rows ordered by contact_id. Sample hash = crc32(contact_id) % 10 = 0.
  * Pivot with dynamic values = top-2 channels by frequency (ties by name); all other values summed into other_cnt.
  * Fold = unpivot the three rate columns of the pooled (segment 0) rows.
  * Group first/last/concat: order by (order_ts, order_id); concat with ',' in that order.
  * inc(d,30,'days'), trunc(d,'month') -> first day of month.
"""
import csv, math, os, sys, zlib
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

DATA, EXP = sys.argv[1], sys.argv[2]


def rd(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write(name, cols, rows):
    with open(os.path.join(EXP, name + ".csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in rows:
            vals = []
            for c in cols:
                v = r.get(c, r.get(c + "_s"))          # contact_ts is held as contact_ts_s (string) internally
                vals.append("" if v is None else v)
            w.writerow(vals)
    print(f"{name:32s} {len(rows):6d} rows")


def key(s):
    return (s or "").strip().upper()


# ---------------------------------------------------------------- clean contacts
contacts = []
for r in rd(os.path.join(DATA, "campaign_contacts_raw.csv")):
    cid = key(r["customer_id"])
    if not cid:
        continue
    contacts.append({
        "contact_id": r["contact_id"].strip(), "campaign_id": key(r["campaign_id"]), "customer_id": cid,
        "contact_ts": datetime.strptime(r["contact_ts"].strip(), "%Y-%m-%d %H:%M:%S"),
        "channel": key(r["channel"]), "treatment_flag": key(r["treatment_flag"]),
    })
TS = lambda d: d["contact_ts"].strftime("%Y-%m-%d %H:%M:%S")  # noqa: E731
for c in contacts:
    c["contact_ts_s"] = TS(c)

# ---------------------------------------------------------------- stacked (by name)
stacked = []
for c in contacts:
    if c["treatment_flag"] == "T":
        stacked.append(dict(c, origin_dataset="treated"))
for c in contacts:
    if c["treatment_flag"] == "H":
        stacked.append(dict(c, origin_dataset="holdout"))
write("r2_contacts_stacked", ["contact_id", "campaign_id", "customer_id", "contact_ts", "channel", "treatment_flag", "origin_dataset"],
      [dict(s, contact_ts_s=s["contact_ts_s"]) for s in stacked])

# ---------------------------------------------------------------- split FILTER (first match, exclusive)
r0 = [c for c in contacts if c["treatment_flag"] == "T" and c["channel"] == "SMS"]
r1 = [c for c in contacts if c["treatment_flag"] == "T" and c["channel"] != "SMS"]
r2 = [c for c in contacts if c["channel"] == "SMS" and c["treatment_flag"] != "T"]
COLS_SPLIT = ["contact_id", "campaign_id", "customer_id", "contact_ts", "channel", "treatment_flag"]
for name, rows in (("r2_split_r0", r0), ("r2_split_r1", r1), ("r2_split_r2", r2)):
    write(name, COLS_SPLIT, [dict(c) for c in rows])

# ---------------------------------------------------------------- Top N per campaign with ties (RANK <= 2)
by_camp = defaultdict(list)
for c in contacts:
    by_camp[c["campaign_id"]].append(c)
topn = []
for camp, rows in by_camp.items():
    # RANK() OVER (PARTITION BY campaign ORDER BY channel ASC), keep rank <= 1 -> every row tied on the lowest channel
    chs = sorted({r["channel"] for r in rows})
    rank_of = {ch: 1 + sum(1 for x in rows if x["channel"] < ch) for ch in chs}
    for r in rows:
        rk = rank_of[r["channel"]]
        if rk <= 1:
            topn.append({"contact_id": r["contact_id"], "campaign_id": camp, "channel": r["channel"], "rnk": rk})
write("r2_topn_ties", ["contact_id", "campaign_id", "channel", "rnk"], topn)

# ---------------------------------------------------------------- samples
first300 = sorted(contacts, key=lambda c: c["contact_id"])[:300]
write("r2_sample_first", ["contact_id", "campaign_id", "customer_id"], first300)
hashed = [c for c in contacts if zlib.crc32(c["contact_id"].encode("utf-8")) % 10 == 0]
write("r2_sample_hash", ["contact_id", "campaign_id", "customer_id"], hashed)

# ---------------------------------------------------------------- 5-way enrichment
dedup = {r["customer_id"]: r for r in rd(os.path.join(EXP, "crm_customers_dedup.csv"))}
rfm = {r["customer_id"]: r for r in rd(os.path.join(EXP, "crm_rfm.csv"))}
cal = {r["campaign_id"]: r for r in rd(os.path.join(DATA, "campaign_calendar.csv"))}
treated_set = {(c["campaign_id"], c["customer_id"]) for c in contacts if c["treatment_flag"] == "T"}
enrich = []
for c in contacts:
    cd = c["contact_ts"].date()
    dd = dedup.get(c["customer_id"])
    rf = rfm.get(c["customer_id"])
    cl = cal.get(c["campaign_id"])
    if cl is None:            # INNER join on calendar
        continue
    start = date.fromisoformat(cl["campaign_start"])
    sd = date.fromisoformat(dd["signup_date"]) if dd and dd["signup_date"] else None
    country = dd["country_iso"] if dd else None
    m = rf["m_score"] if rf else None
    r_ = rf["r_score"] if rf else None
    seg = "-".join(x for x in [f"M{m}" if m else None, f"R{r_}" if r_ else None] if x)   # concat_ws, nulls skipped
    enrich.append({
        "contact_id": c["contact_id"], "campaign_id": c["campaign_id"], "customer_id": c["customer_id"],
        "country_iso": country, "m_score": m, "days_since_start": (cd - start).days,
        "tenure_at_contact": (cd - sd).days if sd else None, "seg_label": seg,
        "in_treated": 1 if (c["campaign_id"], c["customer_id"]) in treated_set else 0,
    })
write("r2_contact_enriched", ["contact_id", "campaign_id", "customer_id", "country_iso", "m_score", "days_since_start",
                              "tenure_at_contact", "seg_label", "in_treated"], enrich)

# ---------------------------------------------------------------- dynamic pivot: top-2 channels + other
cnt = Counter(c["channel"] for c in contacts)
top2 = [ch for ch, _ in sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))[:2]]
per = defaultdict(Counter)
for c in contacts:
    per[c["campaign_id"]][c["channel"]] += 1
piv = []
for camp in sorted(per):
    row = {"campaign_id": camp}
    for ch in top2:
        row[f"{ch}_cnt"] = per[camp][ch]
    row["other_cnt"] = sum(v for k, v in per[camp].items() if k not in top2)
    piv.append(row)
write("r2_channel_pivot", ["campaign_id"] + [f"{c}_cnt" for c in top2] + ["other_cnt"], piv)
print("   top2 channels:", top2, "all counts:", dict(cnt))

# ---------------------------------------------------------------- fold (unpivot) of pooled uplift rows
fold = []
for r in rd(os.path.join(EXP, "campaign_uplift.csv")):
    if r["segment"] != "0":
        continue
    for metric in ("treated_rate_pct", "control_rate_pct", "uplift_pp"):
        fold.append({"campaign_id": r["campaign_id"], "metric_name": metric, "metric_value": r[metric]})
fold.sort(key=lambda x: (x["campaign_id"], x["metric_name"]))
write("r2_uplift_long", ["campaign_id", "metric_name", "metric_value"], fold)

# ---------------------------------------------------------------- group first / last / concat per customer
convs = []
for r in rd(os.path.join(DATA, "conversions_raw.csv")):
    convs.append({"order_id": r["order_id"].strip(), "customer_id": key(r["customer_id"]),
                  "order_ts": datetime.strptime(r["order_ts"].strip(), "%Y-%m-%d %H:%M:%S"),
                  "amt": math.floor(float(r["order_amount"]) * 100 + 0.5) / 100.0})
byc = defaultdict(list)
for o in convs:
    byc[o["customer_id"]].append(o)
cust = []
for cid, os_ in byc.items():
    os_s = sorted(os_, key=lambda o: (o["order_ts"], o["order_id"]))
    cust.append({"customer_id": cid, "n_orders": len(os_s), "first_amount": os_s[0]["amt"],
                 "last_order_id": os_s[-1]["order_id"], "order_ids": ",".join(o["order_id"] for o in os_s)})
cust.sort(key=lambda x: x["customer_id"])
write("r2_customer_orders", ["customer_id", "n_orders", "first_amount", "last_order_id", "order_ids"], cust)

# ---------------------------------------------------------------- date functions on dedup customers
dates = []
for cid in sorted(dedup):
    r = dedup[cid]
    sd = date.fromisoformat(r["signup_date"]) if r["signup_date"] else None
    dates.append({"customer_id": cid, "signup_date": sd.isoformat() if sd else None,
                  "trial_end": (sd + timedelta(days=30)).isoformat() if sd else None,
                  "signup_month": sd.replace(day=1).isoformat() if sd else None})
write("r2_date_funcs", ["customer_id", "signup_date", "trial_end", "signup_month"], dates)

# ---------------------------------------------------------------- application instances: same reference as round 1
for cc in ("de", "at"):
    src = rd(os.path.join(EXP, f"attribution_touch_{cc}.csv"))
    write(f"r2_attribution_touch_{cc}", list(src[0].keys()), src)
