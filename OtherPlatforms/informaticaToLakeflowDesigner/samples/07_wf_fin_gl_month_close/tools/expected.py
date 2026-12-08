#!/usr/bin/env python3
"""Independent reference implementation of wf_FIN_GL_MONTH_CLOSE with PowerCenter semantics (no Spark, no Designer).

Run A (default, watermark $$LAST_EXTRACT_DATE = 2026-10-31): every target in ../expected/<table>.csv
Run B (watermark 2026-11-10): only the decision gate result and the stage counts are reported (FALSE branch).

Conventions that PowerCenter leaves to arrival order are fixed here as contracts (documented in LEARNINGS.md):
  * Sequence Generator values: NEXTVAL assigned in ascending ACCOUNT_CODE order over the insert path.
  * Rank ties at the cutoff: ascending ACCOUNT_CODE, then FISCAL_PERIOD.
  * Sorted-input Aggregator pass-through (last row): sort key (company, account, period, doc_no, cost_center).
Money: Decimal, every ROUND is HALF_UP (PowerCenter ROUND).
"""
import csv, hashlib, os, sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP, getcontext

getcontext().prec = 28
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")
EXP = os.path.join(HERE, "..", "expected")
os.makedirs(EXP, exist_ok=True)

LOAD_DATE = date(2026, 12, 8)
EXPIRE_DATE = LOAD_DATE - timedelta(days=1)
HIGH = date(9999, 12, 31)
ERR_THRESHOLD = Decimal("0.02")
REVIEW_LIMIT = Decimal("250000")
WATCH_LIMIT = Decimal("500000")
WM_RUN_A = date(2026, 10, 31)
WM_RUN_B = date(2026, 11, 10)
D = lambda s: date.fromisoformat(s)


def r2(x):
    return None if x is None else x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def rows(name):
    with open(os.path.join(DATA, name), newline="") as f:
        return list(csv.DictReader(f))


