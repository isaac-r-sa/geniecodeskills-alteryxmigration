#!/usr/bin/env python3
"""Run SQL statements on the fevm serverless warehouse. Usage: run_sql.py "SQL" | run_sql.py -f file.sql"""
import json, subprocess, sys, time
WH = "2070ab597ea5159d"; P = "fevm-daphnedemos"
def run(stmt, show=True):
    body = json.dumps({"warehouse_id": WH, "statement": stmt, "wait_timeout": "50s", "on_wait_timeout": "CONTINUE", "format": "JSON_ARRAY", "disposition": "INLINE"})
    r = json.loads(subprocess.run(["databricks", "api", "post", "/api/2.0/sql/statements", "-p", P, "--json", body], capture_output=True, text=True).stdout)
    while r.get("status", {}).get("state") in ("PENDING", "RUNNING"):
        time.sleep(3)
        r = json.loads(subprocess.run(["databricks", "api", "get", f"/api/2.0/sql/statements/{r['statement_id']}", "-p", P], capture_output=True, text=True).stdout)
    st = r.get("status", {})
    if st.get("state") != "SUCCEEDED":
        raise SystemExit(f"FAILED: {st.get('error', {}).get('message', r)[:1500]}\nSQL: {stmt[:400]}")
    cols = [c["name"] for c in r.get("manifest", {}).get("schema", {}).get("columns", [])]
    rows = r.get("result", {}).get("data_array", []) or []
    if show and cols:
        print(" | ".join(cols))
        for row in rows[:50]: print(" | ".join("" if v is None else str(v) for v in row))
    return cols, rows
if __name__ == "__main__":
    if sys.argv[1] == "-f":
        for s in [x.strip() for x in open(sys.argv[2]).read().split(";\n") if x.strip()]: run(s)
    else:
        run(sys.argv[1])
