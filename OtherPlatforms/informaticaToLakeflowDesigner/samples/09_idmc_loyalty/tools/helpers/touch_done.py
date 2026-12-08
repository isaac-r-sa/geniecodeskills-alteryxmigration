# CDI Command Task: touch <landing>/done/LO_DAILY.done  -> Lakeflow: notebook writing the done marker to the volume.
dbutils.fs.put("/Volumes/daphnedemos_catalog/mig_cx_infa_03/raw/done/LO_DAILY.done", "ok", True)
print("done marker written")
