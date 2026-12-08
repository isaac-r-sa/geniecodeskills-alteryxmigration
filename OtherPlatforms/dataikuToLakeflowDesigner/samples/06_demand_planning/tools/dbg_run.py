#!/usr/bin/env python3
"""Submit ONE workspace notebook (Designer file or .py notebook) as a run, wait, print the first error lines.
Usage: dbg_run.py <workspace path>"""
import json, subprocess, sys, time
P = "fevm-daphnedemos"
path = sys.argv[1]
spec = {"run_name": "dbg " + path.split("/")[-1], "tasks": [{"task_key": "t", "notebook_task": {"notebook_path": path}}]}
rid = json.loads(subprocess.run(["databricks", "jobs", "submit", "-p", P, "--no-wait", "--json", json.dumps(spec), "-o", "json"],
                                capture_output=True, text=True).stdout)["run_id"]
while True:
    d = json.loads(subprocess.run(["databricks", "jobs", "get-run", str(rid), "-p", P, "-o", "json"], capture_output=True, text=True).stdout)
    if d.get("state", {}).get("life_cycle_state") in ("TERMINATED", "INTERNAL_ERROR", "SKIPPED"):
        break
    time.sleep(5)
t = d["tasks"][0]
print("run", rid, d["state"].get("result_state"), t["state"].get("result_state"))
if t["state"].get("result_state") != "SUCCESS":
    o = json.loads(subprocess.run(["databricks", "jobs", "get-run-output", str(t["run_id"]), "-p", P, "-o", "json"], capture_output=True, text=True).stdout or "{}")
    print("ERROR:", (o.get("error") or "")[:1000])
