# Python 파일로 실행하는 데이터 수집·모델 학습

기존 코랩 노트북의 로직을 명령줄에서 실행할 수 있도록 옮겼다. 노트북은 이전 실험을 확인하는 참고 자료로 유지하며, 앞으로 반복 실행은 아래 스크립트를 사용한다. `.py` 파일은 로컬 환경이나 코랩에서 모두 실행할 수 있다.

## 파일 구성

| 파일 | 역할 |
| --- | --- |
| `model_training/collect_trade_data.py` | 실거래 API 수집, 전체 페이지 점검, 월별 요약·XML 저장, 저장 XML 재실행 |
| `model_training/preprocess_data.py` | 해제 거래 분리, 형 변환, 날짜·지역·값 검증, 중복 표시 보존 |
| `model_training/train_model.py` | EDA 그래프 저장, 시간순 분할, 세 모델 비교, 오차 분석, 모델 저장·재로딩 확인 |
| `model_training/run_pipeline.py` | 기존 원본 CSV부터 전처리·분석·학습·평가까지 한 번에 실행 |
| `model_training/requirements.txt` | 실행 패키지 버전 |
| `model_training/test_python_pipeline.py` | 불완전 수집·해제 거래·잘못된 값·시간순 분할 검사 |

기존 `collect_kapt_snapshot.py`와 `match_kapt_complexes.py`는 단지 정보 수집·연결을 담당한다. 이번 전환은 기존 v1 모델을 재현하는 작업이므로, K-APT 특성을 모델 입력에 추가하지 않았다.

## 1. 환경 준비

Python 3.10 이상을 사용한다. 저장소 최상위 폴더에서 실행한다.

```bash
python3 -m venv .venv
```

macOS/Linux:

```bash
source .venv/bin/activate
```

Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
```

활성화한 환경에서 패키지를 설치한다.

```bash
python -m pip install -r model_training/requirements.txt
```

## 2. 기존 데이터로 전체 과정 실행

```bash
python model_training/run_pipeline.py
```

API 인증키나 코랩 파일 업로드 창 없이 기존 `model_training/data/apt_trade_heungdeok_raw.csv`를 사용한다. 이 파일이 없는 기존 로컬 작업 폴더에서는 `data/raw/apt_trade_heungdeok_raw.csv`를 찾아 사용한다. 다른 파일은 `--raw-csv`로 지정한다.

기본 결과는 다음과 같다. 기존 실거래 파일, `backend/model.pkl`, 기존 `model_training/results/model_v1/`은 덮어쓰지 않는다. 동일 출력 폴더로 다시 실행하면 그 폴더의 실행 결과는 갱신된다.

```text
model_training/results/model_v1_py/
├── data/
│   ├── apt_trade_heungdeok_clean.csv
│   ├── apt_trade_heungdeok_cancelled.csv
│   └── preprocessing_summary.json
├── figures/eda_overview.png
├── descriptive_statistics.csv
├── model_comparison.csv
├── test_predictions.csv
├── largest_errors.csv
├── metadata.json
└── model.pkl
```

## 3. 각 단계 따로 실행

전처리:

```bash
python model_training/preprocess_data.py
```

전처리한 새 결과로 분석·학습:

```bash
python model_training/train_model.py --source model_training/results/model_v1_py/data/apt_trade_heungdeok_clean.csv
```

`train_model.py`에 `--source`를 주지 않으면 기존 저장소의 정제 CSV를 사용한다. 기본 입력은 면적·층·건축년도, 목표는 거래금액(만원), 평가는 마지막 2개 계약월이다. 날짜는 입력 변수로 넣지 않는다. 평가 거래를 학습에 섞거나 모델 저장 전에 전체 데이터로 다시 학습하지 않는다.

다른 결과 폴더를 지정하는 예:

```bash
python model_training/run_pipeline.py --output-dir model_training/results/my_run
```

## 4. 실거래 새 수집과 저장 XML 재실행

새 수집에는 **아파트 매매 실거래가 상세 자료 API**의 사용 권한이 필요하다. K-APT 서비스 승인만으로 해당 API 사용 권한이 생기는 것은 아니다.

```bash
python model_training/collect_trade_data.py --start 202509 --end 202608
```

인증키는 숨김 입력이나 `MOLIT_SERVICE_KEY` 환경변수로 전달한다. 기본 저장 위치는 `model_training/data/collections/실행시각/`이다. 실패한 월이 있으면 완성 원본 대신 `apt_trade_heungdeok_partial.csv`를 쓰고 종료코드 1로 끝낸다. 부분 수집 자료를 자동으로 다음 학습 단계에 넘기지 않는다.

새로 받은 원본을 학습할 때는 출력된 경로를 `run_pipeline.py --raw-csv`에 지정한다.

네트워크 호출 없이 저장 XML로 수집부터 학습까지 재실행:

```bash
python model_training/run_pipeline.py --xml-dir model_training/data/raw_xml --output-dir model_training/results/xml_replay
```

XML 재실행은 새 거래 조회가 아니다. XML의 원래 수집 시각을 모르면 `collected_at`은 빈 값으로 보존한다. 수집 스크립트를 따로 실행할 때 실제 알고 있는 시각을 `--collected-at`으로 줄 수 있다.

## 5. 코랩에서 실행

코랩에서도 프로젝트 폴더를 준비하고 최상위 폴더로 이동한 뒤 다음 셀을 실행할 수 있다.

```python
%pip install -r model_training/requirements.txt
%run model_training/run_pipeline.py
```

온라인 수집 시에는 `%run model_training/collect_trade_data.py`를 사용하면 숨김 인증키 입력을 받을 수 있다. `.py` 내용을 셀에 통째로 복사하면 파일 위치를 사용하는 `__file__`가 없으므로, 파일 자체를 실행한다. 이미 수치 패키지를 불러온 코랩에서 버전을 바꿨다면 런타임을 재시작한 뒤 실행한다.

## 6. 검증 결과

2026-10-27에 지정한 패키지 환경에서 실행했다.

- 저장 XML 12개월분으로 원본 4,872행의 모든 필드를 재현했다.
- 해제 거래 206행을 분리하고, 기존 정제 CSV 4,666행과 전체 필드가 같음을 확인했다.
- 학습 4,045행(2025-09~2026-06), 평가 621행(2026-07~08)을 유지했다.
- 세 모델 비교 지표와 평가 거래별 예측이 기존 v1 결과와 허용 오차(`rtol=1e-10`, `atol=1e-8`) 내에서 일치했다.
- 랜덤 포레스트 MAE 2,861.736559만원, RMSE 5,498.478372만원, R² 0.944697833.
- 평가 621건 중 461건이 실제 가격 대비 ±10% 이내였다. 이는 약 74.2%이며 R²를 정확도 백분율로 해석하지 않는다.
- 저장·재로딩 후 예측 일치와 생성 PNG의 축·제목·배치를 확인했다.
- 검증 중 온라인 API를 호출하지 않았으므로, 실제 API 이용 권한과 실시간 서버 상태까지 검증했다는 의미는 아니다.

기계 판독 가능한 검증 기록: `model_training/results/python_conversion_validation.json`.

테스트 실행:

```bash
python -m unittest discover -s model_training -p test_python_pipeline.py -v
```
