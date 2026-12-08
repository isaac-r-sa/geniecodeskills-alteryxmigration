#!/usr/bin/env python3
"""Independent reference for the IDMC loyalty test (infa_03), written from the SOURCE tool's semantics
(IDMC CDI mapping + mapping task + taskflow definitions in ../source), NOT from the Designer output.

Reads only ../data (the landed inputs + the pre-run staging history). Writes ../expected/<target>.csv.
Rules (see LEARNINGS.md for the per-rule reasoning):
  M1 m_LO_EVENTS_FLATTEN  incremental extract: txn_ts > $$LastRunTime (=lo_watermark) appended to the staging history.
                          Late arrivals (ts <= watermark, never loaded) are NOT picked up: lost, by design of the watermark.
  M2 m_LO_MEMBER_MASKED   mplt_STD_MEMBER + dedupe (latest updated_at) + Data Masking + dynamic rule (strings -> mem_*).
  M3 m_LO_POINTS_EARN     earn = ROUND_HALF_UP(net * tier_mult * campaign_mult, 0); GIFTCARD earns 0; REVERSAL = -earn;
                          REDEEM = -points_used; inner join to known members; ledger_id = sequence in (ts, txn, line, type).
  M4 m_LO_TIER_REQUAL     spend_12m = signed net in (AS_OF-12m, AS_OF]; tier from range; RANK() by tier; top 2 incl. ties.
  M5 m_LO_POINTS_EXPIRY   FIFO closed form over lots ordered (earn_date, ledger_id); expires_on = earn + 12 months;
                          expired if expires_on <= AS_OF. Fraud: redemptions in [t-24h, t] per member, > 3 = 'Y'.
  M6 m_LO_MEMBER_SCD2     tracked attrs hash; NEW/CHANGED get new version keys from max(key) + row_number(member_id).
  M7 m_LO_MEMBER_SUMMARY  per member JSON (offers from partner lookup, Return all, sorted; api tier mock).
Usage: python3 expected.py
"""
import csv, datetime as dt, hashlib, json, os, re
from decimal import Decimal, ROUND_HALF_UP

HERE = os.path.dirname(os.path.abspath(__file__))
D = os.path.join(HERE, "..", "data")
X = os.path.join(HERE, "..", "expected")
os.makedirs(X, exist_ok=True)

AS_OF = dt.date(2026, 12, 7)
WM = dt.datetime(2026, 10, 31, 0, 0, 0)     # lo_watermark.last_run_ts
D2 = Decimal("0.01")


def rows(name):
    with open(os.path.join(D, name), newline="") as f:
        return list(csv.DictReader(f))


def out(name, cols, data):
    # Spark's default CSV escape is a backslash: write \" inside quoted fields (JSON in summary_json), not "" doubling
    with open(os.path.join(X, name + ".csv"), "w", newline="") as f:
        w = csv.writer(f, doublequote=False, escapechar="\\")
        w.writerow(cols)
        for r in data:
            w.writerow(["" if v is None else v for v in r])
    print(f"{name:24s} {len(data):6d} rows")


def rhu(x, nd=0):
    return x.quantize(Decimal(1).scaleb(-nd), rounding=ROUND_HALF_UP)


def ts_or_none(s):
    try:
        return dt.datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError):
        return None


def trim_upper(s):
    return s.strip().upper() if s is not None else None


def nullif_blank(s):
    return None if s is None or s.strip() == "" else s


def add_months(d, n):
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    import calendar
    return dt.date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def initcap(s):
    """Informatica INITCAP: a new word starts after any non-alphanumeric character."""
    if s is None:
        return None
    out_, prev_alnum = [], False
    for ch in s:
        out_.append(ch.upper() if not prev_alnum else ch.lower())
        prev_alnum = ch.isalnum()
    return "".join(out_)


# ------------------------------------------------------------------ M1: staging (history + incremental extract)
ev = json.load(open(os.path.join(D, "loyalty_events.json")))
hist_lines = rows("hist/stg_txn_line_hist.csv")
hist_rd = rows("hist/stg_redemption_hist.csv")
hist_cp = rows("hist/stg_coupon_hist.csv")

