# 공동주택 정보 파일 구조와 실행 안내

작성일: 2026-10-26 / 정리일: 2026-10-27. 기존 실거래 데이터와 모델 파일은 유지하고, 공동주택 정보 수집 코드·원본 응답·연결 결과를 추가한 구조와 실행 방법을 안내한다.

## 파일 배치

아래 경로는 모두 **EconMetrics 저장소 최상위 폴더** 기준이다. 저장소를 내려받은 경우 이미 해당 위치에 있으므로 별도 ZIP 복사 과정은 필요하지 않다.

기존 `backend/`, 프론트엔드가 있다면 해당 폴더, 기존 노트북·데이터·모델 결과는 그대로 둔다. `.gitignore`를 이미 따로 수정했다면 덮어쓰기 대신 새 제외 규칙을 합친다.

## 디렉터리 구조

`[기존]`은 공동주택 정보 연결 전에 이미 있던 파일이다.

```text
EconMetrics/
├── .gitignore                              # 추가
├── README.md                               # 기존
├── backend/                                # 기존
├── model_training/
│   ├── 00_data_collection.ipynb             # 기존
│   ├── 01_data_preprocessing.ipynb          # 기존
│   ├── 02_data_analysis_model_training.ipynb # 기존
│   ├── collect_kapt_snapshot.py             # 추가: 수집·오류 재시도
│   ├── match_kapt_complexes.py              # 추가: 주소 대조·결과 생성
│   ├── data/
│   │   └── apt_trade_heungdeok_clean.csv    # 기존: 연결 코드의 입력
│   └── results/model_v1/                   # 기존: 모델 v1 결과
├── data/
│   └── external/
│       └── kapt_20261026/
│           ├── list_page1.json             # 흥덕구 156개 단지 목록
│           ├── collection_manifest.json    # 수집 시각·정상/실패 건수
│           └── basis/
│               └── A*.json                 # 단지 기본정보 156개 파일
├── reports/
│   └── kapt_matching_20261026/
│       ├── README.md                       # 수집·연결 결과 설명
│       ├── summary.json                    # 집계·무결성 확인 결과
│       ├── trade_complex_inventory.csv     # 기존 178개 단지 식별값 기준표
│       ├── kapt_basis_snapshot.csv         # 기본정보 156개 통합표
│       ├── complex_mapping.csv             # 전체 단지 연결 결과
│       ├── complex_review.csv              # 검토 19개 + 미연결 37개
│       ├── api_errors.csv                  # 현재 오류 0건, 열 제목만 있음
│       └── trades_enriched_snapshot.csv    # 기존 거래 + 단지 특성
└── docs/
    ├── KAPT_UPLOAD_GUIDE.md                 # 이 안내
    └── PUBLIC_DATA_RESEARCH_20261026.md     # 후속 공공데이터 조사
```

기존 `model_training/data/`는 실거래 학습 원자료이고, 새 `data/external/`은 외부 단지 정보 스냅샷이다. 현재 전달에서는 기존 파일을 이동하지 않기 위해 이 배치를 사용한다. 연결 코드는 GitHub의 `model_training/data/apt_trade_heungdeok_clean.csv`를 우선 읽고, 해당 파일이 없으면 로컬 작업용 `data/processed/apt_trade_heungdeok_clean.csv`를 읽는다. 직접 경로를 지정하려면 `--source`를 사용한다.

## 실행 방법

저장소 최상위 폴더에서 실행한다. 새 코드 두 개는 Python 3.10 이상과 표준 라이브러리만 사용한다. 기존 모델 학습용 패키지와는 별개다.

이미 받은 자료로 연결 결과를 재생성하는 명령:

```bash
python3 model_training/match_kapt_complexes.py
```

정제 데이터의 위치를 직접 지정하는 명령:

```bash
python3 model_training/match_kapt_complexes.py --source model_training/data/apt_trade_heungdeok_clean.csv
```

API에서 빠진 기본정보를 수집하는 명령:

```bash
python3 model_training/collect_kapt_snapshot.py --date 20261026
```

키 입력 안내가 나오면 발급받은 일반 인증키를 입력한다. 입력은 화면에 표시되지 않으며 파일에 저장하지 않는다. 정상 파일은 다시 받지 않는다. 저장소에는 156개가 모두 들어 있어 같은 날짜로 실행하면 정상 파일을 확인하고 재사용한다. 환경변수 `MOLIT_SERVICE_KEY`로 키를 전달하는 방법도 지원하며, `.env` 자동 읽기 기능은 없다.

새 날짜의 스냅샷을 수집한 경우 연결 코드의 `--snapshot`과 `--output`도 해당 날짜에 맞게 명시한다. 기본값은 이번 전달 자료인 20261026이다.

## 이번에 포함한 결과

- 수집: K-APT 단지 목록 156개, 기본정보 156개, 오류 0건.
- 주소 기준 자동 연결: 기존 실거래 단지 식별값 178개 중 122개.
- 연결 거래: 4,666건 중 3,730건(79.9%).
- 별도 검토 19개, 미연결 37개를 자동으로 합치지 않았다.
- 과거 거래 시점에 해당 특성이 공개됐는지 검증하기 전의 현재 스냅샷이며, 모델을 새로 학습한 결과는 아니다.

## 업로드 제외 파일

`.git/`, `.work/`, `__pycache__/`, `.env` 및 실제 인증키, `outputs/`의 전달용 ZIP 등은 업로드하지 않는다. `.gitignore`에 관련 제외 규칙을 넣었다. 임시로 사용한 `/private/tmp/` 실행 파일도 전달 대상에 포함하지 않는다.

기존 모델 파일·노트북·실거래 원본은 그대로 유지한다.
