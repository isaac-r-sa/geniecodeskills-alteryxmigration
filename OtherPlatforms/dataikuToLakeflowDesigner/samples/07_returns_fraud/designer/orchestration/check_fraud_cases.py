# Databricks notebook source
# DSS scenario step "check_fraud_cases": recordCount minValue 50 (WARNING), valueRange fraud_score max 10 (ERROR)
from pyspark.sql import functions as F

FQ = "daphnedemos_catalog.mig_cx_dku_02"
df = spark.table(f"{FQ}.fraud_cases")
n = df.count()
mx = df.agg(F.max("fraud_score")).first()[0]
if mx is not None and float(mx) > 10:
    raise Exception(f"ERROR check fraud_score: max {mx} > 10")
outcome = "WARNING" if n < 50 else "SUCCESS"
dbutils.jobs.taskValues.set(key="check_outcome", value=outcome)
print(f"fraud_cases rows={n} max_score={mx} outcome={outcome}")
