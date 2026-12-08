#!/usr/bin/env python3
"""Print every task state and the error of failed tasks for a run id. Usage: show_run.py <run_id>"""
import json, subprocess, sys
P = "fevm-daphnedemos"
rid = sys.argv[1]
d = json.loads(subprocess.run(["databricks", "jobs", "get-run", rid, "-p", P, "-o", "json"], capture_output=True, text=True).stdout)
print("run", rid, d.get("state", {}).get("result_state"), d.get("state", {}).get("state_message", "")[:200])
for t in d.get("tasks", []):
    st = t.get("state", {})
    print(f'  {t["task_key"]:70s} {st.get("result_state")}')
    if st.get("result_state") not in ("SUCCESS", "SKIPPED", "EXCLUDED", None):
        o = json.loads(subprocess.run(["databricks", "jobs", "get-run-output", str(t["run_id"]), "-p", P, "-o", "json"], capture_output=True, text=True).stdout or "{}")
        print("     ERROR:", (o.get("error") or "")[:700].replace("\n", " | "))
        print("     TRACE:", (o.get("error_trace") or "")[-700:].replace("\n", " | "))
