#!/usr/bin/env python3
"""Independent plain-Python reference for wf_RETAIL_EDW_NIGHTLY with PowerCenter semantics
(high precision decimals, NULL-as-empty concatenation, Router multi-group, Master Outer, Use Last Value,
variable ports in sorted row order, sorted-input Aggregator last-row pass-through, Rank top/bottom N, Normalizer GCID).
Writes expected/<target>.csv."""
import csv, hashlib, os, re
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP

H = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(H, "..", "expected"); os.makedirs(OUT, exist_ok=True)
LOAD_DATE = date(2025, 12, 31); HIGH = Decimal("150"); BATCH = "NIGHTLY_20251231"


def rd(name):
    with open(os.path.join(H, "..", "data", name + ".csv")) as f:
        return [{k: (v if v != "" else None) for k, v in r.items()} for r in csv.DictReader(f)]


def D(x): return None if x is None else Decimal(x)
def r2(x, n=2): return None if x is None else x.quantize(Decimal(1).scaleb(-n), rounding=ROUND_HALF_UP)


def w(name, cols, rows):
    with open(os.path.join(OUT, name + ".csv"), "w", newline="") as f:
        cw = csv.writer(f); cw.writerow(cols)
        for r in rows:
            cw.writerow(["" if r[c] is None else (r[c].isoformat() if isinstance(r[c], (date, datetime)) else r[c]) for c in cols])
    print(f"{name:22s} {len(rows):6d}")


def initcap(s):        # Informatica: words delimited by whitespace AND non-alphanumeric characters
    out, prev = [], False
    for ch in s:
        out.append(ch.lower() if prev else ch.upper()); prev = ch.isalnum()
    return "".join(out)


def trim(s): return None if s is None else s.strip(" ")


# ============================================================ m_STG_SALES
def ts(s, fmt):
    try: return datetime.strptime(s, fmt)
    except (TypeError, ValueError): return None

hdr = {}
for o in rd("orders_web"):
    if o["order_status"] == "CANCELLED": continue
    t = ts(o["order_ts_txt"], "%Y-%m-%d %H:%M:%S") or ts(o["order_ts_txt"], "%d/%m/%Y %H:%M")
    pc = o["promo_code"]
    promo = re.match(r"(?i)^promo-([a-z0-9]+).*", pc).group(1).upper() if pc and re.fullmatch(r"(?i)^promo-.*", pc) else None
    hdr[("WEB", int(o["web_order_id"]))] = dict(customer_id=int(o["customer_no"]), ts=t, currency=trim(o["currency"]).upper(), promo=promo, store_id=None)
for o in rd("orders_store"):
    if o["receipt_status"] != "POSTED": continue
    hdr[("STORE", int(o["receipt_no"]))] = dict(customer_id=int(o["customer_ref"].strip()), ts=datetime.fromisoformat(o["sale_date"]), currency=o["currency"], promo=None, store_id=int(o["store_id"]))
for o in rd("orders_app"):
    if o["is_test"] != "N": continue
    hdr[("APP", int(o["app_order_id"]))] = dict(customer_id=int(o["cust"]), ts=datetime(1970, 1, 1) + timedelta(seconds=int(o["epoch_s"])), currency=o["ccy"], promo=None, store_id=None)

pv = sorted(rd("product_versions"), key=lambda r: (int(r["product_id"]), r["valid_from"], int(r["version_no"])))
fx = {(r["from_ccy"], date.fromisoformat(r["rate_date"])): Decimal(r["rate_to_eur"]) for r in rd("fx_rates")}


def lkp_product(pid, d):
    hit = None
    if d is None: return None
    for r in pv:      # cache order = ORDER BY of the SQL override; Use Last Value -> last match wins
        if int(r["product_id"]) == pid and date.fromisoformat(r["valid_from"]) <= d <= date.fromisoformat(r["valid_to"]):
            hit = r
    return hit


