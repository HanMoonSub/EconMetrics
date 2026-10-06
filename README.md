# EconMetrics

**공공 실거래 데이터로 추정하는 청주시 흥덕구 아파트 매매가격**

EconMetrics는 전용면적, 층, 건축년도를 입력하면 예상 매매가격을 제공하는 머신러닝 기반 웹 서비스입니다. 국토교통부의 아파트 매매 실거래 데이터를 활용하며, 데이터 수집과 분석부터 회귀모델 학습, API 서빙, 웹 화면까지 하나의 흐름으로 연결합니다.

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
| 데이터 기간 | 수집 기준 최근 12개월 |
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
        F[브라우저 입력 폼] -->|POST /predict| G[FastAPI]
        G --> H[모델 추론]
        H -->|예측 가격 반환| F
    end

    E -->|서버 시작 시 로드| H
```

학습과 서비스 추론을 분리합니다. Google Colab에서 학습한 모델을 파일로 저장하고, FastAPI 서버가 시작할 때 불러와 예측 요청을 처리합니다.

## 기술 스택

| 영역 | 기술 |
| --- | --- |
| 프론트엔드 | HTML5, CSS3, JavaScript, Fetch API |
| 백엔드 | Python 3.10+, FastAPI, uvicorn |
| 데이터 수집 | requests, xml.etree.ElementTree |
| 데이터 처리 | pandas, NumPy |
| 시각화 | Matplotlib |
| 머신러닝 | scikit-learn |
| 모델 저장 | joblib |
| 학습 환경 | Google Colab |

## 데이터

[국토교통부 아파트 매매 실거래가 자료](https://www.data.go.kr/data/15126469/openapi.do)를 사용합니다. API는 계약년월과 지역 코드를 기준으로 거래 내역을 조회하며, XML 형식으로 응답합니다.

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

각 월의 전체 페이지를 수집하고 CSV로 저장해 분석과 학습에 재사용합니다. `202509`는 파라미터 형식 예시이며, 데이터 범위는 수집 기준 최근 12개월입니다. 수집일과 대상 계약월을 함께 기록하고, 지역 코드는 [행정표준코드관리시스템](https://www.code.go.kr)에서 확인합니다.

인증키는 저장소와 공유 노트북에 포함하지 않습니다. 데이터 수집 시 공공데이터포털의 이용 조건과 호출 한도를 따릅니다.

## 모델링

### 데이터 처리

1. 월별 API 응답을 하나의 거래 데이터셋으로 통합합니다.
2. 거래금액의 쉼표를 제거하고 금액·면적·층·건축년도를 숫자형으로 변환합니다.
3. 결측치, 중복, 거래 취소·정정 여부를 확인하고 이상치 처리 기준을 적용합니다.
4. 면적·층·연식별 가격 분포를 분석합니다.
5. 입력 변수와 목표 변수를 분리해 학습 데이터로 구성합니다.

### 학습 및 평가

| 항목 | 구성 |
| --- | --- |
| 입력 `X` | 전용면적, 층, 건축년도 |
| 목표 `y` | 거래금액(만원) |
| 기본 모델 | `LinearRegression` |
| 비교 모델 | `RandomForestRegressor` |
| 데이터 분할 | 학습 80% / 평가 20%, `train_test_split` |
| 평가 지표 | RMSE, R² |
| 모델 파일 | `model.pkl`, joblib으로 저장 |

**RMSE**는 예측 오차를 거래금액과 같은 만원 단위로 나타내며, 큰 오차에 더 민감합니다. **R²**는 가격 변동에 대한 모델의 설명력을 나타냅니다.

학습과 추론에서 입력 변수의 이름·순서·전처리를 일치시킵니다. 무작위 분할을 통한 평가는 동일한 데이터 범위에서의 예측 성능을 측정하며, 미래 거래에 대한 성능은 거래일 기준의 별도 검증이 필요합니다.

## API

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

```text
EconMetrics/
├── README.md
├── docs/
│   ├── prototype.html
│   ├── DEVELOPMENT_PLAN.md          # 개발 계획
│   └── images/
│       ├── prototype-preview.png   # README 미리보기
│       └── eda_overview.png        # 데이터 분석 그래프
│
├── backend/
│   ├── main.py                     # FastAPI 앱 및 예측 API
│   ├── model.pkl                   # 학습된 랜덤 포레스트 모델
│   ├── metadata.json               # 입력 항목·단위·학습 조건·버전
│   └── requirements.txt            # 백엔드 의존성
│
├── frontend/
│   ├── index.html                  # 입력 폼과 결과 화면
│   ├── style.css                   # 화면 스타일
│   └── script.js                   # 예측 API 호출·결과 표시
│
└── model_training/
    ├── 00_data_collection.ipynb     # 실거래 데이터 수집
    ├── 01_data_preprocessing.ipynb  # 해제 거래 제외·형식 정리
    ├── 02_data_analysis_model_training.ipynb
    │                               # 데이터 분석·학습·평가·저장
    ├── prepare_data.py             # 전처리용 Python 스크립트
    │
    ├── data/
    │   ├── apt_trade_heungdeok_raw.csv
    │   │                           # 수집 원본 4,872행
    │   ├── apt_trade_heungdeok_clean.csv
    │   │                           # 전처리 결과 4,666행
    │   ├── apt_trade_heungdeok_cancelled.csv
    │   │                           # 제외한 해제 거래 206행
    │   ├── monthly_summary.csv     # 월별 수집 건수·성공 여부
    │   └── raw_xml/                # API 원본 응답
    │
    └── results/
        └── model_v1/
            ├── model_comparison.csv # 세 모델 성능 비교
            └── test_predictions.csv # 평가 거래별 예측·오차
