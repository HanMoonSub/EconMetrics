#!/bin/sh
set -eu
project_root=$(CDPATH= cd "$(dirname "$0")/.." && pwd)
cd "$project_root"
git lfs version >/dev/null || { printf 'Install Git LFS first: https://git-lfs.com/\n' >&2; exit 1; }
git lfs install --local --skip-repo
git config core.hooksPath .githooks
git lfs pull
python_runtime=${ECONMETRICS_PYTHON:-python3}
version=$("$python_runtime" -c 'import platform; print(platform.python_version())')
if [ "$version" != '3.13.6' ]; then
  printf '현재 모델에는 Python 3.13.6이 필요합니다 (선택된 버전: %s).\n' "$version" >&2
  printf 'ECONMETRICS_PYTHON에 3.13.6 실행 경로를 지정하세요. docs/TEAM_SETUP.md 참고.\n' >&2
  exit 1
fi
if [ -x .venv/bin/python ]; then
  existing_version=$(.venv/bin/python -c 'import platform; print(platform.python_version())')
  if [ "$existing_version" != '3.13.6' ]; then
    printf '기존 .venv가 다른 Python을 사용합니다. 별도로 보관하거나 이름을 바꾼 뒤 재시도하세요.\n' >&2
    exit 1
  fi
fi
"$python_runtime" -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
npm --prefix frontend ci
npm --prefix frontend run build
printf '\n설치 완료. 모델·자료는 Git/Git LFS에서 같은 버전으로 받습니다.\n'
printf './scripts/run_demo.sh로 실행하세요. docs/TEAM_SETUP.md 참고.\n'
