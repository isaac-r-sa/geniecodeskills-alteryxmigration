#!/usr/bin/env python3
"""Writes the two Lakeflow Job specs (runs/submit format) for wf_FIN_GL_MONTH_CLOSE and wf_FIN_GL_REOPEN.
Usage: build_job.py <workspace folder with designer/ and helpers/> <out_dir>"""
import json, os, sys
W, OUT = sys.argv[1].rstrip("/"), sys.argv[2]
WM = sys.argv[3] if len(sys.argv) > 3 else "2026-10-31"   # $$LAST_EXTRACT_DATE job parameter (overrides the parameter file)
os.makedirs(OUT, exist_ok=True)
nb = lambda p, params=None: {"notebook_path": p, **({"base_parameters": params} if params else {})}
H = lambda n, params: {"notebook_task": nb(f"{W}/helpers/{n}", params)}
D = lambda n: {"notebook_task": nb(f"{W}/designer/{n}")}
ON = lambda *keys: [{"task_key": k} for k in keys]
OUTCOME = lambda k, o: [{"task_key": k, "outcome": o}]
V = "/Volumes/daphnedemos_catalog/mig_cx_infa_01/raw/indicators"

close = {"run_name": "xtest infa_01 wf_FIN_GL_MONTH_CLOSE", "tasks": [
    {"task_key": "evt_WAIT_JOURNAL_READY", **H("helper_wait", {"path": f"{V}/journal_ready.flag", "timeout": "60", "mode": "event"})},
    {"task_key": "s_m_FIN_STAGE_JOURNAL", "depends_on": ON("evt_WAIT_JOURNAL_READY"),
     "notebook_task": nb(f"{W}/designer/m_FIN_STAGE_JOURNAL.designer.ipynb", {"last_extract_date": WM})},
    {"task_key": "tmr_WAIT_CUTOFF", "depends_on": ON("s_m_FIN_STAGE_JOURNAL"), **H("helper_wait", {"timeout": "5", "mode": "timer"})},
    {"task_key": "asg_SET_ERR_RATIO", "depends_on": ON("s_m_FIN_STAGE_JOURNAL"), **H("helper_gate", None)},
    {"task_key": "wklt_DIMS__wklt_COA__s_m_FIN_DIM_ACCOUNT_SCD2", "depends_on": ON("tmr_WAIT_CUTOFF"), **D("m_FIN_DIM_ACCOUNT_SCD2.designer.ipynb")},
    {"task_key": "dec_DQ_GATE", "depends_on": ON("asg_SET_ERR_RATIO", "wklt_DIMS__wklt_COA__s_m_FIN_DIM_ACCOUNT_SCD2"),
     "condition_task": {"op": "EQUAL_TO", "left": "{{tasks.asg_SET_ERR_RATIO.values.gate_ok}}", "right": "true"}},
    {"task_key": "wklt_FACTS__s_m_FIN_FACT_GL_BALANCE", "depends_on": OUTCOME("dec_DQ_GATE", "true"), **D("m_FIN_FACT_GL_BALANCE.designer.ipynb")},
    {"task_key": "wklt_FACTS__s_m_FIN_INTERCO_ELIM", "depends_on": OUTCOME("dec_DQ_GATE", "true"), **D("m_FIN_INTERCO_ELIM.designer.ipynb")},
    {"task_key": "s_m_FIN_TB_VARIANCE", "depends_on": ON("wklt_FACTS__s_m_FIN_FACT_GL_BALANCE", "wklt_FACTS__s_m_FIN_INTERCO_ELIM"), **D("m_FIN_TB_VARIANCE.designer.ipynb")},
    {"task_key": "cmd_TOUCH_CLOSE_DONE", "depends_on": ON("s_m_FIN_TB_VARIANCE"),
     **H("helper_flag", {"path": f"{V}/fin_month_close.done", "message": "month close done"})},
    {"task_key": "eml_DQ_FAILED", "depends_on": OUTCOME("dec_DQ_GATE", "false"), **H("helper_flag", {"notify": "1", "message": "GL close DQ gate FALSE"})},
    {"task_key": "cmd_HOLD_FLAG", "depends_on": ON("eml_DQ_FAILED"), **H("helper_flag", {"path": f"{V}/close_hold.flag", "message": "hold"})},
]}
reopen = {"run_name": "xtest infa_01 wf_FIN_GL_REOPEN", "tasks": [
    {"task_key": "evt_WAIT_MONTH_CLOSED", **H("helper_wait", {"path": f"{V}/fin_month_close.done", "timeout": "60", "mode": "event"})},
    {"task_key": "s_m_FIN_FACT_GL_BALANCE", "depends_on": ON("evt_WAIT_MONTH_CLOSED"), **D("m_FIN_FACT_GL_BALANCE.designer.ipynb")},
    {"task_key": "tmr_SETTLE", "depends_on": ON("s_m_FIN_FACT_GL_BALANCE"), **H("helper_wait", {"timeout": "5", "mode": "timer"})},
    {"task_key": "cmd_TOUCH_REOPEN_DONE", "depends_on": ON("tmr_SETTLE"), **H("helper_flag", {"path": f"{V}/fin_reopen.done", "message": "reopen done"})},
]}
for n, s in [("job_close.json", close), ("job_reopen.json", reopen)]:
    json.dump(s, open(os.path.join(OUT, n), "w"), indent=1)
    print("wrote", os.path.join(OUT, n), len(s["tasks"]), "tasks")
