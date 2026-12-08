#!/usr/bin/env python3
"""Print per-task state and the first error of the newest run whose run_name contains the given text.
Usage: last_errors.py 'infa_01 wf_FIN_GL_MONTH_CLOSE' [max_chars]"""
import json, subprocess, sys
P = "fevm-daphnedemos"
needle = sys.argv[1]; n = int(sys.argv[2]) if len(sys.argv) > 2 else 900
api = lambda path: json.loads(subprocess.run(["databricks", "api", "get", path, "-p", P], capture_output=True, text=True).stdout or "{}")
runs = [r for r in api("/api/2.2/jobs/runs/list?limit=25").get("runs", []) if needle in (r.get("run_name") or "")]
if not runs:
    sys.exit("no run found")
rid = runs[0]["run_id"]
g = api(f"/api/2.2/jobs/runs/get?run_id={rid}")
print("run", rid, g.get("state", {}).get("result_state"))
for t in g.get("tasks", []):
    st = t.get("state", {})
    print(f'  {t["task_key"]:46s} {st.get("result_state")}')
    if st.get("result_state") == "FAILED":
        o = api(f"/api/2.2/jobs/runs/get-output?run_id={t['run_id']}")
        print("     ERR:", (o.get("error") or "")[:n])
        tr = (o.get("error_trace") or "")
        if tr:
            print("     TRACE tail:", tr[-300:].replace("\n", " | "))
