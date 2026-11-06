# 아파트 가격 예측 API 명세

2026-11-06 기본 `/api/v1/*` 웹 예측을 학교·버스 접근성 모델 `school-bus-residual-20261106-v1`로 시험 전환했습니다. 접근성 12개 변수를 서버에서 연결하며 미지원 단지는 409, 모델 누락은 503입니다. [현재 구조·실행·검증](SPATIAL_WEB_MODEL.md). 아래 이전 시연 기록과 구분합니다.

## 현재 기본 웹: 개발 모델 v1

기본 웹은 `/api/v1/model`·`/api/v1/apartments`·`/api/v1/predictions`와 단지별 `GET /api/v1/apartments/{apartment_id}/configurations`를 사용한다. 기존 면적 조회 `/api/v1/apartments/{apartment_id}/areas`도 호환용으로 유지한다. [리디자인 인계와 오류/화면 계약](redesign_handoff/README.md), [OpenAPI](redesign_handoff/openapi.json), [고정 예제](redesign_handoff/examples.json)를 우선 따른다. 아래 `/demo/*`는 보존한 9월 재현 경로이며 기본 화면은 호출하지 않는다. 기존 `/predict`는 구형 세 입력 모델이다. 미래 검증 상태는 인계 문서와 프로젝트 보고로 전달하고 화면에 별도 배지를 추가하지 않는다.

## 현재 웹 시연: 9월 기준 새 후보

사용자 결정으로 기본 웹은 **2026-09-30 기준 새 모델 시연**을 사용한다. `backend.web:create_web_app --factory`가 화면과 `/demo/*`를 함께 제공한다. 기존 `backend.main:app`의 `/predict`·입력 검토 API는 별도로 유지한다.

- `GET /demo/status`: 새 모델·입력 해시/환경 검증 후 로딩됐으면 200. `available`, `demo_version`, `model_version`, `mode=retrospective_demo`, `basis_date=2026-09-30`, `price_unit=만원`, `feature_bounds`, `live_price=false`, `final_evaluation_complete=false`를 반환한다. 로딩 불가 시 503이다.
- `POST /demo/predict`: `region_code`, `apartment_id`, `area`, `floor`, `built_year` 다섯 필드만 받는다. 예: `{"region_code":"43113","apartment_id":"43113-540","area":84.5,"floor":10,"built_year":2020}`. 기준일·가격·도로 코드·이력 수 입력은 받지 않는다.
- 성공 200: `predicted_price`(만원), `price_unit`, `apartment_id`, `basis_date`, `mode`, `model_version`, `demo_version`, `reference_rows`, `live_price=false`, `final_evaluation_complete=false`를 반환한다. 모델/기준일/대상이 다르면 프론트는 결과를 거절한다.
- 이력 부족·단지 충돌·신고 연도 불일치·범위 밖은 409, 잘못된 JSON/형식/추가 필드는 422, 모델 로딩/계산 실패는 503이다. 실패 응답에는 가격이 없으며 기존 세 입력 모델로 대체하지 않는다.

선택 단지의 신고 건축연도와 입력 연도를 맞추며, 면적 14.98~239.3692㎡·층수 1~49·건축연도 1981~2025 범위를 사용한다. 같은 ID 이력 3행 이상이 필요하다. 이 API의 금액을 현재 시세나 최종 평가 승인 가격으로 표시하지 않는다. [직접 확인·유지한 제한](SEPTEMBER_WEB_DEMO.md)

**프론트 리디자인은 별도 담당자가 진행한다.** 2026-11-04 변경은 백엔드의 실제 선택 자료 연결과 상태 API 추가다. 기존 가격·검색·이력·입력 검토 응답 형식은 유지했다. 리디자인 시 아래 계약을 사용하며 검토 자료 로딩과 가격 제공 가능 여부를 구분한다.

## GET /model-inputs/status

선택 자료 검토가 로딩됐으면 200, 로컬 자료 누락·binding/해시/선택 영수증 불일치로 로딩하지 못하면 503이다. `/health`는 기존 가격 모델 상태이고 이 엔드포인트는 새 자료의 비가격 검토 상태다.

```json
{
  "review_available": true,
  "binding": {
    "binding_id": "selected-input-review-20261104-v1",
    "dataset_id": "c4c07c53ae5f427e97e6d8d9a7b4fe22",
    "selection_as_of_date": "2026-11-04",
    "available_from_date": "2026-11-04",
    "source_start_month": "202401",
    "source_end_month": "202609",
    "source_month_count": 33
  },
  "input_checks_required": true,
  "candidate_price_available": false,
  "serving_approved": false
}
```

503에서는 `review_available=false`, `binding=null`이고 나머지 불리언 세 개는 위와 같다. 경로·해시·원본 행은 반환하지 않는다. `review_available=true`는 선택 자료 검토가 로딩됐다는 뜻이다. 요청별 실제 이용 조건은 `/model-inputs/check`로 확인하며 `input_checks_passed=false`와 차단 사유를 그대로 표시해야 한다. `own_trade_rows=null`을 0으로 표시하지 않는다. 새 모델 가격은 아직 비활성이다.

