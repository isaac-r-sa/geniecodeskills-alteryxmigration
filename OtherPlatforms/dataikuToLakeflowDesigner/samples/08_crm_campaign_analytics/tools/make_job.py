#!/usr/bin/env python3
"""Builds the Lakeflow job spec (runs/submit format) for one pass. Usage: make_job.py <pass_dir> <ws_pass_dir> <out.json>
One run chains CRM_CORE tasks then CAMPAIGN tasks (the CAMPAIGN table-update trigger on crm_rfm is modelled as depends_on)."""
import json, sys
PASS, WS, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
WH = "2070ab597ea5159d"
nb = lambda n: {"notebook_path": f"{WS}/{n}.designer.ipynb"}
sqlf = lambda f: {"warehouse_id": WH, "file": {"path": f"{WS}/sql/{f}"}}
dep = lambda *k: [{"task_key": x} for x in k]
tasks = [
    {"task_key": "crm_core_customers", "notebook_task": nb("crm_core_customers")},
    {"task_key": "crm_core_rfm", "notebook_task": nb("crm_core_rfm"), "depends_on": dep("crm_core_customers")},
    {"task_key": "campaign_prep", "notebook_task": nb("campaign_prep"), "depends_on": dep("crm_core_rfm")},
    {"task_key": "set_vars", "notebook_task": {"notebook_path": f"{WS}/set_variables.py"}, "depends_on": dep("crm_core_rfm")},
    {"task_key": "cond_build_attribution", "condition_task": {"op": "EQUAL_TO", "left": "{{tasks.set_vars.values.build_attribution}}", "right": "true"},
     "depends_on": dep("set_vars")},
    {"task_key": "gate_checks", "sql_task": sqlf("crm_gate.sql"), "depends_on": dep("campaign_prep")},
    {"task_key": "attribution_de", "notebook_task": nb("attribution_de"),
     "depends_on": [{"task_key": "cond_build_attribution", "outcome": "true"}, {"task_key": "gate_checks"}]},
    {"task_key": "attribution_at", "notebook_task": nb("attribution_at"),
     "depends_on": [{"task_key": "cond_build_attribution", "outcome": "true"}, {"task_key": "gate_checks"}]},
    {"task_key": "campaign_uplift", "sql_task": sqlf("campaign_uplift.sql"), "depends_on": dep("attribution_de", "attribution_at")},
]
json.dump({"run_name": f"dku_03_marketing {PASS}", "tasks": tasks}, open(OUT, "w"), indent=2)
print("wrote", OUT, len(tasks), "tasks")
