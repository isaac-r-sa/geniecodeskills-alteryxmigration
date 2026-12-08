#!/usr/bin/env python3
"""[infa_03 patch: timestamps compared to the second; validate.py compares DATE only]
Usage: MIG_SCHEMA=cat.sch validate.py table1 table2 ... (expected CSVs in /Volumes/<cat>/<sch>/raw/expected/<table>.csv).
Compare every pipeline output table with its expected CSV (order-insensitive, both directions, numeric tolerance 0.01)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from run_sql import run

S = os.environ["MIG_SCHEMA"]                      # e.g. daphnedemos_catalog.mig_cx_infa_01
VOL = "/Volumes/" + S.replace(".", "/") + "/raw/expected"
TABLES = ["stg_sales_line", "err_sales_line", "dim_customer", "customer_profile", "fact_sales", "agg_customer_month", "top_products_month", "store_quarter_kpi", "store_watchlist"]
NUM = ("int", "bigint", "double", "decimal", "float", "long", "smallint", "tinyint")


def norm(col, typ, src_is_string):
    c = f"`{col}`"
    if src_is_string:
        c = f"TRY_CAST(NULLIF({c}, '') AS {typ})"
    if typ.split("(")[0] in NUM:
        return f"COALESCE(CAST(ROUND(CAST({c} AS DOUBLE), 2) AS STRING), '<null>') AS `{col}`"
    if typ == "timestamp":
        return f"COALESCE(DATE_FORMAT(CAST({c} AS TIMESTAMP), 'yyyy-MM-dd HH:mm:ss'), '<null>') AS `{col}`"
    if typ == "date":
        return f"COALESCE(CAST(CAST({c} AS DATE) AS STRING), '<null>') AS `{col}`"
    return f"COALESCE(CAST({c} AS STRING), '<null>') AS `{col}`"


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