11월4일 선택본은 9월까지의 자료다. 당일 선택 조건은 충족했지만 필요한 10월 참조 월이 없어 실제 가격 입력 조건은 통과하지 못한다. 조회일이 선택일과 다르면 `selection_date_mismatch`가 추가될 수 있다. 상태 API가 200이라는 이유로 가격 버튼을 활성화하지 않는다. [실제 연결·검증 범위](../reports/selected_input_api_20261104/README.md)

대상은 청주시 흥덕구 아파트 매매다. 기존 기준 모델을 그대로 사용하며, 이 단계에는 단지·좌표·금리·시장 변수를 추가하지 않는다. 입력 세 개로 개별 단지의 실제 소재지를 확인하는 기능도 없다.

단지 목록과 과거 이력 수 조회는 아래 읽기 전용 API로 추가했다. 연구 후보의 단지별 가격 예측은 [별도 설계 문서](HISTORY_MODEL_API_PLAN.md)의 후속 작업이며, 현재 `/predict`에 연결하지 않았다.

준비한 새 자료의 입력 조건은 **`POST /model-inputs/check`**로 별도 검토한다. 지역·단지 ID·조회일·세 물리 입력만 받고, 자료 버전·격리 후 참조·기간·선택 기록을 검사한다. 200 검토 결과에도 차단 사유가 있을 수 있고 가격·예측구간은 반환하지 않는다. 형식 오류는 422, 검토 자료 사용 불가는 503이다. 실제 준비 자료의 선택이 미완료이면 이력 수는 `null`로 반환한다. [요청·응답·로컬 생성·검증](MODEL_INPUT_REVIEW.md)

## POST /predict

`Content-Type: application/json`으로 아래 세 숫자 필드만 전달한다.

```json
{"area":84.5,"floor":10,"built_year":2015}
```

| 필드 | 자료형·단위 | 입력 규칙 |
| --- | --- | --- |
| `area` | 숫자, ㎡ | 0보다 크고 1,000 이하. 소수 허용 |
| `floor` | 정수, 층 | 1~100 |
| `built_year` | 정수, 연도 | 1900~요청 처리 시점의 현재 연도 |

문자열 숫자, 불리언, null, 무한대·NaN, 누락·추가 필드는 거절한다. 면적에는 정수도 허용한다. HTML 입력값은 프론트에서 숫자로 변환하고 전송한다. 필드 전달 순서는 관계없으며, 서버가 모델의 `area`, `floor`, `built_year` 순서로 구성한다.

위 범위는 잘못된 단위와 비정상 입력을 막기 위한 서비스 규칙이다. 모든 허용 값에서 예측 성능이 검증됐다는 뜻은 아니다. 기존 학습·평가 자료에서 관측된 범위를 벗어나는 조건은 별도 성능 검증이 필요하다. 해당 모델의 평가는 2026년 7~8월 621건에 대한 결과다.

정상 응답은 200이며 `predicted_price` 숫자 하나를 반환한다. 단위는 만원이고, 저장 모델의 결과를 반올림하지 않는다. 성공 응답의 조건은 유한한 양수다.

### 잘못된 입력

422 예시:

```json
{"detail":{"code":"invalid_input","message":"입력 형식과 범위를 확인해주세요.","fields":["area"]}}
```

`fields`에는 확인이 필요한 알려진 입력 필드만 포함한다. JSON 전체의 문제나 추가 필드 오류에서는 빈 배열일 수 있다. 실제로 거절된 값이나 추가 필드 이름은 응답에 복사하지 않는다.

### 모델 사용 불가

모델 초기화 또는 예측 실패 시 503을 반환한다.

```json
{"detail":{"code":"model_unavailable","message":"예측 모델을 사용할 수 없습니다. 잠시 후 다시 시도해주세요."}}
```

성공 키나 예시 가격을 넣지 않는다. 예측 중 비정상 출력·오류가 발생하면 준비 상태를 해제하고 재시작 전까지 요청을 거절한다.

## GET /health

모델이 준비됐으면 200, 아니면 503이다. `status`, `model_ready`, `model_name`, `region_code`, `price_unit`, `features`를 반환한다. 로컬 경로나 모델 내부 데이터는 반환하지 않는다. 상태가 정상이어도 가격 예측 정확도를 보장하는 것은 아니다.

## 연동과 범위

- 개발 기본 허용 출처는 localhost 또는 127.0.0.1의 5173 포트다. 다른 주소는 `CORS_ALLOWED_ORIGINS`로 명시한다.
- 백엔드는 공개된 기존 모델로만 추론한다. 현재 버전은 외부 데이터 API 호출·모델 재학습·모델 업로드를 지원하지 않는다.
- React 입력 폼에서 숫자 변환·검증 후 실제 요청하며, 결과 표시·취소·15초 시간 초과·재시도를 처리한다. [프론트 안내](../frontend/README.md)
- 운영 배포·인증·요청 제한은 다음 단계에서 다룬다.
- [실행·의존성·테스트 안내](../backend/README.md)

