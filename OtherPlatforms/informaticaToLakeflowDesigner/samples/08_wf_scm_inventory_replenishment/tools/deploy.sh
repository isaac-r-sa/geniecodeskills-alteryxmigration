#!/bin/bash
# Usage: deploy.sh <local designer dir> <workspace root folder>   (imports Designer files and control notebooks)
set -e
DIR=$1; WS=$2; P=fevm-daphnedemos; HERE=$(cd "$(dirname "$0")/.." && pwd)
databricks workspace mkdirs "$WS/designer" -p $P
databricks workspace mkdirs "$WS/ctl" -p $P
for f in "$DIR"/*.designer.ipynb; do
  n=$(basename "$f")
  databricks workspace import "$WS/designer/$n" --file "$f" --format AUTO --overwrite -p $P >/dev/null
done
for f in "$HERE"/tools/ctl/*.sql; do
  n=$(basename "$f" .sql)
  databricks workspace import "$WS/ctl/$n" --file "$f" --format SOURCE --language SQL --overwrite -p $P >/dev/null
done
databricks workspace import "$WS/ctl/tmr_settle_wait" --file "$HERE/tools/ctl/tmr_settle_wait.py" --format SOURCE --language PYTHON --overwrite -p $P >/dev/null
echo "deployed $(ls "$DIR"/*.designer.ipynb | wc -l) designer files and control notebooks to $WS"
