#!/usr/bin/env python3
"""Submit a runs/submit JSON (or a single notebook path) with --no-wait, poll, and print every task's result AND its
error text (the shared run_job.py/run_designer.py only show the wrapper message). usage:
  runx.py job.json | runx.py --nb /Workspace/path/x.designer.ipynb"""
import json, subprocess, sys, time
P = "fevm-daphnedemos"
def cli(*a):
    r = subprocess.run(["databricks", *a, "-p", P, "-o", "json"], capture_output=True, text=True)
    return json.loads(r.stdout) if r.stdout.strip().startswith(("{", "[")) else {"_err": (r.stdout + r.stderr)[-800:]}
if sys.argv[1] == "--nb":
    spec = {"run_name": "x " + sys.argv[2].split("/")[-1], "tasks": [{"task_key": "t", "notebook_task": {"notebook_path": sys.argv[2]}}]}
else:
    spec = json.load(open(sys.argv[1]))
sub = cli("jobs", "submit", "--no-wait", "--json", json.dumps(spec))
if "run_id" not in sub:
    print("SUBMIT FAILED", sub); sys.exit(1)
rid = sub["run_id"]
while True:
    d = cli("jobs", "get-run", str(rid))
    st = d.get("state", {}).get("life_cycle_state")
    if st in ("TERMINATED", "INTERNAL_ERROR", "SKIPPED"):
        break
    time.sleep(15)
print("run", rid, d.get("state", {}).get("result_state"), d.get("state", {}).get("state_message", "")[:200])
bad = 0
for t in d.get("tasks", []):
    rs = t.get("state", {}).get("result_state")
    print(f"  {t['task_key']:28s} {rs}")
    if rs not in ("SUCCESS", "EXCLUDED", None):
        bad += 1
        o = cli("jobs", "get-run-output", str(t["run_id"]))
        print("    ERROR:", (o.get("error") or o.get("_err", ""))[:900].replace("\n", " | "))
        print("    TRACE tail:", (o.get("error_trace") or "")[-600:].replace("\n", " | "))
print("FAILED TASKS:", bad)
