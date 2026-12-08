# Databricks notebook source
# DSS "Set variables" Python step -> task value consumed by the condition task
dbutils.jobs.taskValues.set(key="build_attribution", value="true")
