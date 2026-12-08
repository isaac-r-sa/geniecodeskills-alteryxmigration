#!/bin/bash
# usage: build_all.sh baseline|fixed   -> specs, notebooks (generator: tools/skill_v2 for baseline, tools/fixed_gen for fixed), import, job.json
set -e
MODE=$1; HERE=$(cd "$(dirname "$0")" && pwd); ROOT=$(dirname "$HERE"); DIR=$ROOT/$MODE; [ "$MODE" = "fixed" ] && DIR=$ROOT/designer
GEN=$HERE/skill_v2; [ "$MODE" = "fixed" ] && GEN=$HERE/fixed_gen
WS=/Users/daphne.koch@databricks.com/migration_skill_tests/complex_2026_12/infa_03_idmc_loyalty/$MODE
mkdir -p $DIR && python3 $HERE/build_specs.py $MODE $DIR >/dev/null
cd $DIR && for f in *.spec.json; do n=${f%.spec.json}; python3 $GEN/designer_gen.py $f $n.designer.ipynb >/dev/null; done
databricks workspace mkdirs $WS -p fevm-daphnedemos
for f in *.designer.ipynb; do databricks workspace import $WS/$f --file $f --format AUTO --overwrite -p fevm-daphnedemos; done
python3 $HERE/build_job.py $MODE $DIR/job.json
echo "built $MODE -> $DIR ($(ls *.designer.ipynb | wc -l) notebooks)"
