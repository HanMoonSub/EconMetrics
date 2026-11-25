# EconMetrics 시스템 아키텍처 문서 (System Architecture Specification)

> **문서 버전**: v2.1  
> **기준 일자**: 2026-11-25  
> **프로젝트**: EconMetrics (머신러닝 기반 부동산 실거래가 분석 및 시세 예측 플랫폼)  
> **분석 커버리지**: 충청북도 청주시 4개 구 전역 (상당구·서원구·흥덕구·청원구) 601개 단지, 32,128건 실거래  
> **아키텍처 다이어그램**: [시스템 아키텍처 벡터 이미지 바로보기](file:///c:/Users/kimse/Desktop/EconMetrics/docs/images/system_architecture.svg)

---

## 🖼️ 시스템 아키텍처 다이어그램 (System Architecture Diagram)

![EconMetrics System Architecture Diagram](file:///c:/Users/kimse/Desktop/EconMetrics/docs/images/system_architecture.svg)

---

## 1. 시스템 아키텍처 개요 (High-Level Overview)

EconMetrics는 국토교통부의 대규모 실거래가 빅데이터와 공간 접근성(학교·버스) 데이터를 머신러닝 알고리즘과 결합하여, **객관적이고 투명한 아파트 매매 시세 예측 및 랭킹 분석**을 제공하는 엔드투엔드(End-to-End) 웹 플랫폼입니다.

전체 시스템은 **4개의 독립적이면서 유기적으로 결합된 계층(4-Tier Layer)**으로 구성되어 있습니다:

```mermaid
flowchart TD
    subgraph ClientLayer["1. Client / Frontend Layer (React 19 + Vite)"]
        UI_Home["HomePage (빠른 검색, 5개월 시세 추이 차트, 실거래 Top 3, 신뢰 배너)"]
        UI_Predict["PredictPage (3단계 단지/면적/층수 선택, AI 가격 예측 & 신뢰 구간)"]
        UI_Ranking["RankingPage (4개 구/동별 필터, 단지별 실거래 순위 및 스파크라인)"]
        Client_API["API Client Layer (market.js, ensemble.js, apartments.js)"]
    end

    subgraph APILayer["2. API Gateway & Server Layer (FastAPI + Uvicorn)"]
        SingleOrigin["Single-Origin Reverse Proxy & Static Host (backend/web.py)"]
        Router_Summary["GET /api/v1/summary (홈 통계 & 5개월 중앙값 추이)"]
        Router_Rankings["GET /api/v1/rankings (단지별 실거래가 랭킹 & Top 10)"]
        Router_Trend["GET /api/v1/market/trend & apartment/trend (시세 추이)"]
        Router_Predict["POST /api/v1/ensemble/predictions (실시간 시세 예측)"]
        Router_Catalog["GET /api/v1/ensemble/apartments & configurations (단지/동 검색)"]
    end

    subgraph ServiceLayer["3. ML & Analytics Engine Layer (Python 3.13)"]
        Engine_Median["실거래가 통계 엔진 (중앙값 계산, 거래량 집계, 변동률 산출)"]
        Engine_Ensemble["앙상블 예측 엔진 (RandomForest + 잔차 보정 추정기)"]
        Engine_Spatial["공간 특성 추출기 (학교·버스 정류장 12개 접근성 피처)"]
        Engine_Validator["모델 신뢰성 검증기 (MAE ±1,330만원, 10% 이내 적합도 82.2%)"]
    end

    subgraph DataLayer["4. Data Storage & Registry Layer"]
        DB_Trades[("국토교통부 실거래가 DB (trades_cheongju.csv - 32,128건)")]
        DB_Kapt[("K-apt 공동주택 단지 메타데이터 (601개 단지 전수 조사)")]
        Model_Registry[("모델 레지스트리 (model.joblib, plan_lock.json, policy)")]
        Report_Store[("모델 진단 & 검증 보고서 (ratio_study.json, diagnostic.json)")]
    end

    %% 연결 관계
    UI_Home --> Client_API
    UI_Predict --> Client_API
    UI_Ranking --> Client_API

    Client_API -- "JSON / REST API" --> SingleOrigin
    SingleOrigin --> Router_Summary
    SingleOrigin --> Router_Rankings
    SingleOrigin --> Router_Trend
    SingleOrigin --> Router_Predict
    SingleOrigin --> Router_Catalog

    Router_Summary --> Engine_Median
    Router_Rankings --> Engine_Median
    Router_Trend --> Engine_Median
    Router_Predict --> Engine_Ensemble
    Router_Catalog --> DB_Kapt

    Engine_Ensemble --> Engine_Spatial
    Engine_Ensemble --> Engine_Validator
    Engine_Ensemble --> Model_Registry

    Engine_Median --> DB_Trades
    Engine_Spatial --> DB_Kapt
    Engine_Validator --> Report_Store
```

---

## 2. 계층별 상세 아키텍처 명세

### 2.1. Client / Frontend Tier (프론트엔드 계층)

프론트엔드는 사용자에게 직관적이고 반응성 높은 UI를 제공하며, `React 19`와 `Vite 8`을 기반으로 구축된 단일 페이지 애플리케이션(SPA)입니다.

| 모듈명 | 주요 컴포넌트 | 기능 및 기술적 특징 |
| :--- | :--- | :--- |
| **Home Page** | `HomePage.jsx`<br>`HomePage.module.css` | • **빠른 단지 검색바 (Quick Search)**: 220ms 디바운스 실시간 자동완성 및 예측 페이지 즉시 연동<br>• **실시간 시장 통계**: 32,128건 실거래, 최근 거래량(692건), 평균 오차(±1,330만 원)<br>• **5개월 시세 추이 차트**: 순수 CSS/React 기반 인터랙티브 막대 차트 (호버 툴팁, 최신월 하이라이트)<br>• **Top 3 대표 단지 프리뷰**: 최고가 순 / 거래 활발 순 실시간 탭 필터링<br>• **투명성 배지**: 수집 기간, 분석 지역 커버리지 명시 |
| **Predict Page** | `PredictPage.jsx`<br>`ApartmentLookup.jsx`<br>`ModelInputReview.jsx` | • **3단계 의사결정 UI**: 단지 검색 $\rightarrow$ 전용면적 선택 $\rightarrow$ 층수 선택의 순차적 안내<br>• **신뢰 가격 구간 표기**: 단일 점 예측(Point Estimate)의 한계를 극복하기 위해 과거 오차 기반 상·하한가 범위(Price Range) 제공<br>• **세션 스토리지 연동**: 홈 검색바에서 선택된 단지를 유지하여 즉시 폼 바인딩 |
| **Ranking Page** | `RankingPage.jsx`<br>`RankingFilters.jsx` | • **다차원 필터링**: 구(4개 구), 법정동, 전용면적 구간(60㎡ 이하, 60~85㎡, 85㎡ 초과), 기간(3/6/12개월)<br>• **왜곡 없는 순위**: 면적 믹스 왜곡 방지를 위해 ㎡당 실거래가 중앙값 기준 변동률 산출<br>• **스파크라인(Sparkline)**: 최근 월별 가격 추세를 미니 그래프로 시각화 |
| **API Client** | `market.js`<br>`ensemble.js`<br>`apartments.js` | • `AbortController` 기반 취소 및 디바운스 지원<br>• 타임아웃(15,000ms) 및 정형화된 비즈니스 에러(`MarketError`, `PredictionError`) 처리 |

---

### 2.2. API Gateway & Server Tier (서버 및 API 계층)

FastAPI 기반의 경량화된 고성능 비동기 API 서버로, `uvicorn`을 통해 단일 오리진(Single Origin)으로 프론트엔드 정적 파일과 REST API를 동시에 서빙합니다.

- **서버 엔트리포인트**: `backend/web.py` (`create_web_app`)
- **보안 및 배포 모드**: `ECONMETRICS_PUBLIC=1` 환경변수를 통해 위치정보 비식별화된 공개 모델 전용 모드 전환 지원
- **주요 엔드포인트 목록**:

```text
/
├── /api/v1/summary                     [GET]  메인 요약 (거래 건수, 단지 수, 최근 중앙값, 월별 추이, 모델 검증)
├── /api/v1/rankings/filters            [GET]  구·동·면적·기간 선택지 메타데이터
├── /api/v1/rankings                    [GET]  단지 랭킹 목록 (표 + Top 10)
├── /api/v1/market/trend                [GET]  청주시 전체/구별/동별 월별 중앙값 추이
├── /api/v1/apartments/{id}/trend       [GET]  특정 아파트 단지의 월별 실거래 추이
├── /api/v1/ensemble/model              [GET]  공개 앙상블 모델 상태, 조회일, 허용 파라미터 범위
├── /api/v1/ensemble/apartments         [GET]  청주시 4개 구 601개 단지 통합 검색
├── /api/v1/ensemble/configurations     [GET]  단지별 관측된 면적 및 층수 인벤토리
└── /api/v1/ensemble/predictions        [POST] 아파트 단위 물리적 특성 기반 AI 매매가 계산
```

---

### 2.3. ML & Analytics Engine Tier (머신러닝 & 시세 분석 계층)

실거래가 집계 분석과 머신러닝 가격 예측 모델을 분리하여 안정성과 투명성을 극대화한 구조입니다.

```mermaid
flowchart LR
    subgraph Inputs["입력 변수 (Inputs)"]
        direction TB
        In_A["단지 식별자 (apartment_id)"]
        In_B["전용면적 (area, ㎡)"]
        In_C["층수 (floor)"]
        In_D["준공연도 (built_year)"]
    end

    subgraph FeaturePipeline["특성 엔지니어링 (Feature Engineering)"]
        FE_1["물리적 특성 벡터화"]
        FE_2["12개 학교·버스 접근성 직선거리"]
        FE_3["최근 1년 실거래 기준 참조 풀 (≥3건)"]
    end

    subgraph Estimator["앙상블 모델 추정 (Ensemble Estimator)"]
        RF["Random Forest Regressor (300 Trees)"]
        Residual["비율 연구(Ratio Study) 잔차 보정기"]
    end

    subgraph Outputs["예측 결과 (Outputs)"]
        Out_Price["예상 매매가 (predicted_price, 만원)"]
        Out_Range["과거 검증 오차 기준 신뢰 범위 (Price Ranges)"]
        Out_Meta["기준일자 및 모델 검증 메타데이터"]
    end

    Inputs --> FeaturePipeline
    FeaturePipeline --> Estimator
    RF --> Out_Price
    Residual --> Out_Range
    Estimator --> Out_Meta
```

- **예측 알고리즘**:
  - `RandomForestRegressor` (300 estimators, max_samples 정규화)
  - 단지별 기준 참조 풀(최근 1년 3건 이상) 잔차 보정을 결합한 앙상블 방식
- **검증 메트릭 (2026.09 검증 기준)**:
  - **MAE (평균 절대 오차)**: 약 `±1,329.6만 원` (화면 표시: 약 `±1,330만 원`)
  - **오차 10% 이내 적합도**: `82.2%`
  - **결정계수 ($R^2$)**: `0.945`

---

### 2.4. Data Storage & Pipeline Tier (데이터 계층)

정확한 시세 분석 및 재현 가능한 머신러닝 학습을 보장하는 구조화된 파일 저장소 기반 데이터 파이프라인입니다.

1. **실거래 원천 데이터 (`runtime/data/trades_cheongju.csv`)**:
   - 국토교통부 아파트 실거래가 공개시스템 데이터 (2024-01-01 ~ 2026-09-30)
   - 청주시 4개 구(상당구 43111, 서원구 43112, 흥덕구 43113, 청원구 43114) 총 32,128건
   - 해제(취소) 거래 필터링 및 날짜·금액 정규화 완료
2. **단지 카탈로그 데이터 (`cheongju_catalog_20261112.json`)**:
   - K-apt 표준 단지 식별코드 매핑 총 601개 단지 전수 정보
   - 주소, 법정동, 도로명, 사용승인일, 세대수, 동수, 면적별 층 분포
3. **모델 아티팩트 및 정책 (`runtime/models/public/`, `reports/`)**:
   - `model.joblib`: 직렬화된 경량 추론 전용 모델 파일
   - `plan_lock.json` 및 `september_diagnostic.json`: 모델 재현성 보장을 위한 해시 잠금 및 월별 진단 메트릭

---

## 3. 핵심 사용자 시나리오 데이터 흐름 (Data Flow)

### 3.1. 시나리오 A: 메인 홈 접속 및 실시간 시세 탐색

```mermaid
sequenceDiagram
    autonumber
    actor User as 사용자 (브라우저)
    participant Home as HomePage (React)
    participant API as FastAPI Gateway
    participant Market as Market Analytics Engine
    participant Trades as Trades Data Store (3.2만건)

    User->>Home: 메인 페이지 접속 (/)
    Home->>API: GET /api/v1/summary
    API->>Market: summary() 호출
    Market->>Trades: 최근 5개월 월별 데이터 및 모델 검증 지표 슬라이싱
    Trades-->>Market: 필터링된 데이터셋 반환
    Market-->>API: Summary 모델 객체 (trade_count, monthly_points, model)
    API-->>Home: 200 OK (JSON 응답)
    Home->>Home: 통계 카운터 렌더링 (32,128건, 692건, ±1,330만원)<br/>인터랙티브 5개월 막대 차트 생성
    Home-->>User: 대시보드 화면 표출
```

### 3.2. 시나리오 B: 빠른 단지 검색 및 AI 시세 예측

```mermaid
sequenceDiagram
    autonumber
    actor User as 사용자
    participant Search as 빠른 검색바 (Home)
    participant Predict as 예측 페이지 (/predict)
    participant API as FastAPI Gateway
    participant Ensemble as 앙상블 예측 엔진
    participant Model as model.joblib

    User->>Search: "지웰" 입력
    Search->>API: GET /api/v1/ensemble/apartments?q=지웰
    API-->>Search: 검색된 단지 목록 반환 (신영지웰시티1차 등)
    User->>Search: 단지 클릭 ("신영지웰시티1차")
    Search->>Predict: sessionStorage 단지 캐싱 후 #/predict 이동
    Predict->>API: GET /configurations (해당 단지의 실거래 면적/층 목록)
    API-->>Predict: 면적/층 인벤토리 반환
    User->>Predict: 84.9㎡ 선택, 15층 선택 $\rightarrow$ "예측하기" 클릭
    Predict->>API: POST /api/v1/ensemble/predictions (apartment_id, area, floor)
    API->>Ensemble: predict() 실행
    Ensemble->>Model: 피처 벡터 주입 및 추론 실행
    Model-->>Ensemble: 점 추정가 및 과거 오차 범위 산출
    Ensemble-->>API: Prediction 결과 반환
    API-->>Predict: 200 OK (예상가 6억 2,000만원, 오차 범위 5억 9천 ~ 6억 5천)
    Predict-->>User: 예측 결과 카드 및 신뢰 구간 시각화
```

---

## 4. 비기능적 요구사항 및 신뢰성 보장 전략

1. **단일 오리진 통합 호스팅**:
   - 프론트엔드와 백엔드가 `8012` 단일 포트에서 오리진 분리 없이 구동되어 CORS 이슈가 원천 차단됩니다.
2. **네트워크 탄력성 및 취소 보장**:
   - 모든 프론트엔드 API 클라이언트는 `AbortController`를 내장하여 사용자가 입력값을 변경하거나 페이지를 이탈하면 진행 중이던 백그라운드 fetch를 즉시 취소하여 브라우저 리소스를 보호합니다.
3. **투명한 에러 핸들링**:
   - 서버 내부 traceback이나 raw 에러 메시지를 클라이언트에 노출하지 않고, 사전에 정의된 친절한 비즈니스 에러 코드(`invalid_input`, `insufficient_own_history`, `market_unavailable`)로 매핑하여 일관된 사용자 경험을 제공합니다.
4. **결정론적 모델 재현성 (Reproducibility)**:
   - 모든 훈련 파이프라인과 데이터셋, 모델 파라미터는 `sha256` 해시 및 `plan_lock.json`으로 잠금 처리되어 동일한 입력에 대해 검증 가능한 결과만을 산출합니다.
