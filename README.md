# EconMetrics

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.13-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/scikit--learn-1.6.1-F7931E?style=flat-square&logo=scikitlearn&logoColor=white" alt="scikit-learn">
  <img src="https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI">
  <img src="https://img.shields.io/badge/React-19-61DAFB?style=flat-square&logo=react&logoColor=black" alt="React">
  <img src="https://img.shields.io/badge/Vite-8-646CFF?style=flat-square&logo=vite&logoColor=white" alt="Vite">
  <img src="https://img.shields.io/badge/Git_LFS-F64935?style=flat-square&logo=git&logoColor=white" alt="Git LFS">
</p>

<p align="center">
  <b>공공 실거래 데이터로 예측하는 청주시 아파트 매매가격</b>
</p>

<p align="center">
  <img src="docs/images/demo/home_hero.jpg" alt="EconMetrics 홈 화면" width="800">
</p>

<p align="center">
  <a href="#-모델-평가"><b>📈 모델 평가</b></a> |
  <a href="#-빠른-시작"><b>🚀 빠른 시작</b></a> |
  <a href="docs/MODEL_LITERATURE_REVIEW.md"><b>📖 문헌 검토</b></a> |
  <a href="docs/API_SPEC.md"><b>🔌 API 명세</b></a>
</p>

단지와 전용면적·층을 고르면, 그 단지의 과거 실거래를 기준가로 삼아 **Random Forest + Gradient Boosting 앙상블**이 예상 매매가격과 가격 범위를 알려 주는 웹 서비스입니다. 학습에 쓰지 않은 2026년 10월 실거래 782건에서 **평균 오차율 5.74%**, 예측의 **83.0%가 실제 가격 ±10% 이내**였습니다.

## 📌 목차

