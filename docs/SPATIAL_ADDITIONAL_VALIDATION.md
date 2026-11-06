# 학교·버스 후보 추가 검증

9월 한 구간의 소폭 MAE 개선만으로 웹 모델을 교체하지 않고, 기간별 일관성·참조 가용성·표본 불확실성을 확인하는 후속 절차다. 현재 시설 자료를 과거 거래에 연결한 회고 실험이라는 한계는 유지한다.

## 사전에 고정한 검증

- 검증 구간: 2026년 1~2월, 3~4월, 5~6월. 각 구간 시작 30일 전보다 앞선 거래만 학습한다.
- 비교: 동일한 학습·평가 대상에서 대조군, 학교, 버스, 학교·버스의 네 모델을 학습한다. 트리 수 300·최소 잎 5·난수 42를 유지한다.
- 참조 가정: 계약일+31일과 계약월 말일+31일을 비교한다. 두 가정 모두 지원되는 거래의 교집합을 사용해 분모 변화와 성능 변화를 구분한다.
- 지표: MAE·RMSE·R²·실제 가격 ±10% 이내 비율, 학습 지표와 평가 지표의 차이, 면적별 결과.
- 불확실성: 공개 단지 ID 전체를 묶어 2,000회 재표본추출한다. 같은 단지의 거래를 독립 표본처럼 취급하지 않고, 각 추출 안의 거래 건수 가중치를 유지한다.
- 9월: 기존 후보를 다시 학습하지 않고, 동일한 저장 가중치의 참조 가정만 비교한다. 이전 9월 예측의 재현 여부도 확인한다.

판정 기준은 실행 전에 고정한다. 주 비교의 MAE 5% 이상 감소, 모든 시간 구간에서 MAE 감소, 두 참조 가정 모두 ±10% 비율 유지, 주 비교의 단지별 재표본추출 구간에서 양의 개선, 보수적 가정에서도 평균 오차 개선을 요구한다.

이 기준을 만족하더라도 자동 웹 적용을 승인하지 않는다. 신뢰구간은 관측된 단지·스냅샷에 조건부인 비교 구간으로, 다중비교 전체의 보장·인과효과·미래 일반화의 증거가 아니다. 현재 시설의 과거 위치·운영 이력이 확인되지 않았다는 문제는 미래 검증 또는 별도의 과거 이력 자료로 해결해야 한다.

## 별도 미래 거래 검증

2026년 11월 6일 관측 가능한 시설 자료와 기존 저장 후보 가중치로 새로운 예측 원장을 만든다. 기존 11월 4일의 895개 예측과는 별도 버전이며 이를 수정하지 않는다.

- 예측 대상 계약일: 2026년 11월 7일~12월 6일.
- 자료 기준: 과거 거래는 9월 말 상한을 유지하며 최근 30일 참조가 완전하지 않음을 표시한다. 학교·정류소 정보는 예측 저장 이전에 확보한 스냅샷만 사용한다.
- 등록 대상: 고정 과거 참조 창에서 동일한 단지 ID·면적·층·신고 연도가 두 번 이상 관측된 모든 조합.
- 공간 자료가 없거나 이력이 부족한 요청도 차단 사유와 함께 등록 분모에 남긴다.
- 네 공간 후보 외에 현재 모델·기존 세 입력 모델·과거 단가 기준선을 같은 요청에서 함께 저장한다.
- 실제 미래 거래가 정확히 하나 연결되는 경우만 채점한다. 거래 없음·복수 후보·해제·동일 원본 표시·차단을 각각 남긴다. 같은 면적·층이라는 이유로 같은 집이나 고유 거래라고 확정하지 않는다.
- 정식 자료 접근은 대상 마지막 계약월 말일+31일 이후로 제한한다. 이 버전에서는 2027년 1월 31일이 첫 허용일이며, 그날 신고·정정이 완결된다는 뜻은 아니다.

