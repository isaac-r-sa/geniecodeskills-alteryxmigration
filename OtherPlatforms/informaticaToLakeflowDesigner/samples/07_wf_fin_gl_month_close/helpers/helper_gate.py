# Assignment task asg_SET_ERR_RATIO + the operands of Decision dec_DQ_GATE.
# $s_m_FIN_STAGE_JOURNAL.TgtFailedRows: DB write rejects of the stage session (Delta writes: 0 here).
# $$ERR_RATIO: routed-to-error rows / (staged + routed-to-error), measured on this run's tables.
S = "daphnedemos_catalog.mig_cx_infa_01"
stg = spark.table(f"{S}.stg_gl_journal_line").count()
err = spark.table(f"{S}.err_gl_journal_line").count()
ratio = (err / (stg + err)) if (stg + err) else 0.0
failed = 0
gate = (failed == 0) and (ratio < 0.02)
dbutils.jobs.taskValues.set("err_ratio", str(round(ratio, 6)))
dbutils.jobs.taskValues.set("failed_rows", str(failed))
dbutils.jobs.taskValues.set("gate_ok", "true" if gate else "false")
print(f"stg={stg} err={err} ratio={ratio:.6f} failed={failed} gate_ok={gate}")