def write(name, header, data):
    p = os.path.join(EXP, name + ".csv")
    with open(p, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        for r in data:
            w.writerow(["" if v is None else (f"{v:f}" if isinstance(v, Decimal) else (v.isoformat() if isinstance(v, date) else v)) for v in r])
    print(f"{name:24s} {len(data):6d}")


def trim(s):
    return "" if s is None else s.strip()


def lpad8(s):
    return trim(s).rjust(8, "0")[:8] if trim(s) else "00000000"


def md5(*parts):
    return hashlib.md5("|".join("" if p is None else str(p) for p in parts).encode()).hexdigest()


# ------------------------------------------------------------------ FX
fx = {}
for r in rows("src_fx_rates.csv"):
    fx[(D(r["rate_date"]), r["currency"].strip().upper())] = Decimal(r["rate_to_eur"])


def month_end_prior(d):
    return date(d.year, d.month, 1) - timedelta(days=1)


def rate_to_eur(post, ccy):
    """unconnected-lookup fallback chain: exact date -> prior month end -> NULL"""
    if post is None:
        return None
    exact = fx.get((post, ccy))
    if exact is not None:
        return exact
    return fx.get((month_end_prior(post), ccy))


# ------------------------------------------------------------------ M1: journal + budget staging
companies = {r["company_code"].strip().upper(): r for r in rows("dim_company.csv")}
assert len(companies) == 6, "dim_company must be unique on company_code"


def parse_journal(line):
    l = line.rstrip("\n")
    f = lambda a, b: l[a:b]
    amt_txt = trim(f(29, 44))
    post_txt = trim(f(18, 26))
    try:
        post = datetime.strptime(post_txt, "%Y%m%d").date() if len(post_txt) == 8 else None
    except ValueError:
        post = None
    return dict(
        company_code=trim(f(0, 4)).upper(), account_code=lpad8(f(4, 12)),
        cost_center=trim(f(12, 18)) or "UNASSIGNED", post_date=post,
        currency_code=trim(f(26, 29)).upper(), amount_txn=Decimal(amt_txt) if amt_txt else None,
        doc_no=trim(f(44, 54)), description_txt=trim(f(54, 92)), ledger_code=trim(f(92, 94)),
        counterparty_code=trim(f(94, 98)).upper() or None)


def journal_run(wm):
    files = [x.strip() for x in open(os.path.join(DATA, "gl_journal_filelist.txt")) if x.strip()]
    recs = []
    for path in files:
        fname = os.path.basename(path)
        with open(os.path.join(DATA, fname)) as fh:
            for line in fh:
                if not line.strip():
                    continue
                recs.append(parse_journal(line))
    # Source filter: LEDGER <> 'BU' AND AMOUNT <> 0 (NULL drops the row)
    filt = [r for r in recs if r["ledger_code"] != "BU" and r["amount_txn"] not in (None, Decimal(0))]
    posted, review, default = [], [], []
    for r in filt:
        rate_exact = fx.get((r["post_date"], r["currency_code"])) if r["post_date"] else None
        rate_prior = fx.get((month_end_prior(r["post_date"]), r["currency_code"])) if r["post_date"] else None
        rate = rate_exact if rate_exact is not None else rate_prior
        r["fx_rate_eur"] = rate
        r["amount_eur"] = r2(r["amount_txn"] * rate) if rate is not None else None
        r["fiscal_period"] = r["post_date"].strftime("%Y%m") if r["post_date"] else None
        is_posted = (r["post_date"] is not None and r["post_date"] > wm and r["amount_eur"] is not None)
        is_review = abs(r["amount_txn"]) >= REVIEW_LIMIT
        if is_posted:
            posted.append(r)
        if is_review:
            review.append(r)
        if not (is_posted or is_review):
            if r["post_date"] is None:
                r["reject_reason"] = "BAD_DATE"
            elif r["post_date"] <= wm:
                r["reject_reason"] = "BEFORE_WATERMARK"
            elif r["amount_eur"] is None:
                r["reject_reason"] = "NO_FX_RATE"
            else:
                r["reject_reason"] = "UNROUTED"
            default.append(r)
    return filt, posted, review, default


def stg_cols(r):
    return [r["company_code"], r["account_code"], r["cost_center"], r["post_date"], r["currency_code"],
            r["amount_txn"], r["fx_rate_eur"], r["amount_eur"], r["doc_no"], r["description_txt"],
            r["ledger_code"], r["counterparty_code"], r["fiscal_period"]]


STG_HDR = ["company_code", "account_code", "cost_center", "post_date", "currency_code", "amount_txn", "fx_rate_eur",
           "amount_eur", "doc_no", "description_txt", "ledger_code", "counterparty_code", "fiscal_period"]


def budget_stage():
    out = []
    for r in rows("src_budget.csv"):
        if r["budget_version"].strip() != "BUD2026_V1":      # session SQL override beats the mapping override
            continue
        for p in range(1, 13):
            amt = r[f"amt_p{p:02d}"]
            out.append([r["budget_version"], int(r["fiscal_year"]), r["company_code"].strip().upper(),
                        lpad8(r["account_code"]), r["cost_center"].strip(), p,
                        f"{r['fiscal_year']}{p:02d}", Decimal(amt) if amt not in ("", None) else None])
    return out


# ------------------------------------------------------------------ M2: SCD2 dim_account
def dim_seed():
    seed = []
    for r in rows("dim_account_seed.csv"):
        seed.append(dict(account_sk=int(r["account_sk"]), account_code=r["account_code"].strip(),
                         account_name=r["account_name"].strip(), parent_account_code=(r["parent_account_code"] or None),
                         account_type=r["account_type"].strip(), valid_from=D(r["valid_from"]),
                         valid_to=D(r["valid_to"]), current_flag=r["current_flag"]))
    cur_name = {s["account_code"]: s["account_name"] for s in seed if s["current_flag"] == "Y"}
    for s in seed:
        s["parent_account_name"] = cur_name.get(s["parent_account_code"]) if s["parent_account_code"] else None
        s["row_hash"] = md5(s["account_name"], s["parent_account_code"], s["account_type"], s["parent_account_name"])
    return seed


def snapshot():
    snap = rows("src_coa_snapshot.csv")
    recs = {}
    for r in snap:
        code = lpad8(r["acct_code"])
        assert code not in recs, f"duplicate account {code} in snapshot"
        recs[code] = dict(account_code=code, account_name=trim(r["acct_name"]),
                          parent_account_code=trim(r["parent_acct_code"]) or None,
                          account_type=trim(r["acct_type"]).upper(), status=trim(r["status"]).upper())
    name_all = {k: v["account_name"] for k, v in recs.items()}          # self-join: parent description from the same extract
    for v in recs.values():
        v["parent_account_name"] = name_all.get(v["parent_account_code"]) if v["parent_account_code"] else None
        v["row_hash"] = md5(v["account_name"], v["parent_account_code"], v["account_type"], v["parent_account_name"])
    return recs


def scd2(seed, snap):
    active = {k: v for k, v in snap.items() if v["status"] == "ACTIVE"}
    cur = {s["account_code"]: s for s in seed if s["current_flag"] == "Y"}
    history = [s for s in seed if s["current_flag"] == "N"]
    max_sk = max(s["account_sk"] for s in seed)
    out, dd_deleted = [], []
    insert_keys = sorted(set(active) - set(cur) | {k for k in active if k in cur and active[k]["row_hash"] != cur[k]["row_hash"]})
    seq = {k: max_sk + i + 1 for i, k in enumerate(insert_keys)}       # Sequence Generator, insert path, contract order
    for s in history:
        out.append(s)
    for code, s in cur.items():
        if code not in active:
            dd_deleted.append(code)                                   # DD_DELETE: removed from the COA
            continue
        if active[code]["row_hash"] == s["row_hash"]:
            out.append(s)                                             # DD_REJECT-equivalent: no change, keep
        else:
            e = dict(s); e["valid_to"] = EXPIRE_DATE; e["current_flag"] = "N"
            out.append(e)                                             # DD_UPDATE: expire old version
    for code in insert_keys:
        a = active[code]
        out.append(dict(account_sk=seq[code], account_code=code, account_name=a["account_name"],
                        parent_account_code=a["parent_account_code"], parent_account_name=a["parent_account_name"],
                        account_type=a["account_type"], valid_from=LOAD_DATE, valid_to=HIGH, current_flag="Y",
                        row_hash=a["row_hash"]))
    # cur-unchanged rows need their parent_account_name too (already in seed dict)
    return out, dd_deleted, insert_keys


# ------------------------------------------------------------------ main
def run(wm, write_files=True):
    filt, posted, review, default = journal_run(wm)
    n_stg, n_err = len(posted), len(default)
    ratio = Decimal(n_err) / Decimal(n_stg + n_err)
    gate = (ratio < ERR_THRESHOLD)
    print(f"[watermark {wm}] journal lines after filter {len(filt)} | stg {n_stg} | review {len(review)} | "
          f"err {n_err} | err ratio {ratio:.4f} -> gate {'TRUE (facts + elimination)' if gate else 'FALSE (email + hold)'}")
    if not write_files:
        return gate
    write("stg_gl_journal_line", STG_HDR, [stg_cols(r) for r in posted])
    write("gl_journal_review", ["company_code", "account_code", "post_date", "doc_no", "currency_code", "amount_txn"],
          [[r["company_code"], r["account_code"], r["post_date"], r["doc_no"], r["currency_code"], r["amount_txn"]] for r in review])
    write("err_gl_journal_line", STG_HDR + ["reject_reason"], [stg_cols(r) + [r["reject_reason"]] for r in default])
    bud = budget_stage()
    write("stg_budget_line", ["budget_version", "fiscal_year", "company_code", "account_code", "cost_center",
                              "period_no", "fiscal_period", "budget_amount"], bud)
    return gate, posted, default


def main():
    gate_b = run(WM_RUN_B, write_files=False)
    gate_a, posted, default = run(WM_RUN_A)
    assert gate_a, "run A is designed to take the TRUE branch"
    seed, snap = dim_seed(), snapshot()
    out, dd, ins = scd2(seed, snap)
    print(f"dim_account: seed {len(seed)} | inserts {len(ins)} | DD_DELETE {len(dd)} | output {len(out)}")
    out.sort(key=lambda s: (s["account_code"], s["valid_from"], s["account_sk"]))
    write("dim_account", ["account_sk", "account_code", "account_name", "parent_account_code", "parent_account_name",
                          "account_type", "valid_from", "valid_to", "current_flag", "row_hash"],
          [[s["account_sk"], s["account_code"], s["account_name"], s["parent_account_code"], s["parent_account_name"],
            s["account_type"], s["valid_from"], s["valid_to"], s["current_flag"], s["row_hash"]] for s in out])
    with open(os.path.join(EXP, "_dd_deleted_accounts.txt"), "w") as f:
        f.write("\n".join(sorted(dd)) + "\n")
    # ---- current dimension view used by facts
    cur_type = {s["account_code"]: s["account_type"] for s in out if s["current_flag"] == "Y"}
    facts(posted, cur_type)
    interco(posted)
    tb_variance()


def acct_type_fallback(acct, cur_type):
    if acct in cur_type:
        return cur_type[acct]
    grp = acct[:2] + "000000"
    if grp in cur_type:
        return cur_type[grp]
    return "UNKNOWN"


def fx_usd(post, ccy="USD"):
    return rate_to_eur(post, ccy)


def facts(posted, cur_type):
    # company lookup (Report Error: dim_company unique, asserted) + account type fallback + triangulated USD
    grp = defaultdict(list)
    detail = []
    for r in posted:
        if r["cost_center"] == "UNASSIGNED":            # session override: WHERE cost_center <> 'UNASSIGNED'
            continue
        rate_usd = fx_usd(r["post_date"])
        amt_usd = r2(r["amount_eur"] / rate_usd) if rate_usd is not None else None   # triangulation EUR -> USD
        atype = acct_type_fallback(r["account_code"], cur_type)
        rr = dict(r); rr["amount_usd"] = amt_usd; rr["account_type"] = atype
        detail.append(rr)
    # sorted-input aggregator: group (company, account, period), sort (company, account, period, doc_no, cost_center)
    detail.sort(key=lambda x: (x["company_code"], x["account_code"], x["fiscal_period"], x["doc_no"], x["cost_center"]))
    aggs = []
    for r in detail:
        k = (r["company_code"], r["account_code"], r["fiscal_period"])
        if not aggs or aggs[-1]["k"] != k:
            aggs.append({"k": k, "sum": Decimal(0), "n": 0, "last_cc": None, "type": None})
        a = aggs[-1]
        if r["amount_usd"] is not None:
            a["sum"] += r["amount_usd"]
        a["n"] += 1
        a["last_cc"] = r["cost_center"]
        a["type"] = r["account_type"]
    # running YTD (variable-port semantics), per company+account+fiscal year, ordered by period
    ytd = {}
    out = []
    for a in aggs:
        c, acct, per = a["k"]
        key = (c, acct, per[:4])
        ytd[key] = ytd.get(key, Decimal(0)) + a["sum"]
        out.append(dict(company_code=c, account_code=acct, account_type=a["type"], fiscal_period=per,
                        cost_center_last=a["last_cc"], doc_count=a["n"], period_amount_usd=r2(a["sum"]),
                        ytd_amount_usd=r2(ytd[key])))
    main_rows, watch, rej = [], [], []
    for o in out:
        g_main = o["account_type"] != "UNKNOWN"
        g_watch = abs(o["ytd_amount_usd"]) >= WATCH_LIMIT
        if g_main:
            main_rows.append(o)
        if g_watch:
            watch.append(o)
        if not (g_main or g_watch):
            rej.append(o)
    H = ["company_code", "company_name", "account_code", "account_type", "fiscal_period", "cost_center_last",
         "doc_count", "period_amount_usd", "ytd_amount_usd"]
    cname = {k: v["company_name"] for k, v in companies.items()}
    fm = lambda o: [o["company_code"], cname[o["company_code"]], o["account_code"], o["account_type"], o["fiscal_period"],
                    o["cost_center_last"], o["doc_count"], o["period_amount_usd"], o["ytd_amount_usd"]]
    write("fact_gl_balance", H, [fm(o) for o in main_rows])
    write("gl_balance_watch", H, [fm(o) for o in watch])
    write("rej_gl_balance", H, [fm(o) for o in rej])
    return out


def interco(posted):
    recv = [r for r in posted if r["account_code"] == "19900100" and r["counterparty_code"]]
    pay = [r for r in posted if r["account_code"] == "29900100" and r["counterparty_code"]]
    pairs, unmatched = [], []
    for a in recv:
        hits = [b for b in pay if b["doc_no"] == a["doc_no"] and a["company_code"] == b["counterparty_code"]
                and a["counterparty_code"] == b["company_code"] and a["amount_eur"] + b["amount_eur"] == 0]
        if hits:
            for b in hits:
                pairs.append([a["doc_no"], a["company_code"], a["counterparty_code"], "19900100", a["amount_eur"], "AUTO"])
        else:
            unmatched.append([a["doc_no"], a["company_code"], a["counterparty_code"], a["amount_eur"], a["fiscal_period"]])
    for r in rows("src_interco_manual.csv"):
        pairs.append([r["adj_doc_no"], r["company_code"].strip().upper(), r["counterparty_code"].strip().upper(),
                      "19900100", Decimal(r["amount_eur"]), "MANUAL"])
    write("fact_interco_elim", ["doc_no", "company_a", "company_b", "account_recv", "amount_elim", "source_flag"], pairs)
    write("interco_unmatched", ["doc_no", "company_code", "counterparty_code", "amount_eur", "fiscal_period"], unmatched)


def iban_ok(iban):
    if not iban:
        return "N"
    s = iban.replace(" ", "")
    if len(s) < 5:
        return "N"
    num = "".join(str(int(c, 36)) for c in s[4:] + s[:4])
    return "Y" if int(num) % 97 == 1 else "N"


def tb_variance():
    fact = rows_from_out = None
    # actual by company/account/period from fact_gl_balance (main group); budget from stg_budget_line
    fact = list(csv.DictReader(open(os.path.join(EXP, "fact_gl_balance.csv"))))
    act = defaultdict(lambda: None)
    atype = {}
    for r in fact:
        k = (r["company_code"], r["account_code"], r["fiscal_period"])
        v = Decimal(r["period_amount_usd"])
        act[k] = v if act[k] is None else act[k] + v
        atype[k] = r["account_type"]          # type from the actual side of the same row; budget-only rows -> UNKNOWN
    bud = defaultdict(lambda: None)
    for b in budget_stage():
        k = (b[2], b[3], b[6])
        if b[7] is not None:
            bud[k] = b[7] if bud[k] is None else bud[k] + b[7]
        else:
            bud.setdefault(k, None)
    keys = set(act) | set(bud)
    rowsout = []
    for k in keys:
        c, acct, per = k
        a, bb = act.get(k), bud.get(k)
        at = atype.get(k, "UNKNOWN")
        av = a if a is not None else Decimal(0)
        bv = bb if bb is not None else Decimal(0)
        var = av - bv
        if bb is None:
            status = "NO_BUDGET"
        elif abs(var) < 1000:
            status = "ON_PLAN"
        elif var > 0:
            status = "OVER"
        else:
            status = "UNDER"
        ibn = companies[c]["bank_iban"] if c in companies else ""
        rowsout.append(dict(company_code=c, account_code=acct, account_type=at, fiscal_period=per,
                            actual_usd=r2(a), budget_usd=r2(bb), variance_usd=r2(var), variance_status=status,
                            bank_iban_valid=iban_ok(ibn)))
    # rank within company by variance desc (ties: account asc, period asc), keep ROW_NUMBER <= 3
    byc = defaultdict(list)
    for r in rowsout:
        byc[r["company_code"]].append(r)
    top = []
    for c, lst in byc.items():
        lst.sort(key=lambda r: (-r["variance_usd"], r["account_code"], r["fiscal_period"]))
        prev, rank = None, 0
        for i, r in enumerate(lst, 1):
            if r["variance_usd"] != prev:
                rank = i
                prev = r["variance_usd"]
            r["rank_index"] = rank
            r["rn"] = i
            if i <= 3:
                top.append(r)
    H = ["company_code", "account_code", "account_type", "fiscal_period", "actual_usd", "budget_usd", "variance_usd",
         "variance_status", "bank_iban_valid", "rank_index"]
    fl = lambda r: [r["company_code"], r["account_code"], r["account_type"], r["fiscal_period"], r["actual_usd"],
                    r["budget_usd"], r["variance_usd"], r["variance_status"], r["bank_iban_valid"], r["rank_index"]]
    write("trial_balance_variance", H, [fl(r) for r in sorted(rowsout, key=lambda r: (r["company_code"], r["account_code"], r["fiscal_period"]))])
    write("top_variance_rank", H, [fl(r) for r in sorted(top, key=lambda r: (r["company_code"], r["rn"]))])
    tot = defaultdict(lambda: Decimal(0))
    for r in rowsout:
        tot[r["company_code"]] += (r["actual_usd"] or Decimal(0))
    chk = []
    for c in sorted(tot):
        bal = r2(tot[c])
        chk.append([c, bal, "BALANCED" if abs(bal) < Decimal("0.01") else "OUT_OF_BALANCE"])
    write("tb_company_check", ["company_code", "sum_actual_usd", "balance_check"], chk)


if __name__ == "__main__":
    main()