```

## 실행 방법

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

### 2. 데이터 수집 및 모델 학습

공공데이터포털에서 인증키를 발급받고, Google Colab에서 다음 노트북을 순서대로 실행합니다.

1. `model_training/collect_data.ipynb` — 인증키와 조회 기간을 설정하고 실거래 데이터를 수집합니다.
2. `model_training/train_model.ipynb` — 수집 데이터를 정제하고 모델을 학습·평가합니다.

생성된 `model.pkl`을 `backend/`에 배치합니다. 모델을 저장한 학습 환경과 백엔드의 scikit-learn·joblib 버전을 일치시킵니다.

### 3. 백엔드 실행

```bash
cd backend
python -m uvicorn main:app --reload --port 8000
```

API 주소는 `http://localhost:8000`입니다. FastAPI의 기본 자동 문서 설정을 사용하는 경우 [Swagger UI](http://localhost:8000/docs)에서 요청을 확인할 수 있습니다.

### 4. 프론트엔드 실행

별도 터미널에서 저장소 루트를 기준으로 실행합니다.

```bash
python -m http.server 5500 --directory frontend
```

[로컬 웹 화면](http://localhost:5500)에 접속해 전용면적, 층, 건축년도를 입력합니다. 프론트엔드의 예측 요청 주소를 백엔드 주소에 맞추고, 백엔드 CORS 설정에 프론트엔드 출처인 `http://localhost:5500`을 허용합니다.

## 한계와 확장 방향

세 가지 주택 특성만 사용하는 모델은 단지별 선호도, 교통, 학군, 주변 인프라 등의 차이를 충분히 설명하기 어렵습니다. 또한 흥덕구 최근 12개월의 거래에 기반하므로 다른 지역이나 시장 상황에 대한 적용에는 추가 검증이 필요합니다. 예측값은 실거래 데이터에 기반한 추정치이며 실제 거래가격을 보장하지 않습니다.

확장 방향은 다음과 같습니다.

- 단지·입지 변수 추가를 통한 설명력 개선
- 수집 기간 확대 및 거래일 기준 성능 검증
- 지역·면적·가격대별 오차 분석
- 전월세 데이터 연계를 통한 전세가율 분석

## 데이터 출처

- [공공데이터포털 — 국토교통부 아파트 매매 실거래가 자료](https://www.data.go.kr/data/15126469/openapi.do)
- [행정표준코드관리시스템 — 법정동코드](https://www.code.go.kr)