stg, err = [], []
for l in rd("order_lines"):
    qty = int(l["qty"])
    if not qty > 0: continue                                          # session SQL override wins over the mapping override
    ch, ono, lno, pid = l["channel_cd"], int(l["order_no"]), int(l["line_no"]), int(l["product_id"])
    h = hdr.get((ch, ono))                                            # Master Outer: keep every detail row
    price, disc = D(l["unit_price"]), D(l["disc_pct"])
    gross = None if price is None else qty * price
    odate = h["ts"].date() if h and h["ts"] else None
    net = None if gross is None else r2(gross * (1 - disc))
    cur = h["currency"] if h else None
    cur = "EUR" if cur is None or cur.strip() == "" else cur.strip().upper()        # MPLT_STD_CODE
    p = lkp_product(pid, odate)
    if cur == "EUR": rate = Decimal(1)
    else:
        rate = None
        for back in range(0, 4):
            if odate is None: break
            rate = fx.get((cur, odate - timedelta(days=back)))
            if rate is not None: break
    amt = None if net is None or rate is None else r2(net * rate)
    std = D(p["std_cost"]) if p else None
    margin = None if amt is None or std is None else r2(amt - qty * std)
    high = "Y" if amt is not None and amt >= HIGH else "N"
    miss = 0 if h else 1
    errs = [c for c, cond in [("NO_HEADER", miss == 1), ("NO_PRODUCT", p is None), ("BAD_PRICE", price is None), ("DATE_FX", miss == 0 and (odate is None or rate is None))] if cond]
    for c in errs:
        err.append(dict(ERROR_CODE=c, CHANNEL=ch, ORDER_NO=ono, LINE_NO=lno, PRODUCT_ID=pid, LOAD_DATE=LOAD_DATE))
    if not errs:
        stg.append(dict(ORDER_KEY=f"{ch}-{ono:08d}", CHANNEL=ch, ORDER_NO=ono, LINE_NO=lno, CUSTOMER_ID=h["customer_id"], STORE_ID=h["store_id"], ORDER_DATE=odate,
                        PRODUCT_ID=pid, PRODUCT_VERSION=int(p["version_no"]), PRODUCT_NAME=p["product_name"], CATEGORY=p["category"], QTY=qty, NET_AMOUNT=net,
                        CURRENCY=cur, FX_RATE=rate, AMOUNT_EUR=amt, MARGIN_EUR=margin, HIGH_VALUE_FLAG=high, PROMO=h["promo"], LOAD_DATE=LOAD_DATE))
w("stg_sales_line", list(stg[0]), stg)
w("err_sales_line", list(err[0]), err)

# ============================================================ m_DIM_CUSTOMER_SCD1
CTRY = {"DE": "DE", "GERMANY": "DE", "AT": "AT", "AUSTRIA": "AT", "CH": "CH", "SCHWEIZ": "CH", "NL": "NL"}
md5 = lambda *xs: hashlib.md5("|".join("" if x is None else x for x in xs).encode()).hexdigest()
dim = {int(r["customer_id"]): dict(CUSTOMER_SK=int(r["customer_sk"]), CUSTOMER_ID=int(r["customer_id"]), EMAIL=r["email"], SEGMENT=r["segment"], COUNTRY=r["country"],
                                   LAST_UPDATE_DT=date.fromisoformat(r["last_update_dt"]), ETL_BATCH_ID="INIT") for r in rd("dim_customer")}
profile, nxt, n_ins, n_upd = [], 1421, 0, 0
for c in sorted(rd("customers"), key=lambda r: int(r["cust_id"])):                      # SQ: Number Of Sorted Ports = 1
    cid = int(c["cust_id"])
    email = None if c["email_addr"] is None else c["email_addr"].strip().lower()
    country = CTRY.get((c["country_txt"] or "").strip().upper(), "XX") if c["country_txt"] is not None else "XX"
    seg = "UNKNOWN" if c["segment_cd"] is None or c["segment_cd"].strip() == "" else c["segment_cd"].strip().upper()
    phone = None if c["phone"] is None else "+49 " + re.sub(r"[^0-9]", "", c["phone"].replace("+49", "").replace("0049-", ""))
    profile.append(dict(CUSTOMER_ID=cid, FULL_NAME=initcap(c["first_nm"].strip()) + " " + initcap(c["last_nm"].strip()), PHONE=phone,
                        CREATED_DT=datetime.strptime(c["created_yyyymmdd"], "%Y%m%d").date()))
    old = dim.get(cid)
    if old is None:
        dim[cid] = dict(CUSTOMER_SK=nxt, CUSTOMER_ID=cid, EMAIL=email, SEGMENT=seg, COUNTRY=country, LAST_UPDATE_DT=LOAD_DATE, ETL_BATCH_ID=BATCH); nxt += 1; n_ins += 1
    elif md5(email, seg, country) != md5(old["EMAIL"], old["SEGMENT"], old["COUNTRY"]):
        old.update(EMAIL=email, SEGMENT=seg, COUNTRY=country, LAST_UPDATE_DT=LOAD_DATE, ETL_BATCH_ID=BATCH); n_upd += 1
