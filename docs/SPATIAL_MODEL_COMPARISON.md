# 학교·버스 접근성 변수의 모델 비교

학교·버스 변수를 추가하는 별도 로컬 연구다. 현재 시설 자료를 이미 관측한 과거 거래에 연결하는 **회고적 민감도 비교**이며, 당시 실제로 가능한 예측이나 새로운 미래 성능 검증으로 해석하지 않는다. 기존 가격 API·가중치·사전 예측 원장은 변경하지 않는다.

## 입력과 변수

- 아파트 위치: 2026년 9월 내비게이션용DB에서 기존 주소 검토를 통과한 주출입구만 연결한다.
- 학교: 전국초중등학교위치표준데이터의 학교급·운영상태·설립일·경위도를 확인한다.
- 버스: TAGO의 청주 및 인접 지역 정류소 목록을 다시 수집한다. 페이지 건수·해시·정류소 ID 중복과 저장 목록의 일치를 검증한다.
- 초·중·고 및 버스 각각 최근접 직선거리, 500m 이내 개수, 1km 이내 개수를 계산한다. 총 12개다.

학교의 공개 위치는 확인된 학교 정문이나 배정 학교가 아니다. 학교 경위도를 WGS84로 해석한 근사 직선거리이며 도보거리·시간을 뜻하지 않는다. 정류소 개수는 노선 수나 운행 빈도가 아니다.

단지 식별값·신고 건축년도·지역이 같은 자료끼리만 연결한다. 같은 조합에서 여러 접근성 값이 나오면 평균이나 첫 행으로 합치지 않고 그 조합 전체를 제외한다. 자료 누락은 시설 수 0으로 바꾸지 않는다. 연결·제외 건수는 결과에 남긴다.

## 비교 조건

| 모델 | 현재 모델의 과거 거래 특징 | 추가 특징 |
| --- | --- | --- |
| control | 자체 이력·다른 단지 비교·물리 조건·법정동 | 없음 |
| school | 동일 | 학교 9개 |
| bus | 동일 | 버스 3개 |
| school_bus | 동일 | 학교·버스 12개 |

네 모델 모두 같은 학습 행, 같은 평가 행, 같은 랜덤 포레스트 설정을 사용한다. 기존 모델의 자체 이력 지원 경로와 같은 기준가격 대비 비율을 학습한다. 이력 3건 이상이고 12개 공간 변수가 모두 확인된 공통 대상만 비교한다. 공간 변수가 없는 거래도 과거 거래 참조 풀에는 동일하게 유지한다.

- 원래 검토된 학습 입력: 2024년 1월~2026년 8월 11,308행.
- 학습에 사용하는 실제 공통 행 수는 공간 연결·이력 조건 적용 후 별도로 집계한다.
- 평가: 학습에서 제외한 2026년 9월의 검토된 270행 중 공통 지원 대상.
- 과거 가격 참조: 365일 이내, 최근 30일 제외 및 계약일+31일 가정. 9월 거래가격은 특징 생성에 사용하지 않는다.
- 설정: 각 모델 RF 300개 트리, 최소 잎 표본 5개, 난수 42. 평가 점수에 맞춰 설정을 다시 선택하지 않는다.
- 저장된 현재 모델도 같은 평가 행에서 별도 계산한다. 이 모델은 더 많은 행으로 학습됐으므로 공간 변수 효과를 분리하는 대조군은 `control`이다.

지표는 MAE·RMSE·R²·실제 가격 ±10% 이내 비율이다. 지표를 독립 산식과 대조하고 저장·재로딩 후 모든 후보 예측의 정확한 일치를 확인한다. 동일한 출력 폴더의 덮어쓰기는 거절한다.

## 실행

모델과 검토된 로컬 입력 묶음을 복원한 Python 환경을 사용한다. 공간 변수를 다시 만들 때는 `model_training/requirements-geo.txt`의 의존성도 필요하다.

