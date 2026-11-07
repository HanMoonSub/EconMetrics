# EconMetrics 예측 API

팀원 PC 최초 실행은 [팀원 설치 안내](../docs/TEAM_SETUP.md)를 우선합니다. Windows는 **Python 3.13.6 / 3.13.17**과 `scripts/setup_windows.ps1` / `scripts/run_windows.ps1`을 사용합니다. 이미 설치한 3.13.17을 제거할 필요는 없습니다. macOS의 기존 3.13.6 지원과 모델·실행 자료의 Git/Git LFS 동기화는 유지합니다.

2026-11-06 기본 `/api/v1/*` 웹 예측을 학교·버스 접근성 모델 `school-bus-residual-20261106-v1`로 시험 전환했습니다. 접근성 12개 변수를 서버에서 연결하며 미지원 단지는 409, 모델 누락은 503입니다. [현재 구조·실행·검증](../docs/SPATIAL_WEB_MODEL.md). 아래 이전 시연 기록과 구분합니다.

## 현재 기본 웹의 개발 모델 연결

`./scripts/run_demo.sh`의 기본 웹은 새 `/api/v1/*`를 사용한다. [리디자인 API 인계](../docs/redesign_handoff/README.md)를 우선 읽는다. 9월 재현 `/demo/*`와 기존 세 입력 `/predict`는 호환용으로 보존한다. 모델·자료가 없으면 503이며 이전 모델로 대체하지 않는다.

## 단지별 면적·층수 선택

`GET /api/v1/apartments/{apartment_id}/configurations`는 검토된 예측 참조 자료의 실제 관측 조합을 전용면적별 층 목록으로 반환합니다. 조회일 이전 365일·2026-10-01 미만의 기존 참조 범위와 신고 건축연도를 적용합니다. `complete_inventory=false`이며 전체 세대·동호 대장을 뜻하지 않습니다. 소수 면적을 반올림하거나 1~최고층 사이를 보간하지 않습니다. `POST /api/v1/predictions`도 목록에 없는 조합은 모델 호출 전에 `409 unobserved_configuration`으로 거절합니다. 상세 스키마와 고정 예제 API도 [리디자인 인계](../docs/redesign_handoff/README.md)에 반영했습니다.

## 9월 기준 새 모델 웹 시연

사용자 선택에 따라 2026년9월30일로 고정한 오프라인 시연을 추가했습니다. 저장된 reviewed 후보의 해시·입력 버전을 확인하고, 선택 단지와 물리 입력으로 계산합니다. 현재 시세 API의 가용일 검사를 변경하거나 최종 평가를 완료한 것으로 표시하지 않습니다.

프로젝트 루트에서 `./scripts/run_demo.sh`를 실행하면 화면과 API를 http://127.0.0.1:8012/ 한 주소에서 제공합니다. 직접 실행은 `.work/python-env/bin/python -m uvicorn backend.web:create_web_app --factory --host 127.0.0.1 --port 8012`입니다. `backend.main:app`에는 예전 API만 있고 새 시연은 `backend.web`에서 등록합니다.

`GET /demo/status`, `POST /demo/predict`는 9월 기준 시연 전용입니다. 이력 부족·식별 충돌은 409, 잘못된 입력은 422, 모델 로딩/계산 실패는 503으로 금액 없이 안내합니다. 상세 화면 확인은 사용자가 직접 진행하기로 했습니다. [시연/추후 지시 인계](../docs/SEPTEMBER_WEB_DEMO.md)

2026-11-04부터 기본 입력 검토는 `input_review_binding_20261104.json`에 고정한 실제 선택 자료를 사용한다. manifest·검토 inventory·선택 영수증의 해시와 날짜를 검사한 뒤 로딩하며, 로컬 `.work/` 자료가 없거나 다르면 `/model-inputs/status`와 `/model-inputs/check`는 503이다. 기존 세 입력 가격 모델은 별도로 작동한다. 선택 없는 옛 묶음으로 자동 대체하지 않는다.

`GET /model-inputs/status`에서 자료 선택일·원천 월 범위·버전을 확인할 수 있다. 상태 200은 검토 자료가 로딩됐다는 의미이며 새 후보의 가격 제공 승인이 아니다. 11월4일 자료는 9월까지여서 필요한 10월 참조 조건을 충족하지 못한다. 기존 `/model-inputs/check` 응답 형식은 유지했다. 프론트 리디자인은 별도 담당자가 진행하며 [API 명세](../docs/API_SPEC.md)를 인계 기준으로 사용한다.

실제 서버 연결 확인은 `.work/python-env/bin/python -m backend.smoke_check --base-url http://127.0.0.1:8011`로 실행한다. 테스트 43개·기존 예측 621건 재현·189개 ID의 실제 HTTP 검증을 완료했다. [실행 근거와 한계](../reports/selected_input_api_20261104/README.md)

기존 `model.pkl`을 불러와 청주시 흥덕구 아파트의 예상 매매금액을 반환한다. 모델을 새로 학습하거나 공공 API·제한된 좌표 자료를 조회하지 않는다. 현재 모델 입력은 전용면적·층·건축년도 세 개다.