미래 자료의 수집·선택·전처리는 기존 버전 수집 도구로 수행한다. 평가에는 완전한 대상 월 목록, 사후 선택 기록, 예상 manifest 해시와 해제·중복 표시의 전체 행 회계가 필요하다. 최초 접근을 기록한 뒤 다른 자료로 바꿔 재평가하지 않는다. 취소 원천의 층 등 필수 연결 항목이 없으면 임의 제외하지 않고 중단한다.

오늘 저장한 예측 개수는 실제 미래 거래 수나 적중 건수가 아니다. 원장은 로컬 시각·해시로 고정하며 외부 시각 인증이나 변경 불가능한 저장소라고 주장하지 않는다. 실제 미래 오차는 결과가 관측되기 전까지 없다.

## 실행

기존 공간 입력과 후보를 복원한 환경에서 실행한다. 실제 입력·모델·행별 결과는 Git 밖의 소유자 전용 폴더에만 둔다.

```bash
python model_training/validate_spatial_models.py plan \
  --folder "$ECON_PRIVATE_DIR/validation-v2" \
  --spatial-csv "$ECON_PRIVATE_DIR/spatial/trades_with_spatial_features.csv" \
  --source-manifest "$ECON_PRIVATE_DIR/spatial/study_source_manifest.json" \
  --initial-study "$ECON_PRIVATE_DIR/comparison-v1"

python model_training/run_cached_spatial_validation.py clone-plan \
  --previous "$ECON_PRIVATE_DIR/validation-v2" --folder "$ECON_PRIVATE_DIR/validation-v3"
python model_training/run_cached_spatial_validation.py fold --folder "$ECON_PRIVATE_DIR/validation-v3" --fold 0
python model_training/run_cached_spatial_validation.py fold --folder "$ECON_PRIVATE_DIR/validation-v3" --fold 1
python model_training/run_cached_spatial_validation.py fold --folder "$ECON_PRIVATE_DIR/validation-v3" --fold 2
python model_training/run_cached_spatial_validation.py summarize --folder "$ECON_PRIVATE_DIR/validation-v3"

python model_training/run_cached_spatial_validation.py september --folder "$ECON_PRIVATE_DIR/validation-v3"
python model_training/spatial_followup.py record-forward --folder "$ECON_PRIVATE_DIR/validation-v2"
python model_training/spatial_followup.py verify-forward --folder "$ECON_PRIVATE_DIR/validation-v2"

python model_training/audit_spatial_followup.py rolling --folder "$ECON_PRIVATE_DIR/validation-v3"
python model_training/audit_spatial_followup.py forward --folder "$ECON_PRIVATE_DIR/validation-v2"
```

캐시 실행기는 참조 자료의 공표 가정 날짜를 거래마다 반복 계산하지 않고 일괄 계산해 재사용한다. 기존 구현·계획은 수정하지 않고 새 실행기의 해시까지 별도 계획에 고정한다. 합성 자료와 실제 거래 입력에서 기존 도로 코드 조회 결과와 정확히 일치함을 확인했다. 최초의 느린 실행은 성능 채점 전에 중단했고, 학습 구간·트리 설정·판정 기준은 변경하지 않았다. 앞서 저장한 미래 예측은 원래 계획과 폴더에서 계속 검증한다.

미래 예측 저장일은 실제 실행일로 고정하므로 과거 날짜로 다시 실행할 수 없다. 이미 완료된 출력에 대한 덮어쓰기도 거절한다.

미래의 공식 거래 자료가 준비된 뒤 다음 명령으로 평가한다.

```bash
python model_training/spatial_followup.py evaluate-forward \
  --folder "$ECON_PRIVATE_DIR/validation-v2" \
  --dataset-id DATASET_ID --manifest-sha256 EXPECTED_MANIFEST_SHA256
```

현재 날짜에 미리 실행하면 미래 자료의 경로·가격을 읽기 전에 거절한다. 코드와 전체 집계만 커밋하며 원본·정밀 거리·단지별 결과·가중치는 전송하지 않는다.
