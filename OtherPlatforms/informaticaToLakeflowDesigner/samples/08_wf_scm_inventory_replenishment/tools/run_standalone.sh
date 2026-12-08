#!/bin/bash
# Usage: run_standalone.sh <workspace designer folder> <mapping...>  -> one serverless run per Designer file, in order
CMN=~/lakeflow_migration_skills_work/complex_2026_12/common
HERE=$(cd "$(dirname "$0")/.." && pwd)
W=$1; shift
for m in "$@"; do
  python3 $CMN/run_designer.py "$W/$m.designer.ipynb" > /tmp/infa02_$m.log 2>&1
  rid=$(python3 - "$m" <<'PY'
import json, subprocess, sys
name = "cx " + sys.argv[1] + ".designer.ipynb"
runs = json.loads(subprocess.run(["databricks", "jobs", "list-runs", "--limit", "15", "-p", "fevm-daphnedemos", "-o", "json"], capture_output=True, text=True).stdout)
for r in runs:
    if r.get("run_name") == name:
        print(r["run_id"], r.get("state", {}).get("result_state")); break
PY
)
  echo "$m | $rid"
  if echo "$rid" | grep -q FAILED; then
    python3 "$HERE/tools/show_run.py" "$(echo $rid | cut -d' ' -f1)" | grep -E "ERROR" | head -1 | cut -c1-400
  fi
done
