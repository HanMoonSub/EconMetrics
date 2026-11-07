#!/bin/sh
set -eu
project_root=$(CDPATH= cd "$(dirname "$0")/.." && pwd)
cd "$project_root"
if [ -n "${ECONMETRICS_PYTHON:-}" ]; then
  python_runtime="$ECONMETRICS_PYTHON"
elif [ -x .work/python-env/bin/python ]; then
  python_runtime=.work/python-env/bin/python
elif [ -x .venv/bin/python ]; then
  python_runtime=.venv/bin/python
elif [ -x .work/econmetrics-publish/.work/python-env/bin/python ]; then
  python_runtime=.work/econmetrics-publish/.work/python-env/bin/python
else
  python_runtime=python3
fi
VITE_API_BASE_URL= npm --prefix frontend run build
"$python_runtime" scripts/team_runtime.py check --repair-line-endings --load-model
exec "$python_runtime" -m uvicorn backend.web:create_web_app --factory --host 127.0.0.1 --port "${ECONMETRICS_PORT:-8012}"
