#!/usr/bin/env python3
"""Explicit semantic checks beyond row-for-row: DD_DELETE effect, SCD2 history shape, Report Error uniqueness.
Usage: checks.py  (run after the close job, against daphnedemos_catalog.mig_cx_infa_01)"""
import os, sys
sys.path.insert(0, os.path.join(os.path.expanduser("~"), "lakeflow_migration_skills_work/complex_2026_12/common"))
from run_sql import run
S = "daphnedemos_catalog.mig_cx_infa_01"
H = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
removed = [l.strip() for l in open(os.path.join(H, "expected", "_dd_deleted_accounts.txt")) if l.strip()]
seed = run(f"SELECT account_code FROM {S}.dim_account_seed WHERE current_flag = 'Y'", show=False)[1]
seed_current = {r[0] for r in seed}
ok = []
def check(name, cond, detail=""):
    ok.append(cond); print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""))

# DD_DELETE: removed accounts were current in the seed and have no current row now
cur_now = {r[0] for r in run(f"SELECT account_code FROM {S}.dim_account WHERE current_flag = 'Y'", show=False)[1]}
check("DD_DELETE: removed accounts had a current seed row", all(a in seed_current for a in removed), f"{len(removed)} accounts")
check("DD_DELETE: removed accounts have no current row after the run", not any(a in cur_now for a in removed))
hist_removed = run(f"SELECT COUNT(*) FROM {S}.dim_account WHERE account_code IN ({','.join(repr(a) for a in removed)})", show=False)[1][0][0]
check("DD_DELETE: removed accounts' rows are gone (none left, history included)", int(hist_removed) == 0, f"rows left={hist_removed}")
# SCD2 shape
dup_cur = run(f"SELECT COUNT(*) FROM (SELECT account_code FROM {S}.dim_account WHERE current_flag='Y' GROUP BY account_code HAVING COUNT(*) > 1)", show=False)[1][0][0]
check("SCD2: at most one current row per account", int(dup_cur) == 0)
expired = run(f"SELECT COUNT(*) FROM {S}.dim_account WHERE current_flag='N' AND valid_to = DATE'2026-12-07'", show=False)[1][0][0]
paired = run(f"SELECT COUNT(*) FROM {S}.dim_account n WHERE n.current_flag='Y' AND n.valid_from = DATE'2026-12-08' AND n.account_code IN (SELECT o.account_code FROM {S}.dim_account o WHERE o.current_flag='N' AND o.valid_to = DATE'2026-12-07')", show=False)[1][0][0]
multi = run(f"SELECT COUNT(*) FROM (SELECT account_code FROM {S}.dim_account WHERE valid_from = DATE'2026-12-08' GROUP BY account_code HAVING COUNT(*) > 1)", show=False)[1][0][0]
check("SCD2: every expired version has exactly one new current version (2026-12-08)", int(expired) > 0 and int(paired) == int(expired) and int(multi) == 0,
      f"expired={expired} paired new versions={paired}")
exp_hist = run(f"SELECT COUNT(*) FROM {S}.dim_account_seed WHERE current_flag='N'", show=False)[1][0][0]
now_hist = run(f"SELECT COUNT(*) FROM {S}.dim_account WHERE current_flag='N' AND valid_to < DATE'2026-12-07'", show=False)[1][0][0]
check("SCD2: seed history rows preserved", int(now_hist) == int(exp_hist), f"seed={exp_hist} now={now_hist}")
sk_dups = run(f"SELECT COUNT(*) - COUNT(DISTINCT account_sk) FROM {S}.dim_account", show=False)[1][0][0]
check("Sequence: surrogate keys unique", int(sk_dups) == 0)
min_new = run(f"SELECT MIN(account_sk), MAX(account_sk) FROM {S}.dim_account WHERE valid_from = DATE'2026-12-08'", show=False)[1][0]
check("Sequence: new keys continue after the seed max (1256+)", int(min_new[0]) > 1255, f"min={min_new[0]} max={min_new[1]}")
# Lookup Report Error precondition
dupc = run(f"SELECT COUNT(*) - COUNT(DISTINCT company_code) FROM {S}.dim_company", show=False)[1][0][0]
check("Report Error lookup: dim_company unique on company_code (no multiple match)", int(dupc) == 0)
print(f"\n{sum(ok)}/{len(ok)} checks pass")
