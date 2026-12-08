#!/usr/bin/env python3
"""Usage: MIG_SCHEMA=cat.sch validate.py table1 table2 ... (expected CSVs in /Volumes/<cat>/<sch>/raw/expected/<table>.csv).
Compare every pipeline output table with its expected CSV (order-insensitive, both directions, numeric tolerance 0.01)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from run_sql import run

S = os.environ["MIG_SCHEMA"]                      # e.g. daphnedemos_catalog.mig_cx_infa_01
VOL = "/Volumes/" + S.replace(".", "/") + "/raw/expected"
TABLES = ["stg_sales_line", "err_sales_line", "dim_customer", "customer_profile", "fact_sales", "agg_customer_month", "top_products_month", "store_quarter_kpi", "store_watchlist"]
NUM = ("int", "bigint", "double", "decimal", "float", "long", "smallint", "tinyint")


STRICT_EMPTY = os.environ.get("STRICT_EMPTY") == "1"   # 1 = '' and NULL are different values


def norm(col, typ, src_is_string):
    """Normalize one column for a set comparison (2026-12 rules, see SKILL.md Step 10):
    numbers: CAST to DECIMAL(38,9) first (removes binary float noise such as 30.0049999999 vs 30.005), then ROUND 2;
    timestamps: compared to the SECOND (DATE granularity hides boundary bugs); dates as DATE;
    strings: '' and NULL are the same unless STRICT_EMPTY=1 (DSS treats both as empty; CSV export cannot tell them apart)."""
    c = f"`{col}`"
    base = typ.split("(")[0]
    if src_is_string:
        c = f"TRY_CAST(NULLIF({c}, '') AS {typ})"
    if base in NUM:
        return f"COALESCE(CAST(ROUND(CAST(CAST({c} AS DOUBLE) AS DECIMAL(38,9)), 2) AS STRING), '<null>') AS `{col}`"
    if base.startswith("timestamp"):
        return f"COALESCE(DATE_FORMAT({c}, 'yyyy-MM-dd HH:mm:ss'), '<null>') AS `{col}`"
    if base == "date":
        return f"COALESCE(CAST(CAST({c} AS DATE) AS STRING), '<null>') AS `{col}`"
    if STRICT_EMPTY:
        return f"COALESCE(CAST({c} AS STRING), '<null>') AS `{col}`"
    return f"COALESCE(NULLIF(CAST({c} AS STRING), ''), '<null>') AS `{col}`"


results = []
for t in sys.argv[1:]:
    _, desc = run(f"DESCRIBE TABLE {S}.{t}", show=False)
    schema = [(r[0].upper(), r[1].lower()) for r in desc if r[0] and not r[0].startswith("#")]
    real = {r[0].upper(): r[0] for r in desc if r[0] and not r[0].startswith("#")}
    exp_cols = run(f"SELECT * FROM read_files('{VOL}/{t}.csv', format=>'csv', header=>true, inferSchema=>false) LIMIT 0", show=False)[0]
    exp_cols = [c.upper() for c in exp_cols if c != "_rescued_data"]
    missing = [c for c in exp_cols if c not in dict(schema)]
    extra = [c for c, _ in schema if c not in exp_cols]
    if missing:
        results.append((t, "COLUMNS", f"missing in actual: {missing}")); continue
    cols = [(c, dict(schema)[c]) for c in exp_cols]
    act = f"SELECT {', '.join(norm(real[c], ty, False).replace(f'AS `{real[c]}`', f'AS `{c}`') for c, ty in cols)} FROM {S}.{t}"
    exp = f"SELECT {', '.join(norm(c, ty, True) for c, ty in cols)} FROM read_files('{VOL}/{t}.csv', format=>'csv', header=>true, inferSchema=>false)"
    _, r = run(f"WITH a AS ({act}), e AS ({exp}) SELECT (SELECT COUNT(*) FROM a), (SELECT COUNT(*) FROM e), "
               f"(SELECT COUNT(*) FROM (SELECT * FROM a EXCEPT ALL SELECT * FROM e)), (SELECT COUNT(*) FROM (SELECT * FROM e EXCEPT ALL SELECT * FROM a))", show=False)
    na, ne, a_not_e, e_not_a = (int(x) for x in r[0])
    ok = a_not_e == 0 and e_not_a == 0
    results.append((t, "PASS" if ok else "FAIL", f"actual {na} rows | expected {ne} rows | only-in-actual {a_not_e} | only-in-expected {e_not_a}"
                    + (f" | extra cols {extra}" if extra else "")))
    if not ok:
        print(f"--- {t}: sample of differing rows")
        run(f"WITH a AS ({act}), e AS ({exp}) (SELECT 'actual' AS side, * FROM (SELECT * FROM a EXCEPT ALL SELECT * FROM e) LIMIT 4) "
            f"UNION ALL (SELECT 'expected', * FROM (SELECT * FROM e EXCEPT ALL SELECT * FROM a) LIMIT 4)")

print()
for t, s, m in results:
    print(f"{s:5s} {t:34s} {m}")
print(f"\n{sum(1 for _, s, _ in results if s == 'PASS')}/{len(results)} outputs match")