inc_lines, inc_rd, inc_cp = [], [], []
for em in ev:
    mid = trim_upper(em["member_id"])
    for t in em["transactions"]:
        ts = ts_or_none(t["txn_ts"])
        if ts is None or not ts > WM:            # incremental: only rows after $$LastRunTime
            continue
        st = trim_upper(t["status"])
        if st not in ("POSTED", "REVERSED"):
            continue
        dev = None
        if t.get("device"):
            try:
                dev = json.loads(t["device"])
            except ValueError:
                dev = None
        for ln in t["line_items"]:
            if ln["qty"] is None or ln["qty"] <= 0 or ln["unit_price"] is None:
                continue
            net = rhu(Decimal(ln["qty"]) * Decimal(str(ln["unit_price"])) - Decimal(str(ln["discount_amt"] or 0)), 2)
            cat = trim_upper(ln["category"]) or "UNKNOWN"
            inc_lines.append({"txn_id": t["txn_id"], "line_no": ln["line_no"], "member_id": mid, "txn_ts": t["txn_ts"],
                              "store_id": trim_upper(t["store_id"]), "txn_status": st, "sku": ln["sku"], "category": cat,
                              "qty": ln["qty"], "unit_price": f"{Decimal(str(ln['unit_price'])):.2f}",
                              "discount_amt": None if ln["discount_amt"] is None else f"{Decimal(str(ln['discount_amt'])):.2f}", "net_amount": f"{net:.2f}",
                              "is_refund": "Y" if (ln["is_refund"] or "N").strip().upper() == "Y" else "N",
                              "device_os": (dev or {}).get("os") if dev else None,
                              "device_app_ver": (dev or {}).get("app_ver") if dev else None})
        for rd in t.get("redemptions", []):
            if rd["points_used"] and rd["points_used"] > 0:
                inc_rd.append({"redeem_id": rd["redeem_id"], "txn_id": t["txn_id"], "member_id": mid, "redeem_ts": rd["redeem_ts"],
                               "reward_code": trim_upper(rd["reward_code"]), "points_used": str(rd["points_used"])})
        for k in (1, 2, 3):
            c = t.get(f"coupon_{k}")
            if nullif_blank(c):
                inc_cp.append({"txn_id": t["txn_id"], "member_id": mid, "occurrence_no": str(k), "coupon_code": trim_upper(c)})

stg_line = hist_lines + inc_lines                     # lo_stg_txn_line: appended
stg_rd = hist_rd + inc_rd                             # lo_stg_redemption: appended
stg_cp = hist_cp + inc_cp                             # lo_stg_coupon: appended
# incremental SetMaxVariable: watermark = greatest(current, max txn_ts of the rows written)
new_wm = max([WM] + [ts_or_none(r["txn_ts"]) for r in inc_lines if ts_or_none(r["txn_ts"])])
print("watermark after run:", new_wm)

out("lo_stg_txn_line", ["txn_id", "line_no", "member_id", "txn_ts", "store_id", "txn_status", "sku", "category", "qty", "unit_price", "discount_amt", "net_amount", "is_refund", "device_os", "device_app_ver"],
    [[r[c] for c in ["txn_id", "line_no", "member_id", "txn_ts", "store_id", "txn_status", "sku", "category", "qty", "unit_price", "discount_amt", "net_amount", "is_refund", "device_os", "device_app_ver"]] for r in stg_line])
out("lo_stg_redemption", ["redeem_id", "txn_id", "member_id", "redeem_ts", "reward_code", "points_used"],
    [[r[c] for c in ["redeem_id", "txn_id", "member_id", "redeem_ts", "reward_code", "points_used"]] for r in stg_rd])
out("lo_stg_coupon", ["txn_id", "member_id", "occurrence_no", "coupon_code"],
    [[r[c] for c in ["txn_id", "member_id", "occurrence_no", "coupon_code"]] for r in stg_cp])

# ------------------------------------------------------------------ M2: masked members (dedupe latest, mask, mem_ prefix)
def mask_email(e):
    if e is None:
        return None
    local, _, dom = e.partition("@")
    return f"{local[:1]}***@{dom}"

def mask_phone(p):
    digits = re.sub(r"[^0-9]", "", p or "")
    return f"***-***-{digits[-4:]}" if len(digits) >= 4 else None

def mask_card(c):
    digits = re.sub(r"\s", "", c or "")
    return f"**** **** **** {digits[-4:]}" if digits else None

def years_between_floor(d1, d2):
    """FLOOR(MONTHS_BETWEEN(d1, d2) / 12) with Spark's day-of-month fraction."""
    months = (d1.year - d2.year) * 12 + (d1.month - d2.month)
    if d1.day < d2.day:
        months -= 1
    return months // 12