구현 참고: [FastAPI lifespan](https://fastapi.tiangolo.com/advanced/events/), [CORS](https://fastapi.tiangolo.com/tutorial/cors/), [Pydantic 자료형](https://docs.pydantic.dev/latest/api/standard_library_types/).

## GET /apartments

검증된 공개 실거래 ID 목록에서 선택 가능한 항목만 반환한다. `q`는 단지명·검토한 별칭·법정동명 검색(최대 80자), `limit`은 1~100(기본 20), `offset`은 0 이상(기본 0)이다. 식별 정보가 미해결인 항목은 선택 결과에서 제외한다. 기존 보류 6개는 공식 건축물대장 근거로 동·주거동 그룹·단지 차수를 구분해 선택을 허용했다. 공통 별칭 검색은 복수 후보를 반환하며 ID를 자동 병합하지 않는다.

응답에는 `items`, `total`, `limit`, `offset`, `region_code`, `catalog_version`, `source_snapshot_date`, `inventory_end_exclusive`, `physical_complex_identity_verified`, `experimental_price_available`가 있다. 항목은 `apartment_id`, 원래 `name`, 검토한 `display_name`, `dong_name`, `dong_code`, `built_year`, `selection_status`, `identity_review_status`를 포함한다. 공개 지번·좌표·가격·원본 거래 행은 반환하지 않는다.

현재 목록은 **2026-10-31 스냅샷에서 2024-01~2026-06 거래에 등장한 공개 ID**다. 보류 6개 검토 후 189개 ID를 각각 선택할 수 있다. 목록 스키마는 2, `catalog_version`은 `20261102-reviewed`다. 흥덕구의 모든 현존 아파트 목록이나 물리 단지 단위의 별칭 검증 완료를 뜻하지 않는다. `physical_complex_identity_verified=false`, `experimental_price_available=false`를 명시한다.


`identity_review_status`는 `not_individually_reviewed`, `selection_group_reviewed`, `selection_group_reviewed_year_unavailable` 중 하나다. 마지막 상태인 명성 A·B동은 대장 사용승인일이 공란이다. 기재 건축연도 1988은 수정하지 않고 미확인 안내를 표시한다. 6개 선택 그룹의 검토를 나머지 183개의 개별 대장 전수 검증으로 확대 해석하지 않는다. [항목별 근거](../reports/apartment_identity_review_20261102/README.md)

## GET /apartments/{apartment_id}/history-support

필수 쿼리 `as_of_date=YYYY-MM-DD`로 해당 공개 ID의 참조 가능한 과거 거래 **행 수**를 조회한다. 지원 날짜는 **2026-05-01 이상, 2026-07-01 미만**이다. 현재 날짜·임의의 미래 날짜 조회는 지원하지 않는다.

기존 마지막 개발 검증 구간과 맞추기 위해 참조 목록을 **계약일 2026-04-01 미만**인 개발 거래로 고정했다. 그 목록에서 대상일 `D-365일 이상, D-30일 미만`인 같은 ID의 행만 센다. 5~6월에 계약된 검증 거래는 참조 목록에 추가하지 않는다. 원본 중복 행을 독립 거래로 판별한 수가 아니다.

응답의 `own_trade_rows`는 위 조건을 만족하는 행 수다. `history_status`는 0건이면 `no_recent_history`, 1~2건이면 `limited_history`, 3건 이상이면 `history_available`다. `same_complex_minimum_met`는 기존 3건 기준 충족 여부이며 정확도·서비스 적용 승인을 뜻하지 않는다.

자료 버전·참조 기간은 `catalog_version`, `source_snapshot_date`, `reference_start_inclusive`, `reference_end_exclusive`, `reference_pool_end_exclusive`로 반환한다. `mode=historical_reference_only`, `historical_reporting_availability_verified=false`, `experimental_price_available=false`, `serving_approved=false`도 포함한다. 당시 실제 신고·정정 가용성은 미확인이므로 과거에 서비스할 수 있었던 입력을 완전히 복원한 것으로 보지 않는다.

알 수 없는 ID는 404(`apartment_not_found`), 보류 ID는 409(`apartment_review_required`), 잘못되거나 지원하지 않는 날짜는 422(`invalid_input` 또는 `unsupported_reference_date`)다. 목록·참조 파일 누락, 해시·스키마 불일치는 503(`catalog_unavailable`)이다. 이 오류를 정상적인 거래 0건으로 반환하지 않는다. 파일은 서버 시작 시 검증하며 고친 뒤에는 재시작이 필요하다.

목록 기능이 준비되지 않아도 기존 모델이 정상이면 `/health`와 `/predict`는 계속 작동한다. `/health`는 기존 가격 모델의 상태만 나타낸다. 이력 조회 응답에는 **가격, 다른 단지 단가, 예측구간, 신뢰확률이 없다.** 프론트의 단지 선택·과거 이력 표시는 연결했으며, 기존 세 입력 가격 폼과 구분한다. 연구 후보의 단지별 가격은 아직 연결하지 않았다.
