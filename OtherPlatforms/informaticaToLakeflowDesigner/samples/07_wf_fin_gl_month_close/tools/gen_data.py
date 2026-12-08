#!/usr/bin/env python3
"""Deterministic synthetic data for wf_FIN_GL_MONTH_CLOSE (synthetic retail company, seed 20261208).

Writes ../data/:
  gl_journal_20261201.txt, gl_journal_20261202.txt, gl_journal_20261203.txt   fixed-width journal (3 daily files)
  gl_journal_filelist.txt                                                    indirect file list (PowerCenter indirect source)
  src_budget.csv            wide budget source, 12 period amount columns      (Normalizer input)
  src_coa_snapshot.csv      chart-of-accounts extract, dirty, with removals   (SCD2 input)
  dim_account_seed.csv      DIM_ACCOUNT state after the previous load (SCD2 history)
  dim_company.csv           company master, unique company_code (Report Error lookup)
  src_fx_rates.csv          daily rate to EUR per currency (gaps -> fallback chain)

Fixed-width journal layout (record = 98 chars, all positions 1-based):
  1-4   COMPANY_CODE   (may be lower case / space padded)
  5-12  ACCOUNT_CODE   (8, may have trailing spaces)
  13-18 COST_CENTER    (6, blank = unassigned)
  19-26 POST_DATE      (YYYYMMDD, some invalid)
  27-29 CURRENCY       (3)
  30-44 AMOUNT         (15, right-justified, 2 decimals, signed)
  45-54 DOC_NO         (10)
  55-92 DESCRIPTION    (38)
  93-94 LEDGER_CODE    (AC actual, BU budget copy that must be filtered out)
  95-98 COUNTERPARTY   (4, intercompany partner, blank if none)
"""
import csv, os, random
from datetime import date, timedelta
from decimal import Decimal

random.seed(20261208)
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "data")
os.makedirs(OUT, exist_ok=True)


def wcsv(name, header, rows):
    with open(os.path.join(OUT, name), "w", newline="") as f:
        cw = csv.writer(f)
        cw.writerow(header)
        cw.writerows(rows)
    print(f"{name:28s} {len(rows):6d}")


COMPANIES = [("DE01", "EUR", "Retail Germany GmbH"), ("AT02", "EUR", "Retail Austria GmbH"),
             ("CH03", "CHF", "Retail Schweiz AG"), ("US04", "USD", "Retail USA Inc"),
             ("PL05", "PLN", "Retail Polska Sp z o o"), ("UK06", "GBP", "Retail UK Ltd")]
# company IBANs (mod-97 valid for all but two, used by the Java-style check digit validation)
def iban_mod97_ok(s):
    s = s.replace(" ", "")
    rearr = s[4:] + s[:4]
    num = "".join(str(int(c, 36)) for c in rearr)
    return int(num) % 97 == 1
def make_iban(cc, bban):
    body = bban
    for check in range(2, 100):
        cand = f"{cc}{check:02d}{body}"
        if iban_mod97_ok(cand):
            return cand
    raise RuntimeError("no iban")
BANKS = {"DE01": "DE", "AT02": "AT", "CH03": "CH", "US04": "US", "PL05": "PL", "UK06": "GB"}
IBANS = {}
for c, _, _ in COMPANIES:
    bban = "".join(random.choice("0123456789") for _ in range(16))
    cc = BANKS[c]
    IBANS[c] = make_iban(cc, bban) if cc != "US" else None  # US: not an IBAN country -> check fails by design
# two deliberately invalid IBANs (typo in bank master)
IBANS["PL05"] = IBANS["PL05"][:-1] + ("0" if IBANS["PL05"][-1] != "0" else "1")

wcsv("dim_company.csv", ["company_code", "company_name", "local_ccy", "bank_iban"],
     [[c, n, ccy, IBANS[c] or ""] for c, ccy, n in COMPANIES])

