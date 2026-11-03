# EconMetrics

**공공 실거래 데이터로 추정하는 청주시 흥덕구 아파트 매매가격**

EconMetrics는 전용면적, 층, 건축년도를 입력하면 예상 매매가격을 제공하는 머신러닝 기반 웹 서비스입니다. 국토교통부의 아파트 매매 실거래 데이터를 활용하며, 데이터 수집과 분석부터 회귀모델 학습, API 서빙, 웹 화면까지 하나의 흐름으로 연결합니다.

## 현재 진행 상황

- 실거래 데이터 4,666건을 정제하고, 면적·층·건축년도를 입력하는 랜덤 포레스트 v1의 학습·평가와 모델 저장을 완료했습니다.
- K-APT 단지 기본정보 156개를 수집했습니다. 자동 연결 122개에 주소 충돌 검토를 통과한 14개를 추가해, 기존 실거래 단지 식별값 178개 중 136개를 연결했습니다. 거래 기준으로는 **4,358 / 4,666건(93.4%)**입니다.
- 충돌 19개를 검토해 단지 정체성을 대조한 14개를 반영하고, 관리 범위·동별 주소가 불명확한 5개는 보류했습니다. 기존 미연결 37개도 유지합니다. **93.4%는 데이터 연결률이며 예측 정확도가 아닙니다.** 검토는 공적 원장 확정이나 모든 특성의 검증을 뜻하지 않습니다.
- 보류 5개의 68건을 건축HUB 대장과 추가 대조했습니다. 63건은 주거동 그룹을 확인했고 삼정 5건은 지번 또는 건축연도 불일치로 남겼습니다. 이 결과는 K-APT 관리 코드 연결과 별도로 보관하며, 개별 전용면적·공동관리 계약은 아직 확인하지 않았습니다. [건축물대장 대조 결과와 데이터](reports/building_review_20261027/README.md)
- 2026-10-28에는 연결된 136개 식별값을 142개 지번의 대장과 대조했습니다. 대상 거래 4,358건 중 4,116건에 확인 수준에 맞는 건물 또는 주거동 집계 특성을 추가했고, 242건은 새 특성을 공란으로 유지했습니다. 기존 4,666행·가격·K-APT 값은 모두 보존했습니다. [최신 건축물대장 대조 결과·전체 거래 CSV](reports/building_enrichment_20261028/README.md)
- 2026-10-29 내비게이션용DB를 로컬에서 검증해 대상 주소 138개, 거래 4,116건에 주출입구 좌표를 연결했습니다. 원래 4,666행·가격·기존 값은 보존했고, 기존 범위 밖 550건은 유지했습니다. 실제 좌표와 원본은 저장소에 포함하지 않습니다. [좌표 없는 연결 결과 집계](reports/location_join_20261029/README.md) · [공개 여부 판단·자료 취급 기준](docs/LOCATION_DATA_HANDLING.md)
- 같은 날 학교 12,004개와 청주·인접 지역 정류소 ID 7,789개를 대조해, 흥덕구 거래 4,116건에 학교·버스 직선거리와 반경 내 개수 변수 12개를 로컬에서 추가했습니다. 학교의 공개 경위도는 WGS84로 해석한 근사 거리입니다. 현재 자료의 과거 이용 가능성이 확인되지 않아 기존 모델 재학습에는 사용하지 않았습니다. 실제 거리 결과는 공개하지 않고 [전체 집계와 검증 범위](reports/spatial_features_20261029/README.md)만 제공합니다.
- 기준금리와 공식 월별 보관본의 흥덕구 아파트 매매지수 변화율도 4,666건에 연결했습니다. 확인한 공표·게시일 다음 날부터 적용해 날짜 연결 규칙 위반은 0건이며, 통계 보관본의 일부 월 누락·전체 수정 이력은 별도로 관리합니다. 기존 학습 구간 금리는 모두 2.50%라 거래 기간을 확장한 뒤 성능 비교가 필요합니다. [시점 연결 결과·공개 금리 및 시장지표](reports/macro_features_20261029/README.md)
- `front`의 입력 카드와 스타일을 바탕으로 면적·층수·건축년도 입력, 실제 API 예측 결과, 로딩·입력 검증·오류·재시도를 `main`에 연결했습니다. [프론트엔드 안내](frontend/README.md) · [화면 연결 검증](reports/prediction_ui_20261031/README.md)
- 기존 3변수 모델을 호출하는 FastAPI `/health`·`/predict`를 구현했습니다. API 테스트 11개와 기존 평가 621건의 저장 예측값 재현을 통과했습니다. [실행 안내](backend/README.md) · [API 명세](docs/API_SPEC.md) · [검증 결과](reports/prediction_api_20261031/README.md)
- 2026-10-31에는 기존 평가 621건을 제외하고 앞선 기간의 시간순 검증 2,513건에서 공개 변수 네 조합을 비교했습니다. 법정동 추가 후보는 같은 조건의 기본 모델 대비 MAE가 10.6% 감소했지만, 처음 보는 단지는 34건뿐이라 추가 검증이 필요합니다. 현재 서비스 모델은 그대로 유지했습니다. [변수 적격성·비교 결과·재현 방법](reports/feature_comparison_20261031/README.md)
- 승인 확인 후 2024년 1월~2026년 9월 원본 12,258건을 별도 수집해 해제 597건을 분리하고 11,661건을 정제했습니다. 아홉 시간순 구간의 7,200건에서 법정동+금리 조합은 같은 조건의 기본 모델보다 MAE가 17.9% 감소하고 ±10% 비율이 80.99%였습니다. 처음 보는 단지는 29건 중 5건만 ±10% 이내여서 추가 평가가 필요하며, 보류 891건과 서비스 모델은 유지했습니다. [실제 가격 CSV·검증 결과·재현 방법](reports/history_expansion_20261031/README.md)
- 후속 고정 평가에서는 법정동+금리 후보가 7~9월 891건에서 ±10% 비율 66.44%로 기본 대조모델 68.13%보다 낮았습니다. 단지 ID를 학습에서 통째로 제외한 2,511건·170개 ID의 진단도 32.02%여서 서비스 반영을 보류하고 기존 모델을 유지했습니다. 9월 272건은 이번에 처음 채점했으며 다음 실험에서는 미확인 최종 시험으로 재사용하지 않습니다. [최신 평가·판단·다음 개발 방향](reports/holdout_evaluation_20261031/README.md)
- 2026-11-01에는 학습 자료의 과거 거래만으로 단지별 ㎡당 가격·자료 수 등을 생성했습니다. 개발 검증 7,200건에서 과거 통계 RF는 법정동 대조군 대비 MAE가 20.9% 감소하고 ±10% 비율이 82.39%였지만, 두 구간 MAE 악화와 단지 분리 30.70%의 한계가 남았습니다. 7~9월은 다시 사용하지 않았고 기존 서비스 모델을 유지했습니다. [과거 거래 특성·검증·다음 방향](reports/past_trade_features_20261101/README.md)
- 2026-11-02에는 공개 실거래 도로명 코드와 다른 단지 사례를 연결하고 이력 유무별 비율 보정을 비교했습니다. 분리 모델은 같은 개발 7,200건에서 이전 과거 통계 RF 대비 MAE 10.6% 감소·±10% 비율 84.17%로 아홉 구간 모두 MAE가 개선됐습니다. 다만 이력 부족 183건은 22.95%, 단지 분리 2,511건은 36.08%로 한계가 남아 후속 평가 후보로만 기록하고 서비스 모델은 유지했습니다. [분리 모델·출처·한계·다음 단계](reports/segmented_model_20261102/README.md)
- 같은 날 분리 후보의 이력 부족 대상을 0·1·2건으로 나눠 진단했습니다. ±10% 비율은 각각 5.56%·32.65%·35.48%였고, 3건 이상은 85.76%였습니다. 기존 모델의 사후 분석으로 미래 성능 개선을 뜻하지 않습니다. 자료 충분성 분류 코드와 후속 API 설계를 추가하고 현재 서비스는 유지했습니다. [이력별 결과·검증·적용 계획](reports/history_support_20261102/README.md)
- 이어 공개 거래 ID 189개를 점검해 선택 가능 183개와 검토 보류 6개를 구분했습니다. 단지 검색·목록과 2026년 5~6월의 고정 참조 이력 수 API를 추가했고, 11,163건의 이력 수 대조 및 기존 가격 예측 621건 재현을 통과했습니다. 현재 시점 조회·연구 가격·프론트 단지 선택은 아직 연결하지 않았습니다. [목록·보류 사례·조회 검증](reports/apartment_catalog_20261102/README.md) · [남은 작업](docs/REMAINING_WORK.md)
- 단지 검색·선택과 과거 조회일·이력 상태를 프론트에도 연결했습니다. 단지·날짜 변경 시 결과 초기화, 정상 이력 0건과 연결 실패 구분, API 복구 후 재시도를 실제 브라우저에서 확인했고 프론트 테스트 20개와 빌드가 통과했습니다. 연구 후보 가격은 아직 연결하지 않았습니다. [화면 연결 검증](reports/apartment_selection_ui_20261102/README.md) · [진행 체크리스트](docs/REMAINING_WORK.md)
- 보류 6개를 공식 건축물대장과 개발 거래 223건으로 대조해 동·주거동 그룹·단지 차수로 구분했습니다. 원래 ID·이력·기재 연도는 합치거나 수정하지 않고, 검토한 표시 이름과 별칭 검색을 적용해 189개를 각각 선택할 수 있습니다. 명성 A·B동의 승인일은 공란이므로 연도 미확인 안내를 유지합니다. [항목별 근거·별칭·검증](reports/apartment_identity_review_20261102/README.md)
- 후보 모델의 적용 범위·월별 갱신·미확인 10월 평가 기준을 코드와 해시로 고정했습니다. 정책 테스트 12개와 가상 요청 378개의 이력 수 대조를 통과했으며 가격·정확도를 새로 계산하지 않았습니다. 최종 평가 설정에서는 7~9월을 과거 학습·참조로만 전환하고 새 점수는 10월로 분리합니다. 현재 API·모델은 유지했습니다. [범위·갱신 규칙](docs/MODEL_SCOPE_AND_UPDATES.md) · [사전 점검](reports/model_scope_policy_20261102/README.md)
- 2026-11-03에는 교통·개발 공식 출처 8개를 검토해 CTX 발표 2개를 연구용 시간 연결 후보로 기록했습니다. 필요한 출처가 미확인된 이벤트 4개는 보류했고 테스트 16개·개발 거래 10,770행 독립 대조에서 시간 연결 오류가 없었습니다. 최초 공개·수정 이력과 공간적 영향은 미확인으로 남겼으며 가격 학습·새 채점·서비스 연결은 하지 않았습니다. [공식 출처·범위·한계](docs/PROJECT_EVENT_DATA.md) · [검증 집계](reports/project_events_20261103/README.md)
- 이어 역사적 가용성이 미확인된 사업 이벤트를 제외하고 기존 분리 후보에 금리·시간·연식 변수를 추가하는 네 조합을 비교했습니다. 알려진 충돌 ID를 동일하게 제외한 개발 검증 7,189행에서 가장 큰 MAE 감소는 0.37%였고 모든 구간에서 개선되지 않아 기존 후보와 정책을 유지했습니다. 관련 테스트 37개·변수 값 53,760개의 독립 대조를 통과했습니다. 현재 서비스 모델은 교체하지 않았고 10월 최종 평가 자료도 수집하지 않았습니다. 이번 개발 수치를 미래 성능으로 설명하지 않습니다. [개발 비교·단지별 오차·결정](reports/context_comparison_20261103/README.md)
- 추가 특성 모델의 검증·서비스 반영과 운영 배포는 후속 작업입니다. `docs/prototype.html`은 별도의 시연용 계산입니다.
- 가격 예측은 랜덤 포레스트를 사용하며, 실행되는 서비스에 LLM을 연결한 상태는 아닙니다.

