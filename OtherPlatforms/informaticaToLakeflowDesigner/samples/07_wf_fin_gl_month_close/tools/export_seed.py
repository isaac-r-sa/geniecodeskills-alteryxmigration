#!/usr/bin/env python3
"""Writes ../data/dim_account_seed_full.csv: the seed rows plus parent_account_name and row_hash (same MD5 as the mapping).
Run once after gen_data.py (load_sources.py reads this file)."""
import csv, os, sys
H = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, H)
import expected as e
seed = e.dim_seed()
with open(os.path.join(H, "..", "data", "dim_account_seed_full.csv"), "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["account_sk", "account_code", "account_name", "parent_account_code", "parent_account_name", "account_type",
                "valid_from", "valid_to", "current_flag", "row_hash"])
    for s in seed:
        w.writerow([s["account_sk"], s["account_code"], s["account_name"], s["parent_account_code"] or "",
                    s["parent_account_name"] or "", s["account_type"], s["valid_from"], s["valid_to"], s["current_flag"], s["row_hash"]])
print("seed rows", len(seed))
