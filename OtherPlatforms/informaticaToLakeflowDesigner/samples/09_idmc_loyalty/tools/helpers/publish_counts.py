# Decision helper (CDI: $mt_load_events.output.Success_Target_Rows). Publishes the number of rows the events load
# added (txn_ts after the watermark that was in force before this run) as a task value for the condition_task.
from pyspark.sql import functions as F
S = "daphnedemos_catalog.mig_cx_infa_03"
wm = spark.table(f"{S}.lo_watermark").filter("process_name = 'LO_EVENTS_FLATTEN'").collect()[0]["last_run_ts"]
n = spark.table(f"{S}.lo_stg_txn_line").filter(F.col("txn_ts") > F.lit(wm)).count()
dbutils.jobs.taskValues.set(key="success_target_rows", value=int(n))
print("Success_Target_Rows =", n, "watermark in force =", wm)
