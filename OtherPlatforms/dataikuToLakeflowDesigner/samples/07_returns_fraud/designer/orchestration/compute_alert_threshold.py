# Databricks notebook source
# DSS python step "compute_alert_threshold": 90th percentile of fraud_score -> scenario variable (here: task value)
import math

FQ = "daphnedemos_catalog.mig_cx_dku_02"
vals = sorted(float(r[0]) for r in spark.table(f"{FQ}.fraud_cases").select("fraud_score").collect() if r[0] is not None)
thr = vals[min(len(vals) - 1, math.ceil(0.9 * len(vals)) - 1)] if vals else 0.0
dbutils.jobs.taskValues.set(key="alert_threshold", value=str(thr))
print("alert_threshold", thr)
