# 학교·버스 접근성 모델의 웹 연결

2026-11-06 사용자 요청으로 학교·버스 접근성 12개 변수를 학습한 `school_bus` 후보를 기본 웹 예측에 연결했습니다. 자동 채택 기준을 통과한 것으로 변경하지 않았으며, 실제 미래 거래의 오차 평가는 아직 없습니다. 이 변경은 로컬 웹의 시험 적용입니다. 공개 서버 배포는 수행하지 않았습니다.

## 학습과 추론

- 모델 `school-bus-residual-20261106-v1`, 웹 계약 `spatial-trial-web-20261106-v1`.
- 기존에 학습한 공통 9,128행의 랜덤 포레스트 후보를 사용합니다. 이번 연결 과정에서 재학습하거나 검증 결과에 맞춰 가중치를 변경하지 않았습니다.
- 같은 단지 과거 거래의 ㎡당 중위가격 × 전용면적을 기준으로, 물리 조건·과거 거래·다른 단지 비교 정보·접근성 변수에 따른 비율을 예측해 가격을 보정합니다.
- 초등학교·중학교·고등학교·버스정류장 각각의 가장 가까운 시설 직선거리와 500m·1km 안 시설 수를 사용합니다. 합계 12개입니다. 사용자가 거리를 입력하지 않으며 서버에서 지역·공개 단지 ID·신고 건축연도로 정확히 연결합니다.
- 학교 자료 기준일은 2026-10-01, 버스 수집일은 2026-11-06이며 묶음의 최신 기준일은 2026-11-06입니다. 학교 경위도를 WGS84로 해석한 근사 직선거리입니다. 배정 학군·학교 수준·도보 경로·배차 횟수는 뜻하지 않습니다.
- 127개 단지 ID·건축연도 조합의 모호하지 않은 측정값만 보관합니다. 검색 목록 전체를 지원한다는 뜻은 아닙니다. 기존 식별 충돌·범위·관측 면적/층·최소 이력 3건 검사를 유지합니다.
- 접근성 자료가 없거나 모호하면 `409 spatial_features_unavailable`, 로컬 모델 누락·해시 불일치는 503입니다. 이전 모델의 가격을 대신 반환하지 않습니다.

## 실제 검증과 해석

1~6월 시간순 검증의 공통 2,196행에서 학교·버스 후보의 MAE는 대조군 대비 1.19% 감소했습니다. 사전 5% 개선 기준에는 미달했으며, 9월 개선의 신뢰구간은 0을 포함합니다. 현재 시설 자료를 과거에 연결한 실험이므로 과거에 실제 예측 가능했던 성능이나 인과효과로 설명하지 않습니다. [추가 검증 결과](../reports/spatial_additional_validation_20261106/README.md)

웹 연결 검증에서는 기존 11월6일 사전예측의 전체 890개 조합을 같은 날짜로 재현했습니다. 지원 793건의 API 가격이 봉인된 `school_bus` 가격과 오차 0으로 일치했고, 미지원 97건에는 가격 없이 409를 반환했습니다. 이는 수치·연결 검증이며 실제 거래 가격에 대한 정확도 검증은 아닙니다. API는 정상 실행에서 한국의 실제 조회일을 사용하며 요청에 날짜·정답·모델 경로·접근성 값을 받지 않습니다.

참조 거래는 여전히 2026-10-01 미만이며, 최신 30일 참조가 완전하지 않습니다. 기존 895개 및 추가 890개 사전예측 원장은 바꾸지 않습니다. 추가 원장의 향후 거래 대상은 2026-11-07~12-06, 정식 결과 자료 검사 시작일은 2027-01-31입니다. 이 날짜가 모든 신고·정정의 확정을 보장하지는 않습니다.

## 실행과 비공개 자료

2026-11-07 사용자의 명시적 요청으로 현재 모델·선택된 실행 자료·공간 CSV·원본 압축파일을 비공개 저장소에서 Git/Git LFS로 동기화하도록 변경했습니다. [팀원 실행 안내](TEAM_SETUP.md)를 따릅니다. 학습 기록은 Python **3.13.6**으로 보존하고, Windows **3.13.17** 추론을 별도 호환 경로로 지원합니다. 기본 모델 경로는 `runtime/models/spatial/model.joblib`입니다. 아래 저장소 밖 보관 기록은 이전 상태이며 원래 메타데이터와 해시는 보존합니다.

일반 설치는 `./scripts/setup_local.sh` 후 `./scripts/run_demo.sh`입니다. Python 환경을 직접 지정할 때는 다음과 같이 실행합니다.

```sh
ECONMETRICS_PYTHON=/absolute/path/to/python ./scripts/run_demo.sh
```

웹은 `http://127.0.0.1:8012/#/predict`입니다. 기존 선택 참조·검토된 모델 입력·기본 후보도 로컬에 준비되어 있어야 합니다. 가중치만으로 실행되지는 않습니다.

기본 공간 모델 경로는 사용자 홈 아래 `.local/share/EconMetrics/private/spatial-20261106/web-v1/model.joblib`입니다. 다른 안전한 로컬 위치를 쓸 때만 서버 환경변수 `ECONMETRICS_SPATIAL_BUNDLE`에 절대 경로를 지정합니다. 번들은 공개 binding에 고정한 해시와 일치해야 합니다. 프론트의 `VITE_` 변수에 경로나 인증키를 넣지 않습니다.

새 번들을 만들 때는 저장소 밖의 권한 0700 비공개 원본 폴더에서 다음 도구를 사용합니다. 출력도 그 비공개 폴더 아래의 새로운 버전 디렉터리여야 합니다.

```sh
python model_training/prepare_spatial_web.py \
  --study /private/source/comparison-v1 \
  --spatial-csv /private/source/spatial/trades_with_spatial_features.csv \
  --source-manifest /private/source/spatial/study_source_manifest.json \
  --output /private/source/web-v1 --local-web-trial
```

원본 연구 선언의 `serving_approved=false`는 보존하고 새 웹 binding에 이번 시험 적용을 별도로 기록합니다. 번들·실제 거리/개수·좌표·원본 자료는 Git에 올리지 않습니다. 새 기기의 복원·외부 서버로의 전달은 자료 이용 범위와 별도로 검토해야 합니다. 이 연결 요청으로 원본 재배포 권한이 생기지는 않습니다.

검증용 패키지는 `python -m pip install -r backend/requirements-dev.txt`로 설치합니다. `python -m unittest discover -s backend/tests`, 프론트의 `npm test`, `npm run build`를 사용합니다. 실제 봉인 원장 대조는 다음과 같으며 실현 거래 결과를 읽지 않습니다.

```sh
python -m backend.spatial_smoke --ledger /private/source/validation-v2
```

[검증 집계](../reports/spatial_web_20261106/README.md) · [웹 API 인계](redesign_handoff/README.md)
