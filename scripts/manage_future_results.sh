#!/bin/sh
set -eu
project_root=$(CDPATH= cd "$(dirname "$0")/.." && pwd)
cd "$project_root"
if [ -x .work/python-env/bin/python ]; then
  python_runtime=.work/python-env/bin/python
elif [ -x .venv/bin/python ]; then
  python_runtime=.venv/bin/python
elif [ -x .work/econmetrics-publish/.work/python-env/bin/python ]; then
  python_runtime=.work/econmetrics-publish/.work/python-env/bin/python
else
  python_runtime=python3
fi
if [ "$#" -eq 0 ]; then set -- status; fi
exec "$python_runtime" model_training/prospective_outcomes.py "$@"