[주소 충돌 검토 결과](reports/kapt_review_20261027/README.md) · [최초 자동 연결 기록](reports/kapt_matching_20261026/README.md) · [파일 구조와 실행 안내](docs/KAPT_UPLOAD_GUIDE.md) · [추가 공공데이터 조사](docs/PUBLIC_DATA_RESEARCH_20261026.md)

## 공개 전 점검

실제 인증정보·내비게이션 원본·실제 좌표와 거리 결과는 업로드하지 않습니다. 현재 파일에서 불필요한 연락처와 노트북 출력을 제거하고 커밋·푸시 전 검사와 GitHub 자동 검사를 추가했습니다. **main·front의 이력 정리는 완료했지만, 과거 PR 참조의 이메일 제거는 남아 있습니다. 저장소는 비공개로 유지합니다.** [자료별 판단·검사 결과·사용법](reports/publication_audit_20261029/README.md)

## Python으로 전체 과정 실행

코랩 노트북의 수집·전처리·EDA·학습·평가를 `.py`로 정리했습니다. Python 3.10 이상에서 저장소 최상위 폴더를 기준으로 실행합니다.

```bash
python -m pip install -r model_training/requirements.txt
python model_training/run_pipeline.py
```

기존 원본 CSV를 사용하므로 이 명령에는 API 인증키가 필요하지 않습니다. 결과는 `model_training/results/model_v1_py/`에 저장하며 기존 모델 파일은 유지합니다. 코랩에서도 파일을 가져온 뒤 `%run model_training/run_pipeline.py`로 실행할 수 있습니다.

