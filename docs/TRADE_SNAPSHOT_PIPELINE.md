# 월별 수집과 버전 고정 전처리

2026-11-03. **33개월의 실제 수집 기록과 전처리를 완료했다.** 2024년 1월~2026년 9월 흥덕구 공개 실거래 원본 12,260행을 받아 해제 598행과 정제 11,662행으로 나눴다. 이번에는 32개월을 새로 조회하고, 앞서 같은 날 검증한 2026년 6월 버전 하나를 재사용했다. 모든 월의 XML 33페이지와 원천·CSV·숫자·해제 집계를 독립 대조했다.

제출용 주차표와 실제 개발 진행은 분리한다. 준비 가능한 수집·전처리·모델/API·운영 구현은 단계별로 즉시 진행한다. 아래 자료 이용 시점과 미확인 시험 분리는 평가의 정보 조건이며 주차별 개발 대기 일정이 아니다.

## 연결한 흐름

1. `plan`: 전체 요청 월을 먼저 검사한다. 보호한 202610이 포함되면 인증키 조회나 HTTP 전에 중단한다. 기존 당일 완료 버전만 재사용 대상으로 삼고 오래된 수집본을 오늘 받은 자료로 바꾸지 않는다.
2. `collect-range`: 필요한 월만 실제 조회해 월별 버전을 만든다. 중간 실패 시 완료 월을 보존하고 전체 완료 표식은 만들지 않는다. 재실행 계획은 이미 완료된 당일 월부터 확인한다.
3. `prepare-batch`: 완료한 배치의 원본 버전·해시를 확인하고, 해당 버전 전체에서 원본 CSV·정제 CSV·해제 CSV·집계·전처리 manifest를 새 로컬 폴더에 생성한다. **수집 당일에도 준비할 수 있다.** 특정 조회일의 자료로 사용했다고 표시하지 않는다.
4. `select-prepare`: 조회일에 이용 가능한 월별 버전으로 선택 기록을 만든 뒤 그 기록에 고정된 자료만 전처리한다. 선택 기록·원본·코드·출력 해시를 함께 묶는다. 이 경로는 합성 자료로 검증했으며 실제 수집본의 당일 사용 조건은 우회하지 않았다.
5. `verify-dataset`: 원본 버전, 선택 기록, CSV 값·행 순서·원본 행 번호·중복 표시, 해제 집계, 전처리 코드/출력 해시를 다시 대조한다. `--require-selection`을 주면 준비만 한 자료를 조회일별 사용 자료로 내보낼 수 없다.

학습·예측·모델 활성화는 이 흐름에 포함하지 않는다. 이후 모델 소비 단계에서 식별 충돌 제외·학습/참조 기간·365/30일 범위·입력 범위·중복 검토를 추가로 적용해야 한다. 준비형 자료를 운영 모델 입력으로 자동 승인하지 않는다.

## 실행

```bash
python model_training/manage_trade_snapshot_pipeline.py plan --start 202401 --end 202609
python model_training/manage_trade_snapshot_pipeline.py collect-range --start 202401 --end 202609
python model_training/manage_trade_snapshot_pipeline.py prepare-batch --batch BATCH_ID
python model_training/manage_trade_snapshot_pipeline.py verify-dataset --dataset DATASET_ID
python model_training/manage_trade_snapshot_pipeline.py select-prepare --as-of YYYY-MM-DD --start 202401 --end 202609
python model_training/manage_trade_snapshot_pipeline.py verify-dataset --dataset DATASET_ID --require-selection
```

수집 키는 기존과 같이 숨김 입력 또는 `MOLIT_SERVICE_KEY`로만 받는다. 실제 실행에서 쓴 키를 파일에 저장하지 않았다. 한 번에 최대 60개월을 처리한다. 같은 날 새 조회가 꼭 필요하면 기존 단일 월 `manage_trade_snapshots.py collect` 명령으로 새 버전을 만들고 배치 계획을 다시 확인한다. 자동 스케줄러는 설치하지 않았다.

## 실제 생성한 로컬 자료

- 배치 ID: `72491a6e6b714963b078509b85bf0701`
- 전처리 자료 ID: `827efab95f1a472294cc4cfb40ae664e`
- 사용 구분: `preparation_only_unselected`
- 월별 버전 사용 가능일: `2026-11-04`
- 동일 원본으로 표시된 정제 행: **65행**, 삭제하지 않음. 65개의 별도 중복 거래라는 의미가 아니다.

```text
.work/trade_snapshots/versions/<version-id>/      # 실제 월별 원본
.work/trade_snapshots/batch_runs/<batch-id>/      # 전체 수집 완료 기록
.work/trade_snapshots/selection_receipts/         # 조회일별 선택 기록
.work/trade_snapshot_datasets/<dataset-id>/
  raw.csv
  data/apt_trade_heungdeok_clean.csv
  data/apt_trade_heungdeok_cancelled.csv
  data/preprocessing_summary.json
  manifest.json
  COMMITTED.json
```

선택 기록은 실제 수집본에 대해 아직 생성하지 않았다. 이번 자료는 전처리를 끝내 둔 상태이며 해당 조회일의 사용 승인이나 모델 적용을 뜻하지 않는다. 준비/검증 코드가 바뀌면 기존 자료의 코드 해시 검사가 중단되므로 별도 버전으로 다시 준비해야 한다. 실패한 준비에는 완료 표식이 없고 사용하지 않는다. 전체 원본이 0행이거나 정제 대상이 하나도 없는 자료는 준비 완료로 처리하지 않는다. 0건인 월도 다른 유효 월과 함께 포함할 수 있다.

새 원본에는 10월31일 수집본 대비 모델 관련 원천 필드 조합이 2행 추가됐고 제거된 조합은 0행이었다. 개별 정정 거래를 추정하거나 기존 고정 CSV에 덮어쓰지 않았다. 7~9월은 이미 평가한 과거 기간이며 새 수집본을 새 미확인 시험으로 재사용하지 않는다. 미확인 10월은 기존 최종 평가 절차에서 별도 관리한다.

## 검증과 한계

새 테스트 **17개 통과**. 전체 기간의 사전 차단, 당일 버전 재사용, 실패 배치 복구, 복수 월 연결, 조회일 선택→전처리→재로딩, 준비형 자료의 사용 차단, 페이지 사이 중복 표시, 해제/빈 월 처리, 파일·선택 기록 변조를 확인했다.

실제 원본 12,260행과 정제 11,662행을 별도 코드로 XML부터 다시 계산해 대조했다. 모델·정책 보호 파일 9개의 해시가 같고 실제 10월 접근 기록도 없다. 이는 새 미래 성능이나 과적합 해소 검증이 아니다. 현재 수집본으로 과거 최초 공표 시점·정정 이력을 복원하지 않으며 로컬 시각·파일 해시를 외부 인증으로 설명하지 않는다.

```bash
python -m unittest discover -s model_training -p test_trade_snapshot_pipeline.py -v
```

[실제 실행·집계·해시](../reports/trade_snapshot_pipeline_20261103/README.md) · [기본 수집 도구](TRADE_SNAPSHOT_STORE.md) · [남은 단계](REMAINING_WORK.md)