공개 단지 목록 `/apartments`와 과거 이력 수 `/apartments/{apartment_id}/history-support`도 제공한다. 고정한 2026년 5~6월 날짜의 참조 자료 확인용이며, 현재 시점 조회나 연구 후보 가격은 반환하지 않는다. 목록·참조 자료는 시작 시 해시와 스키마를 검사한다. [지원 날짜·오류·응답 규칙](../docs/API_SPEC.md)

## 준비와 실행

기본 API 패키지의 최소 요구와 현재 모델의 검증된 실행 버전은 구분한다. 학습 기록은 **Python 3.13.6**으로 보존하며 Windows **3.13.17** 추론을 별도 호환 경로로 지원한다. 지원 목록은 `backend/python_support.json`이고 패키지 버전은 계속 고정한다. 모든 명령은 **저장소 최상위 폴더**에서 실행한다.

```bash
python3 -m venv .venv
```

macOS/Linux에서는 다음과 같이 활성화한다.

```bash
source .venv/bin/activate
```

Windows PowerShell에서는 `.venv\Scripts\Activate.ps1`로 활성화한다. 활성화 후:

```bash
python -m pip install -r backend/requirements.txt
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload --no-access-log
```

- 상태 확인: `http://127.0.0.1:8000/health`
- 직접 요청해볼 수 있는 API 문서: `http://127.0.0.1:8000/docs`
- 요청·응답 규칙: [API 명세](../docs/API_SPEC.md)

공공데이터 인증키는 필요하지 않다. 모델·메타데이터는 실행 위치와 관계없이 이 모듈 옆의 파일을 읽는다. 검증된 로컬 모델 파일만 사용하며, 외부에서 받은 pickle을 이 위치에 넣지 않는다.

## 요청 예시

```bash
curl -X POST http://127.0.0.1:8000/predict \
  -H 'Content-Type: application/json' \
  -d '{"area":84.5,"floor":10,"built_year":2015}'
```

응답의 `predicted_price`는 **만원** 단위의 숫자다. 서비스는 원래 모델 값을 반올림하지 않고 반환한다. 원 단위 표시나 한국어 금액 표시는 프론트에서 처리한다. 실제 거래를 보장하는 감정가격이나 미래 가격 상승 예측값으로 해석하지 않는다.

## 프론트 연결

`frontend/src/api/predict.js`는 기본적으로 `http://localhost:8000`에 요청하며 이 API의 형식과 호환된다. 프론트 입력 폼의 제출 이벤트에서 `predictPrice` 함수를 호출하며 로딩·성공·실패·재시도 화면을 연결했다. [실행 안내](../frontend/README.md)를 참고한다.

개발 기본 CORS 허용 주소는 `http://localhost:5173`, `http://127.0.0.1:5173`이다. Vite가 다른 포트에서 실행되면 실제 주소를 명시해 서버를 다시 시작한다.

```bash
export CORS_ALLOWED_ORIGINS='http://localhost:5174,http://127.0.0.1:5174'
```

환경변수를 설정하지 않으면 기본 주소를 사용하고, 직접 설정하면 목록 전체를 대체한다. `*`, 경로·쿼리·인증정보가 들어간 주소는 허용하지 않는다. CORS는 브라우저의 응답 접근 정책이며 사용자 인증 기능은 아니다. `.env`를 자동으로 읽지는 않는다.

## 검증

```bash
python -m pip install -r backend/requirements-dev.txt
python -m unittest discover -s backend/tests -p 'test_*.py' -v
```

API 테스트 18개에는 저장된 평가 표본 **621건 전체**의 예측값 비교와 189개 선택 가능 ID·지원 날짜 61일의 **11,529개 참조 행 수 대조**가 포함된다. 입력 키 순서가 달라도 모델 입력 열 순서는 고정한다. 잘못된 가격 입력은 422, 모델을 사용할 수 없으면 503으로 반환한다. 에러 응답에 거절된 입력값·로컬 파일 경로·예외 원문을 싣지 않는다.

모델은 시작 시 한 번 로드하고 메타데이터·학습 라이브러리 버전·입력 열을 검사한다. 모델 누락·손상이나 예측 실패 시 `/health`도 503을 반환하며, 파일을 고친 뒤 서버를 다시 시작해야 한다. 예시 가격으로 대체하지 않는다. 요청마다 CPU 전체를 중첩 사용하지 않도록 추론의 `n_jobs`만 1로 설정하며 학습된 트리와 저장 파일은 바꾸지 않는다.

[실제 검증 결과](../reports/prediction_api_20261031/README.md)

2026-11-02 보류 6개 검토 후 서버 기본 목록은 `apartment_catalog_reviewed_20261102.json`과 새 검토 명세를 사용합니다. 공통 이름 검색은 동·단지별 후보를 모두 반환합니다. 원래 거래 ID와 이력은 합치지 않았고, 명성 A·B동의 승인연도 미확인 상태도 보존합니다. [검토 결과](../reports/apartment_identity_review_20261102/README.md)
# 준비 자료의 입력 검토

`POST /model-inputs/check`는 별도로 준비한 로컬 자료의 버전·단지·조회일·참조 조건을 검사한다. 가격을 반환하지 않는다. 로컬 검토 결과가 없거나 해시가 다르면 이 기능만 503이며 기존 가격 API는 독립적으로 동작한다. 자료 생성·요청 규격·검증은 [모델 입력 검토](../docs/MODEL_INPUT_REVIEW.md)를 따른다. 새 후보의 가격 모델 연결·운영 승인은 후속 작업이다.