- `collect_trade_data.py`: 실거래 수집 또는 저장 XML 재실행
- `preprocess_data.py`: 해제 거래 분리·검증·정제
- `train_model.py`: 분석·모델 비교·시간순 평가·저장
- `run_pipeline.py`: 기존 원본 CSV부터 전체 과정 실행

기존 노트북은 참고용으로 유지합니다. 변환 검증에서 학습 4,045건·평가 621건과 기존 v1 예측 결과를 재현했습니다. K-APT 변수를 넣은 새 모델 학습과는 별도입니다.

[설치·단계별 실행·코랩 사용법](docs/PYTHON_PIPELINE.md) · [변환 검증 기록](model_training/results/python_conversion_validation.json)

## 서비스 미리보기

[![EconMetrics 프로토타입 — 아파트 조건 입력, 예상 매매가격, 면적별 가격 비교](docs/images/prototype-preview.png)](docs/prototype.html)

전용면적·층·건축년도를 입력하고 **예상 매매가 확인하기**를 누르면 가격과 면적별 비교 그래프가 함께 바뀝니다.

[인터랙티브 프로토타입 파일](docs/prototype.html) · [미리보기 원본](docs/images/prototype-preview.png)

GitHub에서는 화면 이미지로 확인할 수 있습니다. 직접 조작하려면 저장소를 내려받아 `docs/prototype.html`을 브라우저로 열어주세요. 별도 설치나 API 키 없이 실행됩니다.