mem_all = rows("members.csv")
std = []
for m in mem_all:
    mid = trim_upper(m["member_id"])
    email = nullif_blank(m["email"])
    email = email.strip().lower() if email else None
    phone = nullif_blank(m["phone"])
    std.append({"mid": mid, "first": initcap((m["first_name"] or "").strip()), "last": initcap((m["last_name"] or "").strip()),
                "email": email, "phone": phone, "card": nullif_blank(m["card_pan"]),
                "postal": (m["postal_code"] or "").strip() or None,
                "country": trim_upper(m["country_code"]) or "DE",
                "tier_src": trim_upper(m["tier_code"]) if nullif_blank(m["tier_code"]) else None,
                "status": trim_upper(m["status"]), "enrolled": dt.date.fromisoformat(m["enrolled_date"]),
                "updated": m["updated_at"]})
best = {}
for s in std:
    if s["mid"] not in best or s["updated"] > best[s["mid"]]["updated"]:
        best[s["mid"]] = s
masked = []
for mid in sorted(best):
    s = best[mid]
    masked.append({"mem_member_id": mid, "mem_first_name": s["first"], "mem_last_name": s["last"],
                   "mem_email": mask_email(s["email"]), "mem_phone": mask_phone(s["phone"]), "mem_card": mask_card(s["card"]),
                   "mem_postal_code": s["postal"], "mem_country_code": s["country"], "mem_status": s["status"],
                   "mem_tier_code": s["tier_src"], "enrolled_date": s["enrolled"].isoformat(),
                   "loyalty_years": years_between_floor(AS_OF, s["enrolled"])})
MCOLS = ["mem_member_id", "mem_first_name", "mem_last_name", "mem_email", "mem_phone", "mem_card", "mem_postal_code",
         "mem_country_code", "mem_status", "mem_tier_code", "enrolled_date", "loyalty_years"]
out("lo_member_masked", MCOLS, [[r[c] for c in MCOLS] for r in masked])
MEM = {r["mem_member_id"]: r for r in masked}

# ------------------------------------------------------------------ M3: points ledger (earn / reversal / redeem)
tiers = rows("tier_rules.csv")
TIER = {t["tier_code"]: Decimal(t["multiplier"]) for t in tiers}
camps = [{"id": c["campaign_id"], "cat": trim_upper(c["category"]), "start": dt.date.fromisoformat(c["start_date"]),
          "end": dt.date.fromisoformat(c["end_date"]) if c["end_date"].strip() else None, "mult": Decimal(c["campaign_mult"])}
         for c in rows("campaigns.csv")]

def campaign_for(cat, d):
    hits = [c for c in camps if c["cat"] == cat and c["start"] <= d and (c["end"] is None or d <= c["end"])]
    if not hits:
        return None, Decimal("1.00")
    return hits[0]["id"], hits[0]["mult"]     # 'Return any': windows do not overlap per category (checked below)
for cat in {c["cat"] for c in camps}:
    spans = sorted([c for c in camps if c["cat"] == cat], key=lambda c: c["start"])
    for a, b in zip(spans, spans[1:]):
        assert a["end"] is not None and a["end"] < b["start"], "overlapping campaigns would make Return any nondeterministic"

ledger = []
for r in stg_line:
    mem = MEM.get(r["member_id"])
    if mem is None:                              # inner join to the member master: orphans do not earn
        continue
    d = dt.date.fromisoformat(r["txn_ts"][:10])
    tier_mult = TIER.get(mem["mem_tier_code"], Decimal("1.00")) if mem["mem_tier_code"] else Decimal("1.00")
    cid, cmult = campaign_for(r["category"], d)
    net = Decimal(r["net_amount"])
    earn = Decimal(0) if r["category"] == "GIFTCARD" else rhu(net * tier_mult * cmult, 0)
    ltype = "REVERSAL" if r["is_refund"] == "Y" else "EARN"
    pts = -earn if ltype == "REVERSAL" else earn
    ledger.append({"member_id": r["member_id"], "txn_id": r["txn_id"], "line_no": int(r["line_no"]), "ledger_type": ltype,
                   "ledger_ts": r["txn_ts"], "points": int(pts), "campaign_id": cid, "tier_mult": f"{tier_mult:.2f}",
                   "redeem_id": ""})