# ------------------------------------------------------------------ chart of accounts (current snapshot + seed)
GROUPS = {"1": "ASSET", "2": "LIABILITY", "3": "EQUITY", "4": "INCOME", "5": "EXPENSE"}
accounts = []   # (code, name, parent, type)
parents = {"1": "10000000", "2": "20000000", "3": "30000000", "4": "40000000", "5": "50000000"}
for top, typ in GROUPS.items():
    accounts.append((parents[top], f"{typ.title()} root", "", typ))
    for sub in range(1, 9):
        scode = f"{top}{sub}0000000"[:8]
        accounts.append((scode, f"{typ.title()} group {sub}", parents[top], typ))
        for leaf in range(1, 6):
            code = f"{top}{sub}{leaf:02d}0000"[:8]
            accounts.append((code, f"{typ.title()} {sub}.{leaf} account", scode, typ))
# intercompany accounts (1990xxxx receivable, 2990xxxx payable)
accounts.append(("19900100", "Intercompany receivable", "10000000", "ASSET"))
accounts.append(("29900100", "Intercompany payable", "20000000", "LIABILITY"))
accounts = [a for a in accounts]
ACC = {a[0]: a for a in accounts}
PARENT_BY_CODE = {a[0]: a[2] for a in accounts}

# seed = state after previous run (includes ~8 history rows already expired)
seed_rows = []
sk = 1000
d_old = date(2025, 1, 1)
d_open = date(2026, 1, 1)
for code, name, parent, typ in accounts:
    sk += 1
    seed_rows.append([sk, code, name, parent, typ, d_open.isoformat(), "9999-12-31", "Y"])
# history: some accounts renamed earlier in 2026 (expired rows)
hist_pick = random.sample([a for a in accounts if a[3] != "EQUITY"], 8)
for code, name, parent, typ in hist_pick:
    sk += 1
    seed_rows.append([sk, code, name + " (old)", parent, typ, d_old.isoformat(), (d_open - timedelta(days=1)).isoformat(), "N"])
# accounts that will be REMOVED from the COA in this run (DD_DELETE)
removed_codes = {a[0] for a in random.sample([a for a in accounts if a[3] in ("EXPENSE", "INCOME") and a[0][1] != "0"], 10)}

# current snapshot: dirty extract
snap = []
changed_codes = set(random.sample([a[0] for a in accounts if a[0] not in removed_codes and a[3] != "EQUITY" and a[0][1] != "0"], 25))
for code, name, parent, typ in accounts:
    if code in removed_codes:
        if random.random() < 0.5:
            continue                                        # dropped from the extract
        snap.append([f" {code}", name, parent, typ.lower(), "INACTIVE"])  # or extracted as INACTIVE
        continue
    nm, pa, ty = name, parent, typ
    if code in changed_codes:
        nm = name + " REVISED"
        if random.random() < 0.3:
            ty = typ
    ty_out = ty.lower() if random.random() < 0.2 else ty
    code_out = code + " " if random.random() < 0.05 else code
    snap.append([code_out, nm, pa, ty_out, "ACTIVE"])
# new accounts (insert path)
new_accts = [("51900100", "Shrinkage (new)", "50000000", "EXPENSE"),
             ("51900200", "Digital coupons (new)", "50000000", "EXPENSE"),
             ("41900300", "Marketplace commission (new)", "40000000", "INCOME"),
             ("19900200", "IC loan receivable", "10000000", "ASSET")]
for code, name, parent, typ in new_accts:
    snap.append([code, name, parent, typ, "ACTIVE"])
# a parent-less extra with a parent that does not exist in the extract (outer join must keep it)
snap.append(["61000001", "Orphan test account", "99999999", "EXPENSE", "ACTIVE"])
random.shuffle(snap)
wcsv("src_coa_snapshot.csv", ["acct_code", "acct_name", "parent_acct_code", "acct_type", "status"], snap)

