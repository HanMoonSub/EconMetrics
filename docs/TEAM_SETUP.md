# clone/pull로 동일 모델과 자료 사용

현재 웹 예측은 청주 4개 구 공개용 모델 `cheongju-public-20261112-v1`(`/api/v1/ensemble/*`)이다. 모델 파일은 `runtime/models/public/model.joblib`(Git LFS), 거래 자료는 `runtime/data/trades_cheongju.csv`로 저장소에 들어 있어 별도 전달이나 개인 폴더 경로 지정은 필요 없다. 예전 흥덕구 모델(`school-bus-residual-20261106-v1`)도 로컬 실행에서는 계속 불러오지만 화면은 더 이상 쓰지 않는다.

**2026-11-12 모델 변경 후:** 설치·실행 명령은 그대로다. `git pull` 뒤 아래 "이후 업데이트"처럼 설치 스크립트를 한 번 다시 실행하면 새 모델(67MB)을 받고 화면을 다시 빌드한다. 점검 결과에 `READY public_model cheongju-public-20261112-v1`이 나오면 된다. 새 clone + Python 3.13.6 환경에서 점검 통과와 예측 가격 일치(345건)를 확인했다. Windows 3.13.17은 아직 직접 확인하지 않았다.

## 최초 한 번

- Windows Python **3.13.6 또는 3.13.17 일반 64-bit**. 이미 3.13.17이 설치됐다면 그대로 사용한다. [3.13.17 공식 설치 파일](https://www.python.org/downloads/release/python-31317/). macOS는 기존 3.13.6을 유지한다. 모든 3.13 패치를 일괄 허용하는 것은 아니다.
- Git과 [Git LFS](https://git-lfs.com/) 설치. 설치 후 `git lfs install`을 한 번 실행한다.
- Node는 `frontend/package.json`의 버전 조건을 따른다.

```powershell
git clone https://github.com/HanMoonSub/EconMetrics.git
cd EconMetrics
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/setup_windows.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/run_windows.ps1
```

이미 clone한 팀원은 `git pull origin main` 후 위 설치·실행 명령을 사용한다. 기존 Python 3.13.17·3.15나 `.venv313`을 삭제할 필요는 없다. 설치 스크립트는 `.venv-econmetrics`를 따로 만들고 Python을 직접 지정하므로 가상환경 활성화는 필요 없다. 여러 Python 중 지원하지 않는 버전이 선택될 때만 지원 버전의 실제 실행 경로를 지정한다.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/setup_windows.ps1 -PythonExe "C:\Python31317\python.exe"
```

브라우저는 **http://127.0.0.1:8012/**. 서버 터미널을 계속 켜둔다. 5173은 별도의 프론트 개발 서버 주소다.

## 이후 업데이트

```powershell
git pull
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/setup_windows.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/run_windows.ps1
```

Git LFS가 설정된 PC는 clone/pull 때 큰 모델과 원본도 같은 커밋 버전으로 받는다. 설치 스크립트도 `git lfs pull`을 실행해 포인터만 남은 경우를 복구한다. Python 패키지·프론트 의존성·빌드를 새 코드와 맞추려면 업데이트 후 설치 스크립트를 재실행한다. `.venv`·`node_modules`·인증키는 공유하지 않고 각 PC에서 준비한다.

## macOS

```sh
git lfs install
git clone https://github.com/HanMoonSub/EconMetrics.git
cd EconMetrics
ECONMETRICS_PYTHON=/path/to/python3.13.6 ./scripts/setup_local.sh
./scripts/run_demo.sh
```

`ECONMETRICS_PYTHON`은 실제 3.13.6 경로로 바꾼다. 이미 해당 버전이 기본 `python3`이면 생략할 수 있다.

## 포함 자료와 검사

- `.work/`의 선택된 공개 거래 스냅샷·정제 CSV·검토 기록과 `outputs/`의 고정 모델. 원래 검증 계약의 경로·해시를 유지한다.
- `runtime/models/spatial/model.joblib`: 현재 학교·버스 모델.
- `runtime/spatial/trades_with_spatial_features.csv`: 같은 공간 파생 CSV.
- `runtime/sources/navigation_202609_full.7z`: 2026-11-12부터 저장소에서 제외했다. 웹 실행과 공개용 모델은 이 파일이 필요 없다. 청주 거래 자료를 처음부터 다시 만들 때(`cheongju_expansion_20261109.py`)만 필요하며, 소유자 PC에만 둔다.

무작정 `.work` 전체를 추가하지 않고 `docs/publication_allowlist.json`에 고정한 파일만 추적한다. 가상환경·키·개인 문서·미래 거래 정답·기존 사전예측 원장은 포함하지 않는다. 기존 Git 제외 규칙이 남아 있어도 이미 추적한 파일의 수정은 Git이 계속 추적한다.

누락·LFS 포인터·Python/패키지 버전·원본 해시를 검사하고 실패 시 정확한 항목을 표시하며 서버 실행을 중단한다. 줄바꿈만 다른 파일은 원래 해시와 일치하는 LF/CRLF 변환인 경우에만 복원한다. 다른 모델이나 예제 가격으로 바꾸지 않는다.

```powershell
.\.venv-econmetrics\Scripts\python.exe scripts/team_runtime.py check --repair-line-endings --load-model
```

다른 위치의 동일 모델을 명시적으로 사용할 때만 `ECONMETRICS_SPATIAL_BUNDLE` 또는 `run_windows.ps1 -SpatialBundle`을 사용한다. 기본값은 이제 저장소 안의 모델이다. 현재 팀 공유 지시와 이전 자료 처리 기록은 [자료 취급 기록](LOCATION_DATA_HANDLING.md)에 구분해 기록한다. 실제 제공기관 약정 검토가 완료됐다는 의미로 기록하지 않는다.

## Python 패치 버전 호환성

학습 당시 Python 3.13.6 기록과 모델·입력 해시는 바꾸지 않는다. 원래 학습/검증 도구는 그대로 보존하며, 현재 웹의 별도 로더가 명시적으로 지원하는 Windows 패치 버전만 허용한다. 실제 Python 버전을 3.13.6으로 위장하지 않으며 scikit-learn·NumPy·pandas·joblib 버전 일치, 원본/가중치 해시, 입력·직렬화 검사는 유지한다. `scripts/check_python_compatibility.py`는 3.13.6에서 만든 611개 기준 응답과 예측 415개를 동일한 고정 날짜로 대조한다. 이것은 호환성 검사이며 실제 미래 거래 성능 검증은 아니다.

[포함 파일 설명](../runtime/README.md) · [현재 모델](SPATIAL_WEB_MODEL.md)