print("dim inserts", n_ins, "updates", n_upd)
w("dim_customer", ["CUSTOMER_SK", "CUSTOMER_ID", "EMAIL", "SEGMENT", "COUNTRY", "LAST_UPDATE_DT", "ETL_BATCH_ID"], list(dim.values()))
w("customer_profile", ["CUSTOMER_ID", "FULL_NAME", "PHONE", "CREATED_DT"], profile)

# ============================================================ m_FACT_SALES
fact, prev_c, prev_o, cum, seq = [], None, None, Decimal(0), 0
rows = sorted(stg, key=lambda r: (r["CUSTOMER_ID"], r["ORDER_DATE"], r["ORDER_KEY"], r["LINE_NO"]))
for i, r in enumerate(rows):
    same = r["CUSTOMER_ID"] == prev_c
    cum = cum + r["AMOUNT_EUR"] if same else r["AMOUNT_EUR"]
    seq = (seq if r["ORDER_KEY"] == prev_o else seq + 1) if same else 1
    prev_c, prev_o = r["CUSTOMER_ID"], r["ORDER_KEY"]
    d = dim.get(r["CUSTOMER_ID"])
    tier = "GOLD" if cum >= 1500 else ("SILVER" if cum >= 500 else "BRONZE")
    fact.append(dict(FACT_SK=5000001 + i, ORDER_KEY=r["ORDER_KEY"], LINE_NO=r["LINE_NO"], CUSTOMER_SK=d["CUSTOMER_SK"] if d else -1, CUSTOMER_ID=r["CUSTOMER_ID"],
                     ORDER_DATE=r["ORDER_DATE"], CHANNEL=r["CHANNEL"], STORE_ID=r["STORE_ID"], PRODUCT_ID=r["PRODUCT_ID"], CATEGORY=r["CATEGORY"], QTY=r["QTY"],
                     AMOUNT_EUR=r["AMOUNT_EUR"], MARGIN_EUR=r["MARGIN_EUR"], CUM_SPEND_EUR=cum, CUST_ORDER_SEQ=seq, LOYALTY_TIER=tier, ETL_BATCH_ID=BATCH,
                     _seg=d["SEGMENT"] if d else "UNKNOWN", _month=r["ORDER_DATE"].strftime("%Y-%m"), _hv=r["HIGH_VALUE_FLAG"]))
FC = ["FACT_SK", "ORDER_KEY", "LINE_NO", "CUSTOMER_SK", "CUSTOMER_ID", "ORDER_DATE", "CHANNEL", "STORE_ID", "PRODUCT_ID", "CATEGORY", "QTY", "AMOUNT_EUR", "MARGIN_EUR",
      "CUM_SPEND_EUR", "CUST_ORDER_SEQ", "LOYALTY_TIER", "ETL_BATCH_ID"]
w("fact_sales", FC, fact)

def median(xs):
    xs = sorted(xs); n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2

g = {}
for f in fact:                                     # sorted input: groups arrive in sort order, last row wins for pass-through ports
    g.setdefault((f["CUSTOMER_SK"], f["CUSTOMER_ID"], f["_month"]), []).append(f)