for r in stg_rd:
    if r["member_id"] not in MEM:
        continue
    ledger.append({"member_id": r["member_id"], "txn_id": r["txn_id"], "line_no": None, "ledger_type": "REDEEM",
                   "ledger_ts": r["redeem_ts"], "points": -int(r["points_used"]), "campaign_id": None, "tier_mult": None,
                   "redeem_id": r["redeem_id"]})
ledger.sort(key=lambda x: (x["ledger_ts"], x["txn_id"], x["line_no"] or 0, x["ledger_type"], x["redeem_id"]))
for i, x in enumerate(ledger, 1):
    x["ledger_id"] = i
    x["earn_date"] = x["ledger_ts"][:10]
LCOLS = ["ledger_id", "member_id", "txn_id", "line_no", "ledger_type", "ledger_ts", "earn_date", "points", "campaign_id", "tier_mult"]
out("lo_points_ledger", LCOLS, [[x[c] for c in LCOLS] for x in ledger])

# ------------------------------------------------------------------ M4: 12-month spend, tier, requal, rank (top-N, ties incl.)
lo12 = add_months(AS_OF, -12)
spend = {}
for r in stg_line:
    d = dt.date.fromisoformat(r["txn_ts"][:10])
    if lo12 < d <= AS_OF:
        v = Decimal(r["net_amount"]) * (-1 if r["is_refund"] == "Y" else 1)
        spend[r["member_id"]] = spend.get(r["member_id"], Decimal(0)) + v
rules = sorted([(Decimal(t["min_spend"]), Decimal(t["max_spend"]) if t["max_spend"].strip() else None, t["tier_code"]) for t in tiers])
def tier_for(s):
    hits = [code for lo_, hi, code in rules if lo_ <= s and (hi is None or s < hi)]
    assert len(hits) <= 1, "Report Error policy: overlapping tier ranges"
    return hits[0] if hits else None
mt = []
for mid in sorted(MEM):
    s = spend.get(mid, Decimal(0)).quantize(D2)
    t_new = tier_for(s)
    t_src = MEM[mid]["mem_tier_code"]
    mt.append({"member_id": mid, "spend_12m": f"{s:.2f}", "tier_code": t_new, "tier_src": t_src,
               "requal_flag": "N" if t_new == t_src else "Y"})
by_tier = {}
for m in mt:
    by_tier.setdefault(m["tier_code"], []).append(m)
for code, lst in by_tier.items():
    for m in lst:
        # RANK() (not DENSE_RANK): 1 + number of rows in the same tier with a strictly greater spend
        m["rank_in_tier"] = (1 + sum(1 for o in lst if Decimal(o["spend_12m"]) > Decimal(m["spend_12m"]))) if code is not None else None
# CDI Rank only emits the Top-N rows with RANKINDEX, so lo_member_tier carries no rank column
MTCOLS = ["member_id", "spend_12m", "tier_code", "tier_src", "requal_flag"]
out("lo_member_tier", MTCOLS, [[m[c] for c in MTCOLS] for m in mt])
top = [m for m in mt if m["rank_in_tier"] is not None and m["rank_in_tier"] <= 2]
out("lo_tier_top_spenders", ["member_id", "tier_code", "spend_12m", "rank_in_tier"],
    [[m["member_id"], m["tier_code"], m["spend_12m"], m["rank_in_tier"]] for m in sorted(top, key=lambda m: (m["tier_code"], m["rank_in_tier"], m["member_id"]))])
TIERM = {m["member_id"]: m for m in mt}

# ------------------------------------------------------------------ M5a: FIFO points expiry (closed form), M5b: fraud
by_mem = {}
for x in ledger:
    by_mem.setdefault(x["member_id"], []).append(x)
exp_rows = []
for mid in sorted(by_mem):
    xs = by_mem[mid]
    lots = sorted([x for x in xs if x["ledger_type"] == "EARN"], key=lambda x: (x["earn_date"], x["ledger_id"]))
    debits = sum(-x["points"] for x in xs if x["points"] < 0)
    earned = sum(x["points"] for x in xs if x["ledger_type"] == "EARN")
    cum, expired, balance, n_exp = 0, 0, 0, 0
    for lot in lots:
        p = lot["points"]
        consumed = min(max(debits - cum, 0), p)
        remaining = p - consumed
        cum += p
        exp_on = add_months(dt.date.fromisoformat(lot["earn_date"]), 12)
        if exp_on <= AS_OF:
            expired += remaining
            if remaining > 0:
                n_exp += 1
        else:
            balance += remaining
    exp_rows.append([mid, earned, debits, expired, balance, n_exp])
