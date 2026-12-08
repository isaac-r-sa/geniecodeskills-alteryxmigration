#!/usr/bin/env python3
"""Step 1 of the run: upload data + expected files to the Volume, then (re)create the source tables.
Usage: load_sources.py            (re-creates src_* and dim_account from the seed; run before EVERY job run)"""
import os, subprocess, sys
H = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.expanduser("~"), "lakeflow_migration_skills_work/complex_2026_12/common"))
from run_sql import run
P = "fevm-daphnedemos"; S = "daphnedemos_catalog.mig_cx_infa_01"; V = "dbfs:/Volumes/daphnedemos_catalog/mig_cx_infa_01/raw"
DATA = os.path.join(H, "..", "data"); EXP = os.path.join(H, "..", "expected")
UP = os.environ.get("SKIP_UPLOAD") is None
if UP:
    for f in os.listdir(DATA):
        if f.endswith((".csv", ".txt")):
            subprocess.run(["databricks", "fs", "cp", os.path.join(DATA, f), f"{V}/src/{f}", "--overwrite", "-p", P], check=True, capture_output=True)
    for f in os.listdir(EXP):
        if f.endswith(".csv"):
            subprocess.run(["databricks", "fs", "cp", os.path.join(EXP, f), f"{V}/expected/{f}", "--overwrite", "-p", P], check=True, capture_output=True)
    print("uploaded data + expected")
R = f"/Volumes/daphnedemos_catalog/mig_cx_infa_01/raw/src"
run(f"CREATE OR REPLACE TABLE {S}.src_coa_snapshot AS SELECT * FROM read_files('{R}/src_coa_snapshot.csv', format=>'csv', header=>true, inferSchema=>false)", show=False)
run(f"CREATE OR REPLACE TABLE {S}.src_fx_rates AS SELECT CAST(rate_date AS DATE) AS rate_date, currency, CAST(rate_to_eur AS DECIMAL(12,4)) AS rate_to_eur FROM read_files('{R}/src_fx_rates.csv', format=>'csv', header=>true, inferSchema=>false)", show=False)
run(f"CREATE OR REPLACE TABLE {S}.dim_company AS SELECT * FROM read_files('{R}/dim_company.csv', format=>'csv', header=>true, inferSchema=>false)", show=False)
run(f"""CREATE OR REPLACE TABLE {S}.src_budget AS SELECT budget_version, CAST(fiscal_year AS INT) AS fiscal_year, company_code, account_code, cost_center,
  {', '.join(f'CAST(amt_p{p:02d} AS DECIMAL(15,2)) AS amt_p{p:02d}' for p in range(1, 13))}
  FROM read_files('{R}/src_budget.csv', format=>'csv', header=>true, inferSchema=>false)""", show=False)
run(f"CREATE OR REPLACE TABLE {S}.src_interco_manual AS SELECT adj_doc_no, company_code, counterparty_code, CAST(adj_date AS DATE) AS adj_date, CAST(amount_eur AS DECIMAL(15,2)) AS amount_eur, adj_text FROM read_files('{R}/src_interco_manual.csv', format=>'csv', header=>true, inferSchema=>false)", show=False)
run(f"CREATE OR REPLACE TABLE {S}.dim_account_seed AS SELECT CAST(account_sk AS INT) AS account_sk, account_code, account_name, parent_account_code, parent_account_name, account_type, CAST(valid_from AS DATE) AS valid_from, CAST(valid_to AS DATE) AS valid_to, current_flag, row_hash FROM read_files('{R}/dim_account_seed_full.csv', format=>'csv', header=>true, inferSchema=>false)", show=False)
run(f"CREATE OR REPLACE TABLE {S}.dim_account AS SELECT * FROM {S}.dim_account_seed", show=False)
print("source tables loaded; dim_account reset to the seed")
