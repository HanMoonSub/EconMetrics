#!/bin/sh
set -eu
project_root=$(CDPATH= cd "$(dirname "$0")/.." && pwd)
cd "$project_root"
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
npm --prefix frontend ci
printf '\n패키지 설치 완료. 실제 모델 실행에는 별도로 보관한 로컬 모델·검증 자료가 필요합니다.\n'
printf '준비된 로컬 자료가 있으면 ./scripts/run_demo.sh로 실행하세요.\n'
