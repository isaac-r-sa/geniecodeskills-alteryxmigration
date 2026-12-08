#!/usr/bin/env python3
"""wf_RETAIL_EDW_NIGHTLY as ONE Lakeflow Job run: worklets flattened into task dependencies, decision gate = run_if ALL_SUCCESS,
reusable session = one task. Usage: run_workflow.py <workspace folder with the 4 Designer files>"""
import json, subprocess, sys
P, W = "fevm-daphnedemos", sys.argv[1]
nb = lambda m: {"notebook_path": f"{W}/{m}.designer.ipynb"}
spec = {"run_name": "xtest wf_RETAIL_EDW_NIGHTLY " + W.split("/")[-1], "tasks": [
    {"task_key": "s_m_STG_SALES", "notebook_task": nb("m_STG_SALES")},
    {"task_key": "s_m_DIM_CUSTOMER_SCD1", "notebook_task": nb("m_DIM_CUSTOMER_SCD1")},
    {"task_key": "s_m_FACT_SALES", "notebook_task": nb("m_FACT_SALES"), "run_if": "ALL_SUCCESS",
     "depends_on": [{"task_key": "s_m_STG_SALES"}, {"task_key": "s_m_DIM_CUSTOMER_SCD1"}]},
    {"task_key": "s_m_AGG_STORE_KPI", "notebook_task": nb("m_AGG_STORE_KPI"), "depends_on": [{"task_key": "s_m_FACT_SALES"}]}]}
r = subprocess.run(["databricks", "jobs", "submit", "-p", P, "--json", json.dumps(spec), "--timeout", "60m"], capture_output=True, text=True)
try:
    d = json.loads(r.stdout)
except json.JSONDecodeError:
    print(r.stdout[-1500:], r.stderr[-1500:]); sys.exit(1)
print("run", d.get("run_id"), d.get("state", {}).get("result_state"), d.get("state", {}).get("state_message", "")[:200])
for t in d.get("tasks", []):
    st = t.get("state", {}); print(f'  {t["task_key"]:24s} {st.get("result_state")}')
    if st.get("result_state") not in ("SUCCESS", None):
        o = json.loads(subprocess.run(["databricks", "jobs", "get-run-output", str(t["run_id"]), "-p", P], capture_output=True, text=True).stdout or "{}")
        print("    ERROR:", (o.get("error") or "")[:900]); print((o.get("error_trace") or "")[-1200:])