> 프로토타입의 가격과 그래프는 화면 시연용 계산값이며, 실제 실거래 통계나 학습 모델의 예측 결과가 아닙니다.

## 👥 팀 구성 및 역할

| 이름 | 직책 | 역할 | 담당 업무 |
| --- | --- | --- | --- |
| **한문섭** | 팀장 | ML 모델 개발 및 서빙 / 데이터 전처리 | 회귀 모델 학습, 하이퍼파라미터 최적화, 웹 예측 API 연동, 결측치·이상치 처리, 면적·건축년도별 가격 시각화 분석(EDA) |
| **강인성** | 팀원 | 웹 구축 | 사용자 인터페이스 구현, 실시간 결과 시각화 컴포넌트 개발, 프로젝트 문서 정리 |
| **임연재** | 팀원 | 웹 구축 | 사용자 인터페이스 구현, 실시간 결과 시각화 컴포넌트 개발 |
| **김세훈** | 팀원 | 웹 구축 및 문서 정리 | 사용자 인터페이스 구현, 실시간 결과 시각화 컴포넌트 개발, 프로젝트 문서 정리 |

## 주요 기능

- **조건 기반 가격 예측** — 전용면적·층·건축년도를 바탕으로 예상 매매가격을 만원 단위로 제공합니다.
- **실거래 데이터 분석** — 면적, 층, 건물 연식에 따른 가격 분포와 거래 특성을 시각화합니다.
- **웹 인터페이스** — 브라우저에서 조건을 입력하고 예측 결과를 확인합니다.
- **예측 API** — JSON 요청·응답을 통해 프론트엔드와 모델을 연결합니다.

## 분석 범위

| 항목 | 내용 |
| --- | --- |
| 대상 지역 | 충청북도 청주시 흥덕구 |
| 지역 코드 | `43113` — 법정동코드 앞 5자리 |
| 데이터 기간 | 2025년 9월~2026년 8월, 12개월 |
| 거래 유형 | 아파트 매매 |
| 입력 변수 | 전용면적(㎡), 층, 건축년도 |
| 목표 변수 | 매매 거래금액(만원) |

입력 조건과 과거 실거래가격의 관계를 학습해 가격을 추정합니다. 예측 범위는 흥덕구 아파트 매매 거래이며, 전월세와 미래 가격 상승률은 포함하지 않습니다.

## 아키텍처

```mermaid
flowchart LR
    subgraph Training[데이터 수집 및 모델 학습]
        A[국토교통부 API] --> B[수집 · 정제]
        B --> C[데이터 분석]
        C --> D[회귀모델 학습 · 평가]
        D --> E[model.pkl]
    end

    subgraph Service[웹 서비스]
        F[React 입력 폼] -->|POST /predict| G[FastAPI]
        G --> H[모델 추론]
        H -->|예측 가격 반환| F
    end

    E -->|서버 시작 시 로드| H
```

학습과 서비스 추론을 분리합니다. Google Colab에서 학습한 모델을 파일로 저장하고, FastAPI 서버가 시작할 때 불러와 예측 요청을 처리합니다.

## 기술 스택

