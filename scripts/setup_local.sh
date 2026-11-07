#!/bin/sh
set -eu
project_root=$(CDPATH= cd "$(dirname "$0")/.." && pwd)
cd "$project_root"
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
printf '\n패키지 설치 완료. 실제 모델 실행에는 별도로 보관한 로컬 모델·검증 자료가 필요합니다.\n'
printf '자료 복원: .venv/bin/python scripts/team_runtime.py restore-public /path/to/public-runtime.zip\n'
printf '공간 모델은 별도로 승인된 위치에 준비하세요. docs/TEAM_SETUP.md 참고.\n'
