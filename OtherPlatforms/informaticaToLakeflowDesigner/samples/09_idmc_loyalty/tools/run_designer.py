#!/usr/bin/env python3
"""Run ONE Designer file headless as a serverless one-time job. Usage: run_designer.py /Workspace/path/x.designer.ipynb
Prints result state; on failure prints the error + trace tail."""
import json, subprocess, sys
P = "fevm-daphnedemos"
path = sys.argv[1]
spec = {"run_name": "cx " + path.split("/")[-1], "tasks": [{"task_key": "t", "notebook_task": {"notebook_path": path}}]}
r = subprocess.run(["databricks", "jobs", "submit", "-p", P, "--json", json.dumps(spec), "--timeout", "60m"], capture_output=True, text=True)
try:
    d = json.loads(r.stdout)
except json.JSONDecodeError:
    print(r.stdout[-1500:], r.stderr[-2500:]); sys.exit(1)
t = d["tasks"][0]; st = t.get("state", {})
print("run", d.get("run_id"), st.get("result_state"))
if st.get("result_state") != "SUCCESS":
    o = json.loads(subprocess.run(["databricks", "jobs", "get-run-output", str(t["run_id"]), "-p", P], capture_output=True, text=True).stdout or "{}")
    print("ERROR:", (o.get("error") or "")[:1500]); print((o.get("error_trace") or "")[-2500:]); sys.exit(2)