# dim_account_seed carries the removed accounts too (they are current in the target now)
for row in seed_rows:
    pass
wcsv("dim_account_seed.csv", ["account_sk", "account_code", "account_name", "parent_account_code", "account_type",
                              "valid_from", "valid_to", "current_flag"], seed_rows)

# ------------------------------------------------------------------ FX rates to EUR (gaps on purpose)
CCYS = {"EUR": Decimal("1.0"), "CHF": Decimal("0.9412"), "USD": Decimal("1.0684"), "PLN": Decimal("4.2561"), "GBP": Decimal("0.8714")}
fx = []
d = date(2026, 10, 1)
while d <= date(2026, 11, 30):
    for ccy, base in CCYS.items():
        if ccy == "EUR":
            rate = Decimal("1")
        else:
            rate = (base * (Decimal("1") + Decimal(str(round(random.uniform(-0.01, 0.01), 4))))).quantize(Decimal("0.0001"))
        # gaps: USD has no rates on Nov 14-15 and PLN none on Nov 22 -> fallback to prior month-end / exact
        if ccy == "USD" and d in (date(2026, 11, 14), date(2026, 11, 15)):
            continue
        if ccy == "PLN" and d == date(2026, 11, 22):
            continue
        fx.append([d.isoformat(), ccy, f"{rate:.4f}"])
    d += timedelta(days=1)
wcsv("src_fx_rates.csv", ["rate_date", "currency", "rate_to_eur"], fx)

# ------------------------------------------------------------------ fixed-width journal, 3 daily files
ACCOUNT_POOL = [a[0] for a in accounts if a[0][1] != "0" and a[0][0] != "1" or a[0][0] == "1"]
LEAVES = [a[0] for a in accounts if a[0][2:] != "000000" and a[0][1:3] != "00" and a[0] not in ("19900100", "29900100")]
COSTC = ["CC1001", "CC1002", "CC1003", "CC2010", "CC2011", "CC3050", "      "]
DESC = ["Store sales settlement", "Payroll accrual", "DC freight invoice", "Utility bill", "Rent accrual",
        "Shrink adjustment", "Vendor rebate", "FX revaluation", "Coupon redemption", "Interco charge"]


def fw(s, n):
    s = s[:n]
    return s + " " * (n - len(s))


def fw_num(v, n):
    s = f"{v:.2f}"
    return s.rjust(n)[-n:]


def journal_line(day_idx, i):
    comp, ccy_local, _ = random.choice(COMPANIES)
    acct = random.choice(LEAVES)
    if random.random() < 0.02:
        acct = "19900100"   # intercompany receivable
    elif random.random() < 0.02:
        acct = "29900100"   # intercompany payable
    post = date(2026, 11, 1) + timedelta(days=random.randint(0, 29))
    if random.random() < 0.003:
        post = date(2026, 10, 28)                       # late-arriving prior-period row (watermark trap)
    datestr = post.strftime("%Y%m%d")
    if random.random() < 0.008:
        datestr = "20261345"                            # invalid month -> bad date
    ccy = ccy_local if random.random() < 0.8 else random.choice(list(CCYS))
    amt = Decimal(random.randint(-900000, 900000)) / Decimal(100)
    if random.random() < 0.03:
        amt = Decimal("0.00")                           # zero amount -> source filter
    if random.random() < 0.01:
        amt = Decimal(random.randint(25000000, 60000000)) / Decimal(100)   # review threshold
    doc = f"D{day_idx}{i:08d}"[:10]
    cp = ""
    if acct in ("19900100", "29900100"):
        cp = random.choice([c for c, _, _ in COMPANIES if c != comp])
        doc = f"IC{random.randint(1, 400):08d}"
    ledger = "AC" if random.random() < 0.97 else "BU"
    comp_out = comp.lower() if random.random() < 0.04 else comp
    acct_out = acct + "  " if random.random() < 0.03 else acct
    cc = random.choice(COSTC)
    desc = random.choice(DESC)
    line = (fw(comp_out, 4) + fw(acct_out, 8) + fw(cc, 6) + fw(datestr, 8) + fw(ccy, 3) + fw_num(amt, 15)
            + fw(doc, 10) + fw(desc, 38) + fw(ledger, 2) + fw(cp, 4))
    assert len(line) == 98, len(line)
    return line