| 영역 | 기술 |
| --- | --- |
| 프론트엔드 | React, Vite, JavaScript (JSX), CSS, Fetch API |
| 백엔드 | Python 3.11+, FastAPI, uvicorn |
| 데이터 수집 | requests, xml.etree.ElementTree |
| 데이터 처리 | pandas, NumPy |
| 시각화 | Matplotlib |
| 머신러닝 | scikit-learn |
| 모델 저장 | joblib |
| 학습 환경 | Google Colab |

## 데이터

[국토교통부 아파트 매매 실거래가 상세 자료](https://www.data.go.kr/data/15126468/openapi.do)를 사용합니다. API는 계약년월과 지역 코드를 기준으로 거래 내역을 조회하며, XML 형식으로 응답합니다.

```text
https://apis.data.go.kr/1613000/RTMSDataSvcAptTradeDev/getRTMSDataSvcAptTradeDev
```

| 파라미터 | 설명 | 예시 |
| --- | --- | --- |
| `serviceKey` | 공공데이터포털 인증키 | 개인 발급키 |
| `LAWD_CD` | 법정동코드 앞 5자리 | `43113` |
| `DEAL_YMD` | 계약년월, YYYYMM | `202509` |
| `numOfRows` | 페이지당 조회 건수 | `1000` |
| `pageNo` | 조회 페이지 | `1` |

각 월의 전체 페이지를 수집하고 CSV로 저장해 분석과 학습에 재사용합니다. 이번 데이터는 **2026년 10월 6일 수집한 2025년 9월~2026년 8월 계약 내역**입니다. 수집일과 대상 계약월을 함께 기록하고, 지역 코드는 [행정표준코드관리시스템](https://www.code.go.kr)에서 확인합니다.

인증키는 저장소와 공유 노트북에 포함하지 않습니다. 데이터 수집 시 공공데이터포털의 이용 조건과 호출 한도를 따릅니다.

## 데이터 전처리와 분석

| 구분 | 행 수 |
| --- | ---: |
| 수집 원본 | 4,872 |
| 거래 해제 표시로 제외 | 206 |
| 정제 데이터 | **4,666** |

12개월 모두 API 전체 건수와 수집 건수가 일치하는지 확인했습니다. 데이터 개수는 수집 시점의 행 수이며, 이후 신고·정정·해제로 달라질 수 있습니다.

1. `cdealType` 또는 `cdealDay`에 값이 있는 행을 제외하고 별도 CSV로 보관합니다.
2. 거래금액의 쉼표를 제거하고 면적·층·건축년도·가격을 숫자형으로 변환합니다.
3. 계약 연·월·일을 합쳐 `contract_date`를 생성합니다.
4. 필수 값 누락, 지역코드, 면적·가격의 양수 여부와 건축년도 등을 점검합니다.
5. 공개된 정보가 동일한 행은 표시해 보관하며, 임의로 삭제하지 않습니다. 고가·저가 거래도 가격만으로 제외하지 않습니다.

| 원본 항목 | 분석 항목 | 의미 |
| --- | --- | --- |
| `excluUseAr` | `area` | 전용면적(㎡) |
| `floor` | `floor` | 층 |
| `buildYear` | `built_year` | 건축년도 |
| `dealAmount` | `price_manwon` | 실제 거래금액(만원) |
| 계약 연·월·일 | `contract_date` | 시간순 분할에 사용하는 계약 날짜 |

가격 분포와 면적·층·건축년도별 산점도를 분석했습니다. 대체로 면적이 커질수록 가격이 높지만 같은 조건에서도 가격 차이가 나타납니다. 평균 거래금액은 약 **3억 7,127만 원**, 중앙값은 **3억 4,500만 원**입니다.

## 모델 학습 및 평가

### 시간순 데이터 분할

| 구분 | 계약 기간 | 행 수 |
| --- | --- | ---: |
| 학습 | 2025-09-01~2026-06-30 | **4,045** |
| 평가 | 2026-07-01~2026-08-31 | **621** |

과거 10개월로 학습하고 최근 2개월로 평가합니다. 입력은 `area`, `floor`, `built_year` 순서이며 목표는 `price_manwon`입니다. 계약 날짜는 분할에만 사용하고 모델 입력에는 포함하지 않습니다.

### 모델 비교

| 모델 | MAE(만원) ↓ | RMSE(만원) ↓ | R² ↑ |
| --- | ---: | ---: | ---: |
| 평균 가격 기준 모델 (`DummyRegressor`) | 18,674.121 | 23,566.183 | -0.016 |
| 선형회귀 (`LinearRegression`) | 9,937.938 | 13,744.539 | 0.654 |
| **랜덤 포레스트 (`RandomForestRegressor`)** | **2,861.737** | **5,498.478** | **0.945** |

위 수치는 동일한 평가 거래 621행에 대한 모델 v1의 초기 비교 결과입니다. MAE는 절대오차의 평균, RMSE는 큰 오차를 더 강하게 반영하는 지표입니다. R²는 정확도 백분율이 아닙니다.

랜덤 포레스트의 MAE는 선형회귀보다 약 **71% 감소**했습니다. 사용한 설정은 다음과 같으며, 최적화가 완료된 하이퍼파라미터라는 의미는 아닙니다.

```python
RandomForestRegressor(
    n_estimators=300,
    min_samples_leaf=5,
    random_state=42,
    n_jobs=-1
)
```

### 오차 분석

- 절대오차 중앙값: 약 **1,507만 원**
- 절대오차 90백분위수: 약 **5,632만 원**
- 최대 절대오차: 약 **5억 1,058만 원**
- 오차 상위 10건은 모두 실제보다 낮게 예측했으며, 9건이 신영지웰시티1차·두산위브지웰시티2차 거래였습니다.

고가 거래와 특정 단지에서 큰 오차가 나타나는 사례를 확인했습니다. 이를 전체 거래의 과소예측으로 일반화하거나 해당 거래를 자동 삭제하지 않습니다. 오차 백분위수는 평가 표본의 통계이며 개별 예측의 신뢰구간이 아닙니다.

### 모델 산출물

| 파일 | 위치 | 역할 |
| --- | --- | --- |
| `model.pkl` | `backend/` | joblib으로 저장한 학습 모델 |
| `metadata.json` | `backend/` | 입력 순서·단위·학습 기간·모델 설정·버전·평가 지표 |
| `model_comparison.csv` | `model_training/results/model_v1/` | 세 모델 비교 |
| `test_predictions.csv` | `model_training/results/model_v1/` | 평가 거래별 실제 가격·예측 가격·오차 |

노트북은 모델을 만드는 코드와 분석 과정이고, `model.pkl`은 학습된 모델 자체입니다. 모델 v1은 평가 데이터를 학습에 섞지 않고 저장했으며, 저장 후 다시 불러온 모델의 예측이 같은지 확인했습니다. 기록된 scikit-learn 버전은 **1.6.1**입니다. `metadata.json`은 모델 정보 파일로, 직접 예측을 수행하지 않습니다.

## 공동주택 정보 수집·연결

공공데이터포털의 공동주택 단지 목록·기본정보 API로 2026-10-26 시점의 흥덕구 자료를 수집했습니다. 원본 응답은 `data/external/kapt_20261026/`, 연결 결과는 `reports/kapt_matching_20261026/`에 보관합니다.

두 스크립트는 Python 3.10 이상과 표준 라이브러리만 사용합니다. 저장소 최상위에서 다음 명령으로 이미 받은 자료의 연결 결과를 재현할 수 있습니다.

```bash
python3 model_training/match_kapt_complexes.py
```

2026-10-27의 단지별 검토 결과까지 적용하려면 아래 명령을 사용합니다. 최초 자동 연결 결과는 별도 보존합니다.

```bash
python3 model_training/match_kapt_complexes.py --reviews data/reviews/kapt_identity_review_20261027.json --output reports/kapt_review_20261027
```

주소·단지 규모를 대조한 14개만 추가하며, 보류 5개의 특성은 빈 값으로 유지합니다. 출처마다 다른 시공사 2개 단지와 사용승인일 1개 단지의 해당 필드도 비웁니다. 검토 파일은 당시 입력·스냅샷과 연결되어 있어 자료가 바뀌면 재검토가 필요합니다. 기본 실행은 최초 자동 연결 규칙만 적용합니다.

입력은 기존 `model_training/data/apt_trade_heungdeok_clean.csv`입니다. 법정동·도로명·지번주소를 대조하고, 이름 유사도는 검토 후보 추천에만 사용합니다. 거래 행과 기존 열은 모두 보존하며, 주소 충돌이나 다중 후보를 임의로 연결하지 않습니다.

기본정보 누락분을 재수집하려면 다음 명령을 사용합니다. 현재 스냅샷은 156개 모두 정상 수집되어 같은 날짜로 실행하면 기존 파일을 재사용합니다.

```bash
python3 model_training/collect_kapt_snapshot.py --date 20261026
```

인증키는 실행 시 숨김 입력 또는 `MOLIT_SERVICE_KEY` 환경변수로 전달합니다. 코드와 결과 파일에 저장하지 않습니다. 새 날짜의 자료를 수집한 경우 연결 명령의 `--snapshot`과 `--output`도 해당 날짜로 지정합니다.

이 데이터는 현재 단지 정보 스냅샷입니다. 과거 거래 당시의 공개 여부·변경 이력을 검토하기 전이며, 기존 모델의 학습 입력에 아직 반영하지 않았습니다.

## 예측 API 규격

FastAPI 서버와 React 입력 폼에 적용한 요청·응답 규격입니다. [전체 명세와 오류 규칙](docs/API_SPEC.md)을 참고하세요.

### `POST /predict`

아파트 조건을 입력받아 예상 매매가격을 반환합니다.

**요청**

```json
{
  "area": 84.5,
  "floor": 10,
  "built_year": 2015
}
```

| 필드 | 타입 | 설명 |
| --- | --- | --- |
| `area` | number | 전용면적(㎡) |
| `floor` | integer | 층 |
| `built_year` | integer | 건축년도 |

**응답 예시**

```json
{
  "predicted_price": 38500
}
```

`predicted_price`의 단위는 **만원**입니다. 위 값은 응답 형식을 설명하는 예시이며, `38500`은 **3억 8,500만 원**을 뜻합니다.

**호출 예시**

```bash
curl -X POST http://localhost:8000/predict \
  -H "Content-Type: application/json" \
  -d '{"area": 84.5, "floor": 10, "built_year": 2015}'
```

## 프로젝트 구조

현재 저장소에 포함된 주요 파일입니다. React 입력 폼에서 FastAPI를 거쳐 저장 모델의 예상 가격을 확인할 수 있습니다.

```text
EconMetrics/
├── .gitignore
├── README.md
├── backend/
│   ├── main.py                    # 모델 로드·검증·예측 API
│   ├── requirements.txt
│   ├── tests/
│   ├── model.pkl
│   └── metadata.json
├── frontend/
│   ├── public/
│   ├── src/
│   │   ├── api/predict.js          # 예측 API 요청·취소·오류 처리
│   │   ├── assets/
│   │   ├── components/
│   │   ├── App.jsx                 # 입력·예측 결과·오류 화면
│   │   ├── App.css
│   │   ├── index.css
│   │   └── main.jsx
│   ├── .env.example
│   ├── index.html
│   ├── package.json
│   ├── package-lock.json
│   ├── vite.config.js
│   └── README.md
├── model_training/
│   ├── 00_data_collection.ipynb
│   ├── 01_data_preprocessing.ipynb
│   ├── 02_data_analysis_model_training.ipynb
│   ├── collect_trade_data.py
│   ├── preprocess_data.py
│   ├── train_model.py
│   ├── run_pipeline.py
│   ├── requirements.txt
│   ├── test_python_pipeline.py
│   ├── collect_kapt_snapshot.py
│   ├── match_kapt_complexes.py
│   ├── test_kapt_reviews.py
│   ├── data/                       # 기존 실거래 원본·정제본·월별 요약·XML
│   └── results/model_v1/            # 기존 모델 비교·거래별 예측
├── data/external/kapt_20261026/
│   ├── list_page1.json
│   ├── collection_manifest.json
│   └── basis/                      # 단지 기본정보 156개 JSON
├── data/reviews/kapt_identity_review_20261027.json # 단지별 판단·출처·재검토 조건
├── reports/kapt_review_20261027/     # 검토 반영 대응표·거래 자료·집계·설명
├── reports/kapt_matching_20261026/
│   ├── README.md
│   ├── summary.json
│   ├── trade_complex_inventory.csv
│   ├── kapt_basis_snapshot.csv
│   ├── complex_mapping.csv
│   ├── complex_review.csv
│   ├── api_errors.csv
│   └── trades_enriched_snapshot.csv
└── docs/
    ├── prototype.html
    ├── images/
    ├── PYTHON_PIPELINE.md
    ├── KAPT_UPLOAD_GUIDE.md
    └── PUBLIC_DATA_RESEARCH_20261026.md
```

## 실행 방법

단지 정보 수집·연결 명령은 위 절을 참고하세요. 서버는 Python 3.11 이상을 사용하며, 아래 3·4번을 별도 터미널에서 실행하면 실제 모델의 예측을 확인할 수 있습니다.

### 1. 저장소 및 Python 환경 준비

```bash
git clone https://github.com/HanMoonSub/EconMetrics.git
cd EconMetrics
python -m venv .venv
```

macOS / Linux:

```bash
source .venv/bin/activate
```

Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
```

백엔드 의존성을 설치합니다.

```bash
python -m pip install -r backend/requirements.txt
```

### 2. 데이터 수집 및 모델 학습 (이전 노트북 방식)

현재 권장 실행은 위 Python 명령과 [Python 실행 안내](docs/PYTHON_PIPELINE.md)를 참고하세요. 이전 코랩 과정을 확인하려면 아래 노트북을 순서대로 볼 수 있습니다.

1. `model_training/00_data_collection.ipynb` — 인증키와 조회 기간을 설정하고 실거래 데이터를 수집합니다.
2. `model_training/01_data_preprocessing.ipynb` — 원본 CSV에서 해제 거래를 제외하고 형식을 정리합니다.
3. `model_training/02_data_analysis_model_training.ipynb` — 정제 CSV로 EDA, 시간순 분할, 모델 비교, 오차 분석과 저장을 수행합니다.

원본·정제·해제 거래 CSV와 월별 요약·XML은 `model_training/data/`에 보관합니다. 해제 거래 CSV는 전처리 단계에서 생성하는 점검용 파일이며 학습에 입력하지 않습니다. 별도의 `prepare_data.py` 없이 전처리 노트북으로 진행할 수 있습니다.

생성된 `model.pkl`과 `metadata.json`을 함께 `backend/`에 배치합니다. 모델을 저장한 학습 환경과 백엔드의 scikit-learn·joblib 버전을 일치시킵니다.

### 3. 백엔드 실행

```bash
python -m uvicorn backend.main:app --host 127.0.0.1 --reload --port 8000 --no-access-log
```

API 주소는 `http://localhost:8000`입니다. FastAPI의 기본 자동 문서 설정을 사용하는 경우 [Swagger UI](http://localhost:8000/docs)에서 요청을 확인할 수 있습니다.

### 4. 프론트엔드 실행

[Vite](https://vite.dev/guide/) 기반 React 프로젝트에서 Node.js 20.19 이상(20.x) 또는 22.12 이상과 npm을 사용합니다. 저장소 루트를 기준으로 별도 터미널에서 실행합니다. 예측 결과를 확인하려면 백엔드도 함께 실행해야 합니다.

```bash
cd frontend
npm ci
npm run dev -- --port 5173
```

브라우저에서 터미널에 표시된 개발 서버 주소를 엽니다. 기본 예시는 `http://localhost:5173`입니다. 5173이 사용 중이면 서버가 종료됩니다. 다른 포트를 쓰면 백엔드 CORS 허용 주소도 맞춰주세요.

`frontend/src/App.jsx`의 제출 이벤트가 `src/api/predict.js`의 `predictPrice` 함수를 호출합니다. `App.css`에서 화면 스타일을 수정할 수 있습니다. 기본 API 주소는 `http://localhost:8000`이며, `VITE_API_BASE_URL` 설정으로 변경할 수 있습니다. 실제 연결 시 백엔드 CORS 설정에 프론트엔드 출처를 허용해야 합니다.

입력 폼과 결과 화면은 React 컴포넌트에서 구성합니다. `index.html`은 React를 불러오는 진입 HTML이며, `docs/prototype.html`은 독립된 화면 참고용 프로토타입입니다.

상세 폴더 구조와 팀 작업 방법은 [프론트엔드 안내](frontend/README.md)를 참고하세요. `npm run build`로 배포용 빌드를 확인할 수 있습니다.

## 한계와 확장 방향

세 가지 주택 특성만 사용하는 모델은 단지별 선호도, 교통, 학군, 주변 인프라 등의 차이를 충분히 설명하기 어렵습니다. 또한 흥덕구 2025년 9월~2026년 8월의 거래에 기반하므로 다른 지역이나 시장 상황에 대한 적용에는 추가 검증이 필요합니다. 예측값은 실거래 데이터에 기반한 추정치이며 실제 거래가격을 보장하지 않습니다.

이번 결과는 시간순 평가를 적용한 초기 모델 비교입니다. 평가 결과에 반복해서 설정을 맞추면 성능을 과대평가할 수 있으며, 처음 보는 단지에 대한 일반화 성능은 별도 검증이 필요합니다.

확장 방향은 다음과 같습니다.

- 단지·입지 변수 추가를 통한 설명력 개선
- 학습 기간 내부의 시간순 검증을 통한 설정 조정 및 새로운 미래 거래로 최종 평가
- 지역·면적·가격대별 오차 분석
- 전월세 데이터 연계를 통한 전세가율 분석

## 데이터 출처

- [공공데이터포털 — 국토교통부 아파트 매매 실거래가 상세 자료](https://www.data.go.kr/data/15126468/openapi.do)
- [행정표준코드관리시스템 — 법정동코드](https://www.code.go.kr)
