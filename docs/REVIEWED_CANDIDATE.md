# 검토된 입력 버전을 사용하는 연구 후보

2026-11-03. 별도 모델 버전 `reviewed-split-residual-20261103-input-v1`을 학습·저장했다. 입력은 `reviewed-public-trades-20261103-827efab9`이며 충돌 19행과 동일 원본 표시 65행을 격리한 자료다. 기존 모델 파일과 고정 평가 프로토콜은 수정하지 않았다.

## 파일 역할

| 파일 | 역할 |
|---|---|
| `model_training/reviewed_candidate.py` | 계획 기록, 학습, 검증 후 로딩, 조건 검사를 거치는 내부 연구 예측 |
| `model_training/reviewed_candidate_plan_20261103.json` | 학습 전에 기록한 입력 계약·모델 설정·평가 미실행 범위 |
| `model_training/test_reviewed_candidate.py` | 직렬화·버전·변조·요청 차단 합성 테스트 |
| `model_training/audit_reviewed_candidate.py` | 두 경로 결과 직접 재구성, 트리 학습 표본 수·현재 요청 차단 독립 확인 |
| `reports/reviewed_candidate_20261103/` | 계획 잠금·학습·재로딩·독립 확인의 집계 근거 |
| `outputs/reviewed_candidate_20261103/` | 로컬 전용 가중치·메타데이터·완료 표시 |

## 실제 학습과 검증

학습 11,308행으로 자체 이력·다른 단지 비교 특징을 만들었다. 특징 참조도 같은 학습 행만 사용했고 9월 270행은 제외했다. 자체 이력 조건을 충족한 10,349행으로 해당 경로를 학습하고 다른 단지 경로는 전체 11,308행으로 학습했다. 각 경로의 Random Forest는 트리 300개·잎 최소 5행·난수 42·작업자 1을 사용한다. 기존 후보 비교에서 남긴 설정을 재사용하며 이번에 설정을 탐색하거나 성능에 따라 선택하지 않았다.

지원/미지원 경로에서 각각 처음 32개 학습 특징을 골라 요청 가격을 제거한 뒤 저장 전후 결과를 비교했다. **학습 입력을 이용한 직렬화 확인**이며 성능 지표가 아니다. 새 프로세스 64개 결과와 별도 파이프라인 계산이 일치했다. 트리 600개에서 bootstrap 학습 표본 수가 예정한 학습 행 수와 같은지도 확인했다. 저장 모델의 fallback 단가도 학습 행에서만 계산된 값과 일치했다.

모델 파일에 추론 참조 원본 행을 넣지 않는다. 참조 풀 11,578행의 정확한 버전·해시를 메타데이터에 기록하고 별도 데이터 로더로 읽는다. 메타데이터·모델·입력·구현·실행 환경이 다르면 불러오기를 중단한다. 해시는 로컬 기록의 일치 검사이며 외부 서명이나 독립된 공표 시각 증명은 아니다.

## 실행

저장소 루트에서 실행한다. `record-plan`과 `train`은 **이미 실행했다.** 기존 경로를 덮어쓰거나 같은 계획으로 다시 학습하지 않는다. 실패·변경 시에는 원인을 확인하고 별도 버전을 기록해야 한다. 재로딩 보고서도 덮어쓰지 않는다.

```sh
.work/python-env/bin/python model_training/reviewed_candidate.py record-plan
.work/python-env/bin/python model_training/reviewed_candidate.py train
.work/python-env/bin/python model_training/reviewed_candidate.py verify-reload --bundle-sha256 REVIEWED_BUNDLE_SHA256
.work/python-env/bin/python -m unittest discover -s model_training -p test_reviewed_candidate.py -v
```

`REVIEWED_BUNDLE_SHA256`은 검토된 `reports/reviewed_candidate_20261103/training_validation.json`의 `bundle_sha256` 값이다. 현재 모델 파일에서 기대 해시를 자동 계산해 넣지 않는다. 내부 Python 호출은 `load_candidate(expected_bundle_sha256)`으로 검증한 뒤 `predict_research(request)`를 사용한다. 요청은 지역·단지·조회일·면적·층·건축연도만 받으며 대상 가격이나 이력 수를 직접 입력할 수 없다.

## 현재 차단 조건과 다음 작업

실제 요청은 데이터 로더의 입력 범위·단지 식별·참조 월·자료 가용일·해당 조회일의 선택 기록 검사를 먼저 통과해야 한다. 지원 이력도 3행 이상이어야 한다. 11월3일 189개 단지 요청은 모두 특징·모델 호출 전에 차단됐다. 확인되지 않은 이력 수는 0으로 바꾸지 않았다. 실제 선택이 없으므로 현재 후보에서 서비스 가격을 제공하지 않는다.

과적합·미래 정확도·인과효과를 확인한 단계가 아니다. 7~8월은 이미 평가한 자료를 최종 학습에 재사용한 것이고 9월은 참조 전용이다. 새 후보에 기존 10월 최종 평가 프로토콜을 적용하지 않는다. 다음 단계에서 별도 평가 계획과 실행기를 준비하며, 아직 보지 않은 목표 가격 접근 전에 대상 버전·시점 가정·비교 대상·포함/제외·판정 기준을 기록해야 한다. 실제 가용 시점의 예측을 평가하려면 예측 당시 선택 가능한 참조와 사전 저장 결과를 함께 관리해야 한다. 기존 고정 후보의 평가 경로는 별도로 보존한다.

[실제 결과와 한계](../reports/reviewed_candidate_20261103/README.md) · [모델 입력 계약](VERSIONED_MODEL_DATA.md) · [전체 진행](PROJECT_PROGRESS.md)

후속 [별도 평가 계획·실행기 준비](REVIEWED_EVALUATION.md)를 완료했다. 기존 학습 코드·계획·가중치·10월 평가 파일은 변경하지 않았다. 사전 요청 원장과 합성 채점까지 준비했으며, 현재 고정 입력에는 선택 기록과 필요한 월이 없어 실제 평가·새 정확도·모델 채택은 계속 미완료다.
