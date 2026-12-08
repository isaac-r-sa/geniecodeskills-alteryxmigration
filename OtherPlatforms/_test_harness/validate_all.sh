#!/bin/bash
# Re-validate every expected CSV of every test schema with the 2026-12 validator.
cd "$(dirname "$0")"
for s in mig_cx_infa_01 mig_cx_infa_02 mig_cx_infa_03 mig_cx_dku_01 mig_cx_dku_02 mig_cx_dku_03; do
  tabs=$(databricks fs ls dbfs:/Volumes/daphnedemos_catalog/$s/raw/expected/ -p fevm-daphnedemos 2>/dev/null | grep '\.csv$' | sed 's/\.csv$//' | tr '\n' ' ')
  echo "=== $s: $tabs"
  MIG_SCHEMA=daphnedemos_catalog.$s python3 validate.py $tabs 2>&1 | grep -E "PASS|FAIL|COLUMNS|ERROR" | grep -v "^---"
done