- [🚀 빠른 시작](#-빠른-시작) — 설치 스크립트 한 번으로 모델·화면 실행
- [🏛 시스템 아키텍처](#-시스템-아키텍처) — 학습 파이프라인과 웹 서비스 구성
- [🖥 주요 기능](#-주요-기능) — 홈 · 가격 예측 · 집값 랭킹
- [📚 데이터](#-데이터) — 국토교통부 실거래가, K-apt 등 공공데이터
- [🏗 모델 구조](#-모델-구조) — 기준가 → 두 트리 모델 → 평균
- [🧪 학습·검증 방식](#-학습검증-방식) — 시점 분리 검증, 30일 신고 지연 반영
- [📈 모델 평가](#-모델-평가) — 10월 사전 등록 평가, 구별 결과, 선행 연구 비교
- [🔌 API](#-api) — FastAPI 엔드포인트
- [📁 프로젝트 구조](#-프로젝트-구조)
- [⚠️ 한계](#️-한계)
- [📬 팀 구성](#-팀-구성)
- [📝 참고 문헌](#-참고-문헌) — 논문, 공공데이터, 기술 문서

## 🚀 빠른 시작

**필요한 것**: Python 3.13.6 (Windows는 3.13.17도 가능), [Git LFS](https://git-lfs.com/), Node.js 20.19+ 또는 22.12+

```bash
git clone https://github.com/HanMoonSub/EconMetrics.git
cd EconMetrics
```

**macOS / Linux**

```bash
./scripts/setup_local.sh
```

```bash
./scripts/run_demo.sh
```

**Windows PowerShell**

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/setup_windows.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/run_windows.ps1
```

브라우저에서 **http://127.0.0.1:8012/** 를 엽니다. 실행 스크립트가 화면을 빌드하고 모델·자료 해시를 점검한 뒤 API와 화면을 함께 띄웁니다. `READY public_model cheongju-public-20261112-v1`이 출력되면 정상입니다.

<details>
<summary><b>프론트엔드 개발 서버 · 테스트</b></summary>

```bash
cd frontend && npm ci && npm run dev -- --port 5173
```

개발 서버(5173)는 API 요청을 모델 서버(8012)로 전달합니다.

```bash
python -m pip install -r backend/requirements-dev.txt
python -m unittest discover -s backend/tests -p 'test_*.py'
```

```bash
npm --prefix frontend test
```

자세한 내용: [팀원 설치·실행 안내](docs/TEAM_SETUP.md) · [프론트엔드 안내](frontend/README.md) · [백엔드 안내](backend/README.md)

</details>

## 🏛 시스템 아키텍처

<p align="center">
  <img src="docs/images/demo/architecture.png" alt="EconMetrics 서비스 아키텍처" width="900">
</p>

| **React** | **FastAPI** | **scikit-learn** | **Git LFS** |
| --- | --- | --- | --- |
| 홈·예측·랭킹 화면<br>React 19, Vite 8, Recharts | 예측·시장·랭킹 REST API<br>Pydantic 입력 검증 | RF·GB 학습과 추론<br>pandas, NumPy, SciPy | 서비스 모델(67MB)과<br>대용량 자료 버전 관리 |

## 🖥 주요 기능

<p align="center">
  <img src="docs/images/demo/predict_demo.gif" alt="단지 검색부터 예상 가격까지 시연" width="800">
  <br>
  <sub>단지 검색 → 면적·층 선택 → 오늘 기준 예상가와 실거래가 추이</sub>
</p>

<table>
  <tr>
    <td align="center" width="50%"><img src="docs/images/demo/predict_result.png" alt="예측 결과 화면"><br><b>🔮 가격 예측</b><br><sub>예상가, 오차 범위, 최근 실거래가와 비교, 24개월 추이</sub></td>
    <td align="center" width="50%"><img src="docs/images/demo/predict_select.png" alt="면적과 층 선택 화면"><br><b>📐 조건 입력</b><br><sub>실제 거래 자료에서 확인된 면적·층만 선택</sub></td>
  </tr>
  <tr>
    <td align="center" width="50%"><img src="docs/images/demo/home_story.jpg" alt="홈 화면 스크롤 스토리"><br><b>🏠 홈</b><br><sub>스크롤에 따라 재생되는 영상 속 중개인이 대표 단지 시세를 소개</sub></td>
    <td align="center" width="50%"><img src="docs/images/demo/ranking.png" alt="집값 랭킹 화면"><br><b>🏆 집값 랭킹</b><br><sub>동별 가격순·가격변동순·거래량순 단지 순위와 월별 추이</sub></td>
  </tr>
  <tr>
    <td align="center" colspan="2"><img src="docs/images/demo/home_data.jpg" alt="홈 화면 데이터 소개 영역" width="80%"><br><b>📊 검증 데이터</b><br><sub>학습 실거래 건수, 최근 거래량, 모델 평균 오차를 홈에서 공개</sub></td>
  </tr>
</table>

- **디자인**: 홈 영상의 저녁 주택 분위기에 맞춘 밤색·황동·트래버틴 아이보리 톤, 제목은 Hahmlet 세리프체

- **대상**: 충청북도 청주시 4개 구(상당·서원·흥덕·청원), 601개 단지 중 최근 1년 거래 3건 이상인 **453개 단지**
- **가격 단위**: 만 원. 가격 범위는 보장 구간이 아니라 **과거 오차를 기준으로 한 범위**입니다.
- **1년·3년 뒤 참고 범위**: 2006년 이후 청주 시세 변동 폭을 오늘 예상가에 적용한 범위입니다. 과거 시점 검증에서 1년 뒤 82.9%, 3년 뒤 87.9%가 범위에 들었지만, 급등락기에는 절반 정도로 떨어졌습니다. 예측이 아닌 참고용입니다. [근거](docs/LONG_HORIZON_RANGES.md)

## 📚 데이터

| 자료 | 제공 | 용도 |
| :--- | :--- | :--- |
| [아파트 매매 실거래가 상세 자료](https://www.data.go.kr/data/15126468/openapi.do) | 국토교통부 | 가격·면적·층·건축연도, 기준가·월별 시세지수 |
| [공동주택 단지 목록](https://www.data.go.kr/data/15057332/openapi.do) · [기본 정보](https://www.data.go.kr/data/15058453/openapi.do) | 국토교통부 K-apt | 세대수·동 수·최고층, 단지 연결 |
| [건축HUB 건축물대장](https://www.data.go.kr/data/15134735/openapi.do) | 국토교통부 | 단지 식별 검토 |
| [행정표준코드관리시스템](https://www.code.go.kr) | 행정안전부 | 법정동 코드 |

| 학습 | 설정 선택 | 진단 | 최종 평가 |
| :---: | :---: | :---: | :---: |
| 2024-01 ~ 2026-08<br>**31,436건** | 2025-07 ~ 2026-06<br>12,223건 | 2026-09<br>674건 | 2026-10<br>**773건** |

- 해제 거래는 빼고, 단지 식별이 충돌하는 거래는 따로 격리합니다.
- API 인증키는 저장소에 넣지 않습니다. 수집할 때 숨김 입력이나 `MOLIT_SERVICE_KEY` 환경변수로 넘깁니다.
- 주소 좌표와 학교·버스 거리는 이용 조건 때문에 공개 모델에서 뺐습니다. 좌표를 넣은 모델과의 10월 오차율 차이는 0.04%p였습니다. [자료 취급 기준](docs/LOCATION_DATA_HANDLING.md)

## 🏗 모델 구조

집값을 처음부터 맞히지 않습니다. **단지 시세를 기준가로 잡고, 실제 가격이 기준가보다 몇 % 높거나 낮을지를 예측**합니다.

```mermaid
flowchart LR
    T[단지 과거 실거래<br/>조회일 30일 전까지] --> A1[기준가 A<br/>단지 1년 ㎡당 중위가 × 면적]
    T --> A2[기준가 B<br/>같은 평형 과거가 × 월별 시세지수]
    A1 --> RF[Random Forest<br/>실거래 / 기준가]
    A2 --> GB[Gradient Boosting<br/>log 실거래 / 기준가]
    RF --> E[1:1 평균<br/>최종 예상가]
    GB --> E
```

| 구성 모델 | 기준가 | 예측 대상 | 설정 | 개발 구간 오차율 |
| :--- | :--- | :--- | :--- | ---: |
| 🌲 Random Forest | 단지 최근 1년 ㎡당 중위가 × 면적 | 비율 | 트리 300개 | 5.68% |
| 🔥 Gradient Boosting | 같은 평형(±3㎡) 과거 거래를 시세지수로 시점 보정 | 로그 비율 | 600회, 학습률 0.03 | 5.48% |
| ⭐ **평균 앙상블** | | | | **5.35%** |

입력 변수는 면적·층·건축연도, 단지·평형 거래 수와 시세, 동·청주 시세, 시세지수 추세, K-apt 세대수·동 수·최고층 등입니다. 기준가 설계는 유사 자기비교법(Choi & Yi, 2021)을, 두 모델 평균은 앙상블 AVM 연구(Hong & Kim, 2022)를 근거로 했습니다.

## 🧪 학습·검증 방식

- **시점 분리**: 설정을 고를 때는 2025-07 ~ 2026-06을 달마다 나눠, 그 달보다 이전 거래로만 학습하고 그 달을 맞혔습니다.
- **신고 지연 반영**: 실거래는 계약 후 30일 안에 신고되므로 **예측 시점보다 30일 이상 지난 거래만 참조**합니다.
- **사전 등록**: 모델·평가 규칙을 먼저 잠그고(2026-11-12) 10월 자료를 수집해 **한 번만** 채점했습니다. 결과를 보고 모델을 고치지 않았습니다.
- **채택하지 않은 실험**: 기준금리, 개발 사업 이벤트, 인근 유사 단지 비교사례는 개선이 미미해 넣지 않았습니다.

## 📈 모델 평가

**2026년 10월 실거래 782건** (적용 범위 97.6%, 310개 단지 · 11/30 이후 늦게 신고된 거래까지 포함한 확정 평가)

| 모델 | 평균 오차율 ↓ | 중위 오차율 ↓ | ±5% ↑ | ±10% ↑ | ±20% ↑ | MAE(만 원) ↓ |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| ⭐ **EconMetrics 앙상블** | **5.74%** | **4.02%** | **59.7%** | **83.0%** | **97.3%** | **1,219** |
| 기존 방식 RF (단일) | 6.13% | 4.06% | 56.7% | 81.3% | 96.2% | 1,317 |
| 단순 기준가 | 7.48% | 5.07% | 49.7% | 75.8% | 92.5% | 1,921 |

**구별 결과**

| 구 | 건수 | 오차율 | ±10% |
| :--- | ---: | ---: | ---: |
| 상당구 | 167 | 5.28% | 83.8% |
| 서원구 | 181 | 6.41% | 79.0% |
| 흥덕구 | 265 | 5.39% | 86.8% |
| 청원구 | 169 | 6.02% | 80.5% |

**선행 연구와 비교**

| 연구 | 자료·평가 방식 | 기존 모델 | 개선 모델 |
| :--- | :--- | ---: | ---: |
| Choi & Yi (2021) | 국내 아파트, 무작위 분할 | 헤도닉 24~36% | 유사 자기비교 5.9~7.5% |
| Hong, Choi & Kim (2020) | 서울 강남구, 무작위 분할 | OLS 약 20% | RF 약 5.5% |
| Hong & Kim (2022) | 서울 5.7만 건 | 회귀 11.7% | ML 5개 평균 4.5% |
| **EconMetrics** | **청주 4개 구, 미래 시점 평가** | 단순 기준가 7.48% | **앙상블 5.74%** |

선행 연구 대부분은 무작위 분할로 평가했기 때문에, 처음 보는 미래 거래를 맞힌 우리 결과와 순위를 바로 매길 수는 없습니다. IAAO 비율 검증 기준(COD 5~15, PRD 0.98~1.03)도 충족합니다(9월 COD 5.89, PRD 1.009).

[평가 원본](reports/cheongju_public_20261112/README.md) · [모델 문헌 검토](docs/MODEL_LITERATURE_REVIEW.md) · [발표 대본](docs/MODEL_PRESENTATION_SCRIPT.md)

## 🔌 API

| 메서드 | 경로 | 설명 |
| :---: | :--- | :--- |
| `GET` | `/api/v1/ensemble/model` | 모델 버전·조회일·참조 기간 |
| `GET` | `/api/v1/ensemble/apartments` | 예측할 수 있는 단지 목록 |
| `GET` | `/api/v1/ensemble/apartments/{id}/configurations` | 단지별 평형·층 선택지 |
| `POST` | `/api/v1/ensemble/predictions` | 예상가·가격 범위 |
| `GET` | `/api/v1/apartments/{id}/trend` | 단지 실거래가 추이 |
| `GET` | `/api/v1/summary` · `/api/v1/market/trend` | 청주 시장 요약·추이 |
| `GET` | `/api/v1/rankings` · `/api/v1/rankings/filters` | 단지 랭킹·필터 |

```bash
curl -X POST http://127.0.0.1:8012/api/v1/ensemble/predictions \
  -H "Content-Type: application/json" \
  -d '{"apartment_id": "<단지 ID>", "area": 84.9, "floor": 10}'
```

응답에는 `predicted_price`(만 원), `price_ranges`(80%·90% 범위와 9월 실제 포함률), 같은 면적 최근 실거래 중앙값, `future_ranges`(1년·3년 뒤 참고 범위와 과거 검증 포함률)가 들어 있습니다. 거래 이력이 부족한 단지는 `409`, 모델을 불러오지 못하면 `503`을 반환합니다. 전체 명세: [API_SPEC](docs/API_SPEC.md) · [OpenAPI](docs/redesign_handoff/openapi.json)

## 📁 프로젝트 구조

```text
EconMetrics/
├── backend/            # FastAPI 앱(web.py), 앙상블 추론, 시장·랭킹 API, 테스트
├── frontend/           # React + Vite (home · predict · ranking)
├── model_training/     # 수집·정제·학습·평가 스크립트
├── runtime/            # 서비스용 모델(Git LFS)·거래 자료·매니페스트
├── data/               # 외부 원본 스냅샷, 단지 식별 검토 자료
├── scripts/            # 설치·실행·수집·점검 스크립트
├── reports/            # 실험·검증 보고서
└── docs/               # API 명세, 모델·자료 문서
```

## ⚠️ 한계

- **과거 거래가 있어야 예측할 수 있습니다.** 최근 1년 거래가 3건 미만인 단지(601개 중 148개)는 예측하지 않습니다. 인근 단지 시세로 대신 추정하면 오차율이 15.7%까지 커져서 쓰지 않았습니다.
- 같은 단지·평형·달에 거래된 집끼리도 가격이 평균 3.7% 차이 나므로, 남은 오차의 상당 부분은 거래 자체의 편차입니다.
- 9월 기준 80% 가격 범위에 실제 거래가 든 비율은 75.4%로, 범위가 명목보다 약간 좁습니다.
- 저가는 약간 높게, 고가는 약간 낮게 예측하는 약한 경향이 있습니다.
- 예측값은 추정치이며 실제 거래가격을 보장하지 않습니다. 모델 변수의 영향을 인과효과로 해석하지 않습니다.

## 📬 팀 구성

<div align="center">

| 이름 | 역할 | 담당 |
| :---: | :--- | :--- |
| **한문섭** (팀장) | ML 모델 개발·서빙, 데이터 전처리, 웹 디자인 | 데이터 수집·정제, 모델 학습·평가, 예측 API, 홈 스크롤 영상, 사이트 디자인 개편 |
| **강인성** | 웹 구축, 문서 정리 | UI 구현, 결과 시각화 컴포넌트 |
| **임연재** | 웹 구축 | UI 구현, 결과 시각화 컴포넌트 |
| **김세훈** | 웹 구축, 문서 정리 | UI 구현, 결과 시각화 컴포넌트 |

</div>

## 📝 참고 문헌

**아파트 가격 예측 모델**

| # | 논문 | 이 프로젝트에 반영한 내용 |
| :---: | :--- | :--- |
| 1 | Hong, Choi & Kim (2020). *A house price valuation based on the random forest approach: The mass appraisal of residential property in South Korea*. IJSPM 24(3) | 국내 아파트 RF 오차율(약 5.5%) 비교 기준 |
| 2 | Kim, Choi & Yi (2020). *Applying comparable sales method to the automated estimation of real estate prices*. Sustainability 12(14) | 인근 유사 단지 비교사례 실험 |
| 3 | Choi & Yi (2021). *Computational valuation model of housing price using pseudo self comparison method*. Sustainability 13(20) | 같은 평형 과거가를 시점 보정한 GB 기준가 |
| 4 | Hong & Kim (2022). *Combination of machine learning-based automatic valuation models for residential properties in South Korea*. IJSPM 26(5) | RF + GB 평균 앙상블 |
| 5 | Chun, Lee & Lee (2025). *Predicting housing price in Seoul using explainable AI (XAI) and machine learning*. KSII TIIS 19(4) | ㎡당 가격 기준 목표, 주요 변수 |
| 6 | Stang, Krämer, Nagl & Schäfers (2022). *From human business to machine learning — methods for automating real estate appraisals*. Z. Immobilienökonomie | 확장 창 시점 검증, MdAPE·±5%·±20% 지표 |

**이론·평가 기준**

| # | 논문 | 이 프로젝트에 반영한 내용 |
| :---: | :--- | :--- |
| 7 | Rosen (1974). *Hedonic prices and implicit markets*. Journal of Political Economy 82(1) | 면적·층·연식 변수의 근거 |
| 8 | Bailey, Muth & Nourse (1963). *A regression method for real estate price index construction*. JASA 58 | 반복매매 기반 월별 시세지수 |
| 9 | Case & Shiller (1989). *The efficiency of the market for single-family homes*. AER 79(1) | 시세지수 추세(모멘텀) 변수 |
| 10 | Basu & Thibodeau (1998). *Analysis of spatial autocorrelation in house prices*. JREFE 17(1) | 동 중위가 등 공간 변수 |
| 11 | Bourassa, Cantoni & Hoesli (2010). *Predicting house prices with spatial dependence*. JRER 32(2) | 구·동·단지 하위시장 처리 |
| 12 | Antipov & Pokryshevskaya (2012). *Mass appraisal of residential apartments: An application of random forest*. ESWA 39(2) | RF 대량 평가, 구간별 오차 진단 |
| 13 | Mullainathan & Spiess (2017). *Machine learning: An applied econometric approach*. JEP 31(2) | 별도 검증 표본, 인과 해석 금지 |
| 14 | Kok, Koponen & Martínez-Barbosa (2017). *Big data in real estate? From manual appraisal to automated valuation*. JPM 43(6) | 가격 범위(불확실성) 제공 |
| 15 | IAAO. *Standard on Ratio Studies* | COD·PRD·PRB 비율 검증 |

**기술 문서**

| # | 프로젝트 | 설명 |
| :---: | :--- | :--- |
| 1 | [`scikit-learn`](https://scikit-learn.org/1.6/modules/generated/sklearn.ensemble.RandomForestRegressor.html) | RandomForest·GradientBoosting, [데이터 누수 주의사항](https://scikit-learn.org/1.6/common_pitfalls.html) |
| 2 | [`FastAPI`](https://fastapi.tiangolo.com/) | 예측 API 서버 |
| 3 | [`Vite`](https://vite.dev/guide/) · [`Recharts`](https://recharts.org/) | 프론트엔드 빌드·차트 |
| 4 | [`Git LFS`](https://git-lfs.com/) | 모델 파일 버전 관리 |
