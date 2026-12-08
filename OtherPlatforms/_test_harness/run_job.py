#!/usr/bin/env python3
"""Submit a Lakeflow Job spec (JSON file, jobs/runs/submit format: tasks with notebook_task / sql_task / condition_task,
depends_on, run_if, ...) as one run and wait. Usage: run_job.py job_spec.json
Prints every task's result; for failed tasks the error + trace tail."""
import json, subprocess, sys
P = "fevm-daphnedemos"
spec = json.load(open(sys.argv[1]))
r = subprocess.run(["databricks", "jobs", "submit", "-p", P, "--json", json.dumps(spec), "--timeout", "90m"], capture_output=True, text=True)
try:
    d = json.loads(r.stdout)
except json.JSONDecodeError:
    print(r.stdout[-1500:], r.stderr[-2500:]); sys.exit(1)
print("run", d.get("run_id"), d.get("state", {}).get("result_state"), d.get("state", {}).get("state_message", "")[:300])
bad = 0
for t in d.get("tasks", []):
    st = t.get("state", {}); print(f'  {t["task_key"]:45s} {st.get("result_state")}')
    if st.get("result_state") not in ("SUCCESS", "EXCLUDED", None):
        bad += 1
        o = json.loads(subprocess.run(["databricks", "jobs", "get-run-output", str(t["run_id"]), "-p", P], capture_output=True, text=True).stdout or "{}")
        print("    ERROR:", (o.get("error") or "")[:1200]); print((o.get("error_trace") or "")[-1500:])
sys.exit(1 if bad else 0)
