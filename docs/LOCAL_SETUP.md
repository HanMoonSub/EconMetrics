# EconMetrics 프로젝트 폴더에서 실행

**새 팀원 PC / Windows:** 최신 명령은 [팀원 설치 안내](TEAM_SETUP.md)를 우선합니다. 2026-11-07 이후 모델·CSV·실행 자료는 비공개 저장소의 Git/Git LFS로 함께 받습니다. Python 3.13.6 설치와 각 PC의 패키지·빌드는 필요합니다. 아래 내용은 Git 제외 자료를 별도 복원하던 이전 Mac 준비 기록입니다.

VS Code에서 실제 `EconMetrics` 프로젝트 최상위 폴더를 엽니다. 최상위에는 `backend`, `frontend`, `model_training`, `scripts`가 있습니다. 폴더를 열었다는 것만으로 서버가 켜지지는 않으며, 해당 폴더의 터미널에서 실행 명령을 사용합니다.

## 이 Mac에 준비한 EconMetrics

바탕화면 `EconMetrics`에 현재 코드와 별도의 `.venv`, `frontend/node_modules`, 필요한 로컬 모델·공개 자료의 검증 묶음을 준비합니다. 이전 작업 폴더를 참조하는 링크를 사용하지 않습니다. 실제 위치는 사용자에게 별도 텍스트로 안내하며 저장소 문서에 개인 절대 경로를 기록하지 않습니다.

작동 확인: 프로젝트 최상위에서 `./scripts/run_demo.sh`, 브라우저 **http://127.0.0.1:8012/**.

프론트 수정: 첫 터미널에서 `ECONMETRICS_PORT=8000 ./scripts/run_demo.sh`, 두 번째 터미널에서 `cd frontend` 후 `npm run dev`, 브라우저 **http://127.0.0.1:5173/**. 개발 서버는 `/api`를 8000 백엔드로 전달합니다.

## 다른 clone의 최초 설치

이 모델을 저장한 Python 버전은 **3.13.6**입니다. 현재 모델 로더는 학습 환경의 Python·scikit-learn·NumPy·pandas·joblib 버전을 확인하므로 다른 환경을 임의로 호환 처리하지 않습니다. Node 버전 조건은 `frontend/package.json`을 따릅니다.

```sh
./scripts/setup_local.sh
```

이 명령은 현재 프로젝트의 `.venv`에 백엔드 패키지, `frontend/node_modules`에 프론트 패키지를 설치합니다. `requests`는 현재 모델의 자료 검증 모듈이 사용하는 의존성입니다. 단순 패키지 설치가 모델·자료 복원이나 성능 평가를 의미하지는 않습니다.

모델 가중치, `.work`의 스냅샷·검토 기록·입력 묶음은 Git에서 제외돼 있으므로 실제 모델을 쓰는 다른 clone에는 신뢰한 기존 로컬 산출물을 별도로 복원해야 합니다. 전체 개인 작업 폴더나 제한 좌표를 복사하지 않고 현재 계약에 필요한 파일만 복사·해시 검증합니다. 인증키·개인 환경 파일은 복사하거나 저장소에 올리지 않습니다.

`reports/building_review_20261027/trade_register_review.csv`의 고정 입력 해시는 CRLF 줄바꿈으로 기록됐습니다. `.gitattributes`는 이 한 파일의 checkout 줄바꿈을 고정해 새 clone에서도 기존 모델 검증을 재현합니다. 원래 평가 계획이나 파일 내용의 논리값은 변경하지 않습니다.

[리디자인 담당자의 모델 없는 개발](redesign_handoff/README.md)