acm = [dict(CUSTOMER_SK=k[0], CUSTOMER_ID=k[1], MONTH_KEY=k[2], REVENUE_EUR=sum(x["AMOUNT_EUR"] for x in v),
            ORDERS=max(x["CUST_ORDER_SEQ"] for x in v) - min(x["CUST_ORDER_SEQ"] for x in v) + 1,
            LINES_WEB=sum(1 for x in v if x["CHANNEL"] == "WEB"), HIGH_VALUE_LINES=sum(1 for x in v if x["_hv"] == "Y"),
            MEDIAN_LINE_EUR=r2(median([x["AMOUNT_EUR"] for x in v])), TIER_AT_MONTH_END=v[-1]["LOYALTY_TIER"], SEGMENT=v[-1]["_seg"]) for k, v in g.items()]
w("agg_customer_month", list(acm[0]), acm)

pm = {}
for f in fact:
    k = (f["CATEGORY"], f["PRODUCT_ID"], f["_month"]); e = pm.setdefault(k, [Decimal(0), 0]); e[0] += f["AMOUNT_EUR"]; e[1] += f["QTY"]


def rank_n(items, key, n, desc, label):
    out = []
    groups = {}
    for it in items: groups.setdefault(it[0], []).append(it)
    for gk, v in groups.items():
        v.sort(key=lambda x: key(x), reverse=desc)
        if len(v) > n and key(v[n - 1]) == key(v[n]):
            print(f"WARNING {label}: tie at the cutoff in group {gk}")
        for i, it in enumerate(v[:n]):
            rk = 1 + sum(1 for x in v if (key(x) > key(it) if desc else key(x) < key(it)))
            out.append((it, rk))
    return out

top = [dict(CATEGORY=it[0][0], MONTH_KEY=it[0][1], PRODUCT_ID=it[1], REVENUE_EUR=it[2], QTY=it[3], RANK_NO=rk)
       for it, rk in rank_n([((k[0], k[2]), k[1], v[0], v[1]) for k, v in pm.items()], lambda x: x[2], 3, True, "TOP3")]
w("top_products_month", list(top[0]), top)

# ============================================================ m_AGG_STORE_KPI
act = {}
for f in fact:
    if f["CHANNEL"] != "STORE": continue
    q = (f["ORDER_DATE"].month - 1) // 3 + 1
    e = act.setdefault((f["STORE_ID"], f["ORDER_DATE"].year, q), [Decimal(0), Decimal(0), 0]); e[0] += f["AMOUNT_EUR"]; e[1] += f["MARGIN_EUR"]; e[2] += 1
tgt = {}
for t in rd("store_targets"):
    for q in range(1, 5):                           # Normalizer: one row per occurrence, also when the value is NULL
        tgt[(int(t["store_id"]), int(t["fiscal_year"]), q)] = D(t[f"tgt_q{q}"])
stores = {int(s["store_id"]): s for s in rd("stores")}
kpi, wl_in = [], []
for k in sorted(set(act) | set(tgt)):              # Full Outer Join
    a_ = act.get(k); tq = tgt.get(k)
    actual = a_[0] if a_ else Decimal(0)
    raw = None if tq is None or tq == 0 else actual / tq * 100
    status = "NO TARGET" if raw is None else ("ON TRACK" if raw >= 100 else ("AT RISK" if raw >= 80 else "OFF TRACK"))
    s = stores.get(k[0])
    row = dict(STORE_ID=k[0], STORE_NAME=s["store_name"] if s else None, REGION=s["region"] if s else None, FISCAL_YEAR=k[1], QUARTER=k[2], TARGET_EUR=tq, ACTUAL_EUR=actual,
               ATTAIN_PCT=r2(raw, 1), MARGIN_PCT=Decimal(0) if actual == 0 else r2(a_[1] / actual * 100), LINES=a_[2] if a_ else 0, KPI_STATUS=status, ETL_BATCH_ID=BATCH)
    kpi.append(row)
    if raw is not None: wl_in.append(((row["REGION"], k[2]), k[0], raw, row["ATTAIN_PCT"]))
w("store_quarter_kpi", list(kpi[0]), kpi)
wl = [dict(REGION=it[0][0], QUARTER=it[0][1], STORE_ID=it[1], ATTAIN_PCT=it[3], WATCH_RANK=rk) for it, rk in rank_n(wl_in, lambda x: x[2], 2, False, "BOTTOM2")]
w("store_watchlist", list(wl[0]), wl)