def ic_pair_lines(day_idx, n, start):
    out = []
    for j in range(n):
        a, b = random.sample([c for c, _, _ in COMPANIES], 2)
        amt = Decimal(random.randint(10000, 400000)) / Decimal(100)
        doc = f"IC{start + j:08d}"
        post = date(2026, 11, random.randint(1, 30))
        if j % 9 == 8:
            amt = amt + Decimal("0.01")          # mismatched mirror -> unmatched in elimination
        ccy = "EUR"
        recv = fw(a, 4) + fw("19900100", 8) + fw("CC1001", 6) + fw(post.strftime("%Y%m%d"), 8) + fw(ccy, 3) + fw_num(amt, 15) + fw(doc, 10) + fw("Interco receivable", 38) + fw("AC", 2) + fw(b, 4)
        pay = fw(b, 4) + fw("29900100", 8) + fw("CC1001", 6) + fw(post.strftime("%Y%m%d"), 8) + fw(ccy, 3) + fw_num(-amt, 15) + fw(doc, 10) + fw("Interco payable", 38) + fw("AC", 2) + fw(a, 4)
        out += [recv, pay]
    return out

FILES = ["gl_journal_20261201.txt", "gl_journal_20261202.txt", "gl_journal_20261203.txt"]
counts = [1300, 1250, 1200]
for k, fname in enumerate(FILES):
    lines = [journal_line(k + 1, i) for i in range(counts[k])]
    if k < 2:
        lines += ic_pair_lines(k + 1, 45, 1 + k * 100)
    # a few short / blank records the reader must survive as bad rows
    lines.append(fw("", 98))
    with open(os.path.join(OUT, fname), "w") as f:
        f.write("\n".join(lines) + "\n")
    print(f"{fname:28s} {len(lines):6d}")
with open(os.path.join(OUT, "gl_journal_filelist.txt"), "w") as f:
    f.write("\n".join(f"/Volumes/daphnedemos_catalog/mig_cx_infa_01/raw/src/{x}" for x in FILES) + "\n")

# ------------------------------------------------------------------ budget (wide, 12 period columns)
budget = []
for comp, _, _ in COMPANIES:
    for acct in random.sample(LEAVES, 30):
        for cc in ["CC1001", "CC2010"]:
            amts = []
            for p in range(12):
                v = None if random.random() < 0.05 else f"{random.randint(-50000, 200000) / 100:.2f}"
                amts.append(v)
            budget.append(["BUD2026_V1", 2026, comp, acct, cc] + amts)
for comp, _, _ in COMPANIES[:3]:
    for acct in random.sample(LEAVES, 6):
        budget.append(["BUD2026_V0", 2026, comp, acct, "CC1001"] + [f"{random.randint(0, 9000) / 100:.2f}" for _ in range(12)])
wcsv("src_budget.csv", ["budget_version", "fiscal_year", "company_code", "account_code", "cost_center"]
     + [f"amt_p{p:02d}" for p in range(1, 13)], budget)

manual = [["MAN0001", "DE01", "AT02", "2026-11-30", "1250.00", "Year-end FX true-up"],
          ["MAN0002", "CH03", "US04", "2026-11-28", "-310.45", "Management fee reversal"],
          ["MAN0003", "PL05", "UK06", "2026-11-29", "87.10", "Freight recharge"]]
wcsv("src_interco_manual.csv", ["adj_doc_no", "company_code", "counterparty_code", "adj_date", "amount_eur", "adj_text"], manual)
