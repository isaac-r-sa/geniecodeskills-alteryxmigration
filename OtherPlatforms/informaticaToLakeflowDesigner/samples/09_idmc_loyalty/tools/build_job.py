#!/usr/bin/env python3
"""Lakeflow Job spec (runs/submit format) for the IDMC loyalty test. usage: build_job.py baseline|fixed <out.json>
baseline = the skill's Step 8 rules only: one task per mapping, depends_on + run_if, nothing else (no decision,
           no watermark write-back, no error paths, no notifications, no taskflow input parameter).
fixed    = the same graph plus the taskflow constructs, each with the Lakeflow mechanism used (LEARNINGS L-numbers):
           set_run_control (sql_task parameters = taskflow input p_as_of)            L-06
           m1 On Error Ignore -> downstream run_if ALL_DONE                           L-09
           publish_counts (task value = Success_Target_Rows) + condition_task > 0      L-08
           upd_watermark (SETMAXVARIABLE -> MERGE)                                    L-03
           Jump -> outcome 'false' branch to notify_skip                              L-10
           Subtaskflow stf_TIER_AND_SUMMARY flattened into m4 + m7                    L-11
           Custom error handling on m5 -> cmd_log_error (run_if AT_LEAST_ONE_FAILED)  L-09
           Wait -> fan-in depends_on on cmd_touch_done (Command -> notebook)          L-10
           Notification -> job email_notifications                                    L-10
           file-arrival trigger: NOT in runs/submit; kept in trigger (see LEARNINGS)  L-12
"""
import json, sys
MODE, OUT = sys.argv[1], sys.argv[2]
WS = "/Users/daphne.koch@databricks.com/migration_skill_tests/complex_2026_12/infa_03_idmc_loyalty/" + MODE
HELP = "/Users/daphne.koch@databricks.com/migration_skill_tests/complex_2026_12/infa_03_idmc_loyalty/helpers"
S = "daphnedemos_catalog.mig_cx_infa_03"
WH = "2070ab597ea5159d"


def nb(key, path, deps=(), run_if=None, base=None):
    t = {"task_key": key, "notebook_task": {"notebook_path": path}}
    if base:
        t["notebook_task"]["base_parameters"] = base
    if deps:
        t["depends_on"] = [d if isinstance(d, dict) else {"task_key": d} for d in deps]
    if run_if:
        t["run_if"] = run_if
    return t


def mapping(key, file, deps=(), run_if=None):
    return nb(key, f"{WS}/{file}", deps, run_if)


def sqlt(key, sqlfile, deps=(), run_if=None, params=None):
    t = {"task_key": key, "sql_task": {"file": {"path": f"{HELP}/{sqlfile}"}, "warehouse_id": WH}}
    if params:
        t["sql_task"]["parameters"] = params
    if deps:
        t["depends_on"] = [d if isinstance(d, dict) else {"task_key": d} for d in deps]
    if run_if:
        t["run_if"] = run_if
    return t


if MODE == "baseline":
    tasks = [
        mapping("m1_events", "m_LO_EVENTS_FLATTEN.designer.ipynb"),
        mapping("m2_member_masked", "m_LO_MEMBER_MASKED.designer.ipynb"),
        mapping("m6_member_scd2", "m_LO_MEMBER_SCD2.designer.ipynb"),
        mapping("m3_points_earn", "m_LO_POINTS_EARN.designer.ipynb", ["m1_events", "m2_member_masked"]),
        mapping("m4_tier_requal", "m_LO_TIER_REQUAL.designer.ipynb", ["m1_events", "m2_member_masked"]),
        mapping("m5_points_expiry", "m_LO_POINTS_EXPIRY.designer.ipynb", ["m3_points_earn"]),
        mapping("m7_member_summary", "m_LO_MEMBER_SUMMARY.designer.ipynb", ["m4_tier_requal", "m5_points_expiry"]),
    ]
    job = {"run_name": "infa_03 baseline loyalty daily", "tasks": tasks}
else:
    tasks = [
        sqlt("set_run_control", "set_run_control.sql", params={"p_as_of": "2026-12-07"}),
        mapping("m1_events", "m_LO_EVENTS_FLATTEN.designer.ipynb", ["set_run_control"]),
        nb("publish_counts", f"{HELP}/publish_counts", ["m1_events"], run_if="ALL_DONE"),
        {"task_key": "dec_events_loaded", "depends_on": [{"task_key": "publish_counts"}],
         "condition_task": {"op": "GREATER_THAN", "left": "{{tasks.publish_counts.values.success_target_rows}}", "right": "0"}},
        sqlt("upd_watermark", "upd_watermark.sql", [{"task_key": "dec_events_loaded", "outcome": "true"}]),
        mapping("m2_member_masked", "m_LO_MEMBER_MASKED.designer.ipynb", ["set_run_control"]),
        mapping("m6_member_scd2", "m_LO_MEMBER_SCD2.designer.ipynb", ["set_run_control"]),
        mapping("m3_points_earn", "m_LO_POINTS_EARN.designer.ipynb", [{"task_key": "dec_events_loaded", "outcome": "true"}, "m2_member_masked"]),
        mapping("m4_tier_requal", "m_LO_TIER_REQUAL.designer.ipynb", [{"task_key": "dec_events_loaded", "outcome": "true"}, "m2_member_masked"]),
        mapping("m5_points_expiry", "m_LO_POINTS_EXPIRY.designer.ipynb", ["m3_points_earn"]),
        mapping("m7_member_summary", "m_LO_MEMBER_SUMMARY.designer.ipynb", ["m4_tier_requal", "m5_points_expiry"]),
        sqlt("cmd_log_error", "log_error.sql", ["m5_points_expiry"], run_if="AT_LEAST_ONE_FAILED"),
        nb("notify_skip", f"{HELP}/notify_skip", [{"task_key": "dec_events_loaded", "outcome": "false"}]),
        nb("cmd_touch_done", f"{HELP}/touch_done", ["m7_member_summary", "m6_member_scd2"]),
    ]
    job = {"run_name": "infa_03 fixed loyalty daily", "tasks": tasks,
           "email_notifications": {"on_failure": ["daphne.koch@databricks.com"], "on_success": ["daphne.koch@databricks.com"]}}
json.dump(job, open(OUT, "w"), indent=2)
print("wrote", OUT, len(tasks), "tasks")