out("lo_points_expiry", ["member_id", "points_earned", "points_debited", "points_expired", "points_balance", "lots_expired"], exp_rows)

fraud = []
by_rd = {}
for r in stg_rd:
    by_rd.setdefault(r["member_id"], []).append(r)
for mid, rs in by_rd.items():
    for r in rs:
        t = ts_or_none(r["redeem_ts"])
        n = sum(1 for o in rs if t - dt.timedelta(hours=24) <= ts_or_none(o["redeem_ts"]) <= t)   # inclusive of simultaneous rows
        fraud.append([r["redeem_id"], mid, r["redeem_ts"], n, "Y" if n > 3 else "N"])
fraud.sort()
out("lo_fraud_flag", ["redeem_id", "member_id", "redeem_ts", "redemptions_24h", "fraud_flag"], fraud)

# ------------------------------------------------------------------ M6: member SCD2 (final-state rebuild)
def tracked(mid_row):
    return "|".join(x or "" for x in mid_row)
incoming = {}
for s in std:
    if s["mid"] not in incoming or s["updated"] > incoming[s["mid"]]["updated"]:
        incoming[s["mid"]] = s
inc_rows = {}
for mid, s in incoming.items():
    email = s["email"]
    vals = [s["tier_src"], s["postal"], email]
    inc_rows[mid] = {"tier_code": s["tier_src"], "postal_code": s["postal"], "email": email,
                     "hash": hashlib.sha256(tracked(vals).encode()).hexdigest()}
dim = rows("dim_member_hist.csv")
cur = {d["member_id"]: d for d in dim if d["current_flag"] == "Y"}
max_key = max(int(d["member_key"]) for d in dim)
new_keys = [m for m in sorted(inc_rows) if m not in cur]
changed = [m for m in sorted(inc_rows) if m in cur and
           hashlib.sha256(tracked([cur[m]["tier_code"] or None, cur[m]["postal_code"] or None, cur[m]["email"] or None]).encode()).hexdigest()
           != inc_rows[m]["hash"]]
versions = new_keys + changed                       # NEW and CHANGED get new keys in member_id order
key_of = {m: max_key + i for i, m in enumerate(sorted(versions), 1)}
# note: CHANGED/NEW keys are assigned in member_id order across both groups
dim_out = []
for d in dim:
    row = dict(d)
    if d["current_flag"] == "Y" and d["member_id"] in changed:
        row["valid_to"] = (AS_OF - dt.timedelta(days=1)).isoformat()
        row["current_flag"] = "N"
    dim_out.append([row["member_key"], row["member_id"], row["tier_code"], row["postal_code"], row["email"],
                    row["valid_from"], row["valid_to"], row["current_flag"]])
for m in versions:
    r = inc_rows[m]
    dim_out.append([key_of[m], m, r["tier_code"], r["postal_code"], r["email"], AS_OF.isoformat(), "9999-12-31", "Y"])
dim_out.sort(key=lambda r: int(r[0]))
out("dim_member", ["member_key", "member_id", "tier_code", "postal_code", "email", "valid_from", "valid_to", "current_flag"], dim_out)

# ------------------------------------------------------------------ M7: member summary (Hierarchy Builder JSON)
offers = rows("partner_offers.csv")
api = {trim_upper(r["member_id"]): trim_upper(r["api_tier_code"]) for r in rows("tier_api_mock.csv")}
expi = {r[0]: r for r in exp_rows}
summ = []
for m in mt:
    mid = m["member_id"]
    tier = m["tier_code"]
    offs = sorted(o["offer_id"] for o in offers if tier is not None and o["tier_code"] == tier)   # Return all
    e = expi.get(mid)
    bal = e[4] if e else 0
    exp_ = e[3] if e else 0
    api_t = api.get(mid)
    # SQL three-valued logic: a NULL tier makes the comparison NULL, IIF takes the false branch
    mismatch = "Y" if (api_t is not None and tier is not None and api_t != tier) else "N"
    doc = {"member_id": mid}
    if tier is not None:
        doc["tier"] = tier
    doc["points"] = {"balance": bal, "expired": exp_}
    doc["offers"] = offs
    summ.append([mid, tier, bal, exp_, len(offs), api_t, mismatch, json.dumps(doc, separators=(",", ":"))])
out("lo_member_summary", ["member_id", "tier_code", "points_balance", "points_expired", "offers_count", "api_tier_code", "tier_mismatch", "summary_json"], summ)
