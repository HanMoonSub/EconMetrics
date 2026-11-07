# 팀원 PC에서 현재 모델 실행

현재 웹과 모델을 함께 유지한다: `spatial-trial-web-20261106-v1` /
`school-bus-residual-20261106-v1`. 모델을 바꾸거나 재학습하지 않는다.

## 필요한 세 가지

1. 이 Git 저장소의 코드·공개 참조 파일.
2. `public-runtime.zip`: Git 제외된 **공개 실거래 기반** 스냅샷·검토 기록·기존 모델의 고정 실행 자료. `scripts/team_runtime_manifest.json`의 허용 목록만 담는다.
3. **별도 이용 범위 확인 후 제공받은** 학교·버스 `model.joblib`. 원본 내비게이션DB 전체를 복사할 필요는 없다. 현재 이 모델의 GitHub 업로드·팀 전달 범위는 미확인이다. 이 문서는 전달 허가가 아니며 이 파일은 공개 ZIP에 포함하지 않는다.

**현재 상태:** 코드만 clone하거나 2번 ZIP만 복원하면 실제 공간 예측은 아직 준비되지 않는다. 3번의 이용 범위 확인·승인된 전달이 남아 있다. 사전 검사가 이를 명시적으로 차단한다. 다른 모델이나 예제 가격으로 대체하지 않는다.

## Windows 최초 설정

모델 기록에 Python 패치 버전까지 고정돼 있으므로 **Python 3.13.6 일반 64-bit**를 사용한다. 3.13.17·3.15 환경을 재사용하지 않는다. [Python 3.13.6 공식 페이지](https://www.python.org/downloads/release/python-3136/)의 Windows installer (64-bit)를 선택한다. 다른 Python을 삭제할 필요는 없다. Node는 `frontend/package.json`의 버전 조건을 따른다.

프로젝트 최상위 PowerShell에서:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/setup_windows.ps1 -RuntimeArchive "C:\runtime\public-runtime.zip"
```

실행 정책은 이 프로세스에만 적용되며 시스템 정책을 바꾸지 않는다. VS Code가 예전 `.venv`를 자동 활성화해도 새 `.venv-econmetrics`의 Python을 직접 사용한다. 설치된 기본 3.13이 다른 패치 버전이면 정확한 Python 실행 파일을 지정한다:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/setup_windows.ps1 -PythonExe "C:\Python3136\python.exe" -RuntimeArchive "C:\runtime\public-runtime.zip"
```

경로는 실제 보관 위치로 바꾼다. 이미 설치됐으면 의존성을 다시 설치하지 않고 다음으로 상태를 확인할 수 있다:

```powershell
.\.venv-econmetrics\Scripts\python.exe scripts/team_runtime.py check --repair-line-endings
```

공간 모델 누락만 남으면 설치를 반복하지 않는다. 승인된 모델을 안전한 로컬 위치에 제공받은 다음:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/run_windows.ps1 -SpatialBundle "C:\runtime\model.joblib"
```

현재 세션에서 `ECONMETRICS_SPATIAL_BUNDLE`을 직접 지정하거나, 사용자 홈 아래 `.local/share/EconMetrics/private/spatial-20261106/web-v1/model.joblib`에 승인된 파일을 두어도 된다. 모델 파일은 저장소·`frontend/public`·`frontend/dist`에 넣지 않는다.

검사에서 READY가 확인된 뒤 서버가 시작된다. **http://127.0.0.1:8012/**로 접속하고 터미널을 유지한다. 5173은 별도로 Vite 개발 서버를 실행할 때 쓰는 주소다. API가 모델을 실제로 불러오는 검사까지 통과해야 실행되므로 서버 프로세스만 켜진 상태를 준비 완료로 표시하지 않는다.

## macOS 최초 설정

```sh
ECONMETRICS_PYTHON=/path/to/python3.13.6 ./scripts/setup_local.sh
.venv/bin/python scripts/team_runtime.py restore-public /path/to/public-runtime.zip
ECONMETRICS_SPATIAL_BUNDLE=/approved/local/model.joblib ./scripts/run_demo.sh
```

`ECONMETRICS_PYTHON`으로 기존 3.13.6 환경을 실행 스크립트에 지정할 수도 있다. 공간 모델을 안전한 기본 경로에 이미 보관했다면 추가 환경변수는 필요 없다.

## 관리자의 공개 실행 묶음 생성

현재 고정 자료가 완전히 준비된 원본 checkout에서:

```sh
python3 scripts/team_runtime.py export-public /path/to/public-runtime.zip
```

전달 대상은 실제 파일을 포함하는 ZIP이며 `.gitignore` 해제로 전체 작업 폴더를 올리지 않는다. 이 명령은 manifest의 `public_archive` 파일만 읽어 압축하고 모델·원본 스냅샷을 변경하지 않는다. 공간 모델·거리 측정값·좌표·환경·인증키·가상환경·미래 정답·사전예측 원장을 포함하지 않는다. 이 공개 자료 묶음도 업로드 전 내용 검사와 리뷰를 거친다. 저장소에는 허용 목록과 검증·복원 도구만 커밋한다.

기존 파일이 다른 내용이면 복원은 덮어쓰지 않고 중단한다. 원래 파일을 따로 보관한 뒤 재시도한다. ZIP의 목록·파일 크기·SHA-256은 신뢰한 Git manifest와 모두 일치해야 한다. ZIP 안의 임의 파일·상위 폴더 경로·링크·중복 항목은 허용하지 않는다. 복원은 역직렬화나 모델 로딩을 수행하지 않는다.

## 줄바꿈과 버전 검증

`.gitattributes`는 일반 텍스트를 LF, CRLF로 고정된 과거 CSV는 각각 원래 바이트로 checkout한다. 기존 Windows clone의 파일도 `check --repair-line-endings`로 복원한다. LF/CRLF 변환 결과가 고정 해시와 **정확히 일치하는 경우에만** 파일을 바꾸며, 실제 값이 바뀐 파일은 자동 수정하지 않는다.

허용 목록 재생성은 관리자가 `python3 scripts/build_runtime_manifest.py`로 수행한다. 선택된 2024년1월~2026년9월 입력 ID만 사용하며 고정 입력 해시를 검사한다. 새 데이터·모델을 채택하는 도구가 아니며, 생성 결과는 별도로 리뷰해야 한다.

모델·평가 계획·고정 해시는 호환성 편의를 위해 다시 쓰지 않는다. Python 패치·패키지 버전을 넓히려면 별도의 호환성 검증이 필요하다. Windows 실제 기기에서 전체 실행을 검증하기 전에는 Windows 검증 완료로 주장하지 않는다.

[현재 모델 설명](SPATIAL_WEB_MODEL.md) · [자료 취급 범위](LOCATION_DATA_HANDLING.md)
