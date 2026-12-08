#!/usr/bin/env python3
"""Build the Lakeflow Job spec (runs/submit format) for wf_SCM_INVENTORY_REPLENISHMENT.
Usage: build_job.py <workspace folder for Designer + ctl notebooks> <designer dir> <out job.json> [--force-guard-fail]
Flattened worklets: task key = container path joined with '__'. Decision = condition_task, branches = outcome true/false.
Failure branch = run_if AT_LEAST_ONE_FAILED. Event Raise/Wait = sql tasks plus depends_on."""
import json, sys
WS, DES, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
WH = "2070ab597ea5159d"
nb = lambda p: {"notebook_path": p}
D = lambda m: nb(f"{WS}/{DES}/{m}.designer.ipynb")
C = lambda c: nb(f"{WS}/ctl/{c}")
dep = lambda k, **kw: dict({"task_key": k}, **kw)
tasks = [
    {"task_key": "tmr_SETTLE_WAIT", "notebook_task": C("tmr_settle_wait")},
    {"task_key": "cmd_LANDING_CHECK", "depends_on": [dep("tmr_SETTLE_WAIT")], "notebook_task": C("ctl_landing_check")},
    {"task_key": "s_m_PRODUCT_DYN_CACHE", "depends_on": [dep("cmd_LANDING_CHECK")], "notebook_task": D("m_PRODUCT_DYN_CACHE")},
    {"task_key": "wklt_ASN_INGEST__s_m_ASN_XML_LOAD", "depends_on": [dep("cmd_LANDING_CHECK")], "notebook_task": D("m_ASN_XML_LOAD")},
    {"task_key": "wklt_ASN_INGEST__evt_RAISE_ASN_READY", "depends_on": [dep("wklt_ASN_INGEST__s_m_ASN_XML_LOAD")], "notebook_task": C("ctl_event_raise")},
    {"task_key": "dec_ASN_VOLUME", "depends_on": [dep("wklt_ASN_INGEST__evt_RAISE_ASN_READY")],
     "condition_task": {"op": "GREATER_THAN_OR_EQUAL", "left": "{{tasks.wklt_ASN_INGEST__s_m_ASN_XML_LOAD.values.tgt_success_rows}}", "right": "100"}},
    {"task_key": "eml_LOW_ASN_VOLUME", "depends_on": [dep("dec_ASN_VOLUME", outcome="false")], "notebook_task": C("ctl_alert_low_volume")},
    {"task_key": "evt_WAIT_ASN_READY", "depends_on": [dep("dec_ASN_VOLUME", outcome="true")], "notebook_task": C("ctl_event_wait")},
    {"task_key": "wklt_ASN_ENRICH__s_m_ASN_ENRICH", "depends_on": [dep("evt_WAIT_ASN_READY")], "notebook_task": D("m_ASN_ENRICH")},
    {"task_key": "wklt_INV_REPLEN__cmd_INV_SNAPSHOT_GUARD", "depends_on": [dep("s_m_PRODUCT_DYN_CACHE")], "notebook_task": C("ctl_inv_guard")},
    {"task_key": "wklt_INV_REPLEN__s_m_INV_SNAPSHOT_DELTA_DOS", "depends_on": [dep("wklt_INV_REPLEN__cmd_INV_SNAPSHOT_GUARD")], "notebook_task": D("m_INV_SNAPSHOT_DELTA_DOS")},
    {"task_key": "wklt_INV_REPLEN__wklt_REPLEN_CALC__wklt_KPI_RANK__s_m_STORE_REPLEN_KPI", "depends_on": [dep("wklt_INV_REPLEN__s_m_INV_SNAPSHOT_DELTA_DOS")], "notebook_task": D("m_STORE_REPLEN_KPI")},
    {"task_key": "wklt_INV_REPLEN__wklt_REPLEN_CALC__s_m_REORDER_POINT_SP", "depends_on": [dep("wklt_INV_REPLEN__wklt_REPLEN_CALC__wklt_KPI_RANK__s_m_STORE_REPLEN_KPI")], "notebook_task": D("m_REORDER_POINT_SP")},
    # one failure branch for both PowerCenter links ($cmd.PrevTaskStatus = FAILED, $s.PrevTaskStatus = FAILED):
    # one task so a guard failure alerts once (per-link tasks alerted twice, see LEARNINGS)
    {"task_key": "wklt_INV_REPLEN__eml_ALERT_INV_FAILED",
     "depends_on": [dep("wklt_INV_REPLEN__cmd_INV_SNAPSHOT_GUARD"), dep("wklt_INV_REPLEN__s_m_INV_SNAPSHOT_DELTA_DOS")],
     "run_if": "AT_LEAST_ONE_FAILED", "notebook_task": C("ctl_alert_inv_failed")},
    {"task_key": "cmd_WRITE_DONE", "depends_on": [dep("wklt_INV_REPLEN__wklt_REPLEN_CALC__s_m_REORDER_POINT_SP"), dep("wklt_ASN_ENRICH__s_m_ASN_ENRICH")],
     "run_if": "ALL_SUCCESS", "notebook_task": C("ctl_write_done")},
]
spec = {"run_name": "infa_02 wf_SCM_INVENTORY_REPLENISHMENT " + DES, "tasks": tasks}
json.dump(spec, open(OUT, "w"), indent=1)
print("wrote", OUT, len(tasks), "tasks")
