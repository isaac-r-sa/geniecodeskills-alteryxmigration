#!/usr/bin/env python3
"""Keyed column diff (actual table vs expected CSV). Usage: MIG_SCHEMA=cat.sch diag.py table key1,key2 [tol]
Per column: rows where the value differs beyond tol (numeric: abs diff > tol; others: exact string). Prints top 3 examples."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from run_sql import run
S = os.environ["MIG_SCHEMA"]; VOL = "/Volumes/" + S.replace(".", "/") + "/raw/expected"
t, keys = sys.argv[1], [k for k in sys.argv[2].split(",") if k]
tol = float(sys.argv[3]) if len(sys.argv) > 3 else 0.0100001
_, desc = run(f"DESCRIBE TABLE {S}.{t}", show=False)
types = {r[0].lower(): r[1].lower() for r in desc if r[0] and not r[0].startswith("#")}
ecols = [c for c in run(f"SELECT * FROM read_files('{VOL}/{t}.csv', format=>'csv', header=>true) LIMIT 0", show=False)[0] if c != "_rescued_data"]
exp = f"read_files('{VOL}/{t}.csv', format=>'csv', header=>true, inferSchema=>false)"
on = " AND ".join(f"CAST(a.`{k}` AS STRING) = NULLIF(e.`{k}`, '')" for k in keys)
cnt = run(f"SELECT COUNT(*) FROM {S}.{t} a FULL OUTER JOIN {exp} e ON {on} WHERE a.`{keys[0]}` IS NULL OR e.`{keys[0]}` IS NULL", show=False)[1][0][0]
print(f"{t}: unmatched keys after join = {cnt}")
for c in ecols:
    if c.lower() in types and c.lower() not in [k.lower() for k in keys]:
        ty = types[c.lower()]
        if ty in ("double", "float", "int", "bigint", "decimal", "smallint", "tinyint") or ty.startswith("decimal"):
            cond = f"ABS(CAST(a.`{c}` AS DOUBLE) - TRY_CAST(NULLIF(e.`{c}`, '') AS DOUBLE)) > {tol} OR (a.`{c}` IS NULL) <> (NULLIF(e.`{c}`, '') IS NULL)"
        else:
            cond = f"COALESCE(CAST(a.`{c}` AS STRING), '<null>') <> COALESCE(NULLIF(CAST(e.`{c}` AS STRING), ''), '<null>')"
        n = run(f"SELECT COUNT(*) FROM {S}.{t} a JOIN {exp} e ON {on} WHERE {cond}", show=False)[1][0][0]
        if int(n):
            ex = run(f"SELECT a.`{c}`, e.`{c}` FROM {S}.{t} a JOIN {exp} e ON {on} WHERE {cond} LIMIT 3", show=False)[1]
            print(f"  {c:28s} {n:>6s} differ   e.g. actual/expected: {ex}")
