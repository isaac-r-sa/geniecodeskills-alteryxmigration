#!/usr/bin/env python3
"""Round-2 job specs (runs/submit). Usage: make_job_r2.py <baseline|designer> <out.json>
baseline: r2_prep -> r2_enrich, r2_misc (attribution stays the round-1 two-file app).
designer: r2_prep -> r2_enrich; r2_misc; r2_attr run twice with base_parameters country=DE / AT (one file)."""
import json, sys
MODE, OUT = sys.argv[1], sys.argv[2]
WS = "/Users/daphne.koch@databricks.com/migration_skill_tests/complex_2026_12/dku_03_marketing"
nb = lambda n, p=None: dict({"notebook_path": f"{WS}/round2/{MODE}/{n}.designer.ipynb"}, **({"base_parameters": p} if p else {}))  # noqa
tasks = [
    {"task_key": "r2_prep", "notebook_task": nb("r2_prep")},
    {"task_key": "r2_enrich", "notebook_task": nb("r2_enrich"), "depends_on": [{"task_key": "r2_prep"}]},
    {"task_key": "r2_misc", "notebook_task": nb("r2_misc")},
    {"task_key": "r2_fold", "notebook_task": nb("r2_fold")},
]
if MODE == "designer":
    tasks += [{"task_key": "r2_attr_de", "notebook_task": nb("r2_attr", {"country": "DE"})},
              {"task_key": "r2_attr_at", "notebook_task": nb("r2_attr", {"country": "AT"})}]
json.dump({"run_name": f"dku_03 round2 {MODE}", "tasks": tasks}, open(OUT, "w"), indent=2)
print("wrote", OUT, len(tasks), "tasks")