실제 좌표와 파생 자료는 Git 작업 폴더 밖의 소유자 전용 폴더에 보관한다. 아래 `ECON_PRIVATE_DIR`은 실제 검토된 로컬 메타데이터의 `private_data_root`와 일치해야 한다.

```bash
python model_training/collect_bus_stops.py \
  --output "$ECON_PRIVATE_DIR/bus/cheongju" --city-name 청주시
```

버스 수집기는 환경변수 또는 숨김 입력으로 인증키를 받는다. 인접 지역은 공식 도시 목록에서 확인한 이름으로 별도 수집한다. 원본 아파트 좌표 복원은 기존 `import_navigation_data.py`와 `prepare_location_data.py join`을 사용한다. 기존 메타데이터의 미확인 허용 값을 실행 목적으로 바꾸지 않는다.

```bash
python model_training/prepare_spatial_comparison.py \
  --locations "$ECON_PRIVATE_DIR/joined/trades_with_locations.csv" \
  --schools "$ECON_SCHOOL_CSV" \
  --bus-directory "$ECON_PRIVATE_DIR/bus" \
  --usage "$ECON_PRIVATE_DIR/source_metadata.json" \
  --output "$ECON_PRIVATE_DIR/spatial" --local-research

python model_training/compare_spatial_models.py check \
  --spatial-csv "$ECON_PRIVATE_DIR/spatial/trades_with_spatial_features.csv" \
  --source-manifest "$ECON_PRIVATE_DIR/spatial/study_source_manifest.json"

python model_training/compare_spatial_models.py run \
  --spatial-csv "$ECON_PRIVATE_DIR/spatial/trades_with_spatial_features.csv" \
  --source-manifest "$ECON_PRIVATE_DIR/spatial/study_source_manifest.json" \
  --output "$ECON_PRIVATE_DIR/comparison-v1"

python model_training/audit_spatial_comparison.py \
  --folder "$ECON_PRIVATE_DIR/comparison-v1" \
  --spatial-csv "$ECON_PRIVATE_DIR/spatial/trades_with_spatial_features.csv" \
  --source-manifest "$ECON_PRIVATE_DIR/spatial/study_source_manifest.json"
```

`--local-research`는 별도로 요청한 로컬 실험을 기록하는 옵션이다. 과거 당시 자료 가용성이나 제공기관의 재배포·서비스 허용을 만들어 주는 옵션이 아니다. 학교 파일 기본 인코딩은 CP949이며 실제 파일에 맞춰 `--school-encoding`을 지정한다.

출력은 실행 전 고정한 `plan.json`, 후보 `candidates.joblib`, 행별 `predictions.csv`, 집계 `validation.json`, 완료 표식 `COMMITTED.json`이다. 원본·좌표·거리·단지별 결과·모델은 업로드하지 않는다. 검토한 전체 집계와 실행 코드만 커밋한다.

## 해석과 다음 검증

변수 추가로 점수가 개선되더라도 학교·교통의 인과효과를 추정한 것은 아니다. 가격에 이미 포함된 입지 정보를 다시 설명하는 효과, 지역별 자료 범위, 현재 시설 정보를 과거에 붙인 영향이 섞일 수 있다. 기존 265행 결과와 비교할 때도 평가 대상이 같아졌는지 확인해야 한다.

최종 채택은 시설의 역사적 위치·운영 이력을 확보한 평가 또는 이번에 확보한 자료 이후의 사전 예측·미래 거래 평가에서 판단한다. 현재 실험 결과만으로 자동 서비스 교체·전 지역 확장·미래 정확도 보장을 하지 않는다.

관련 근거: [기존 공간 변수 생성](../reports/spatial_features_20261029/README.md), [현재 모델의 9월 진단](../reports/reviewed_diagnostic_20261103/README.md), [자료 취급 범위](LOCATION_DATA_HANDLING.md).
