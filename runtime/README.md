# Git으로 동기화하는 실행 자료

2026-11-07 사용자의 명시적 요청에 따라 비공개 `HanMoonSub/EconMetrics` 저장소에서
현재 웹과 같은 모델·CSV·참조 자료를 clone/pull로 동기화한다. 별도 ZIP은 필요 없다.

- `models/spatial/model.joblib`: 현재 학교·버스 모델. 기존 고정 SHA-256과 같은 파일이며 재학습하지 않았다.
- `spatial/trades_with_spatial_features.csv`: 기존 모델 실험에 사용한 접근성 파생 CSV의 같은 바이트.
- `sources/navigation_202609_full.7z`: 2026-11-12부터 저장소에서 제외(소유자 PC에만 보관). 웹 추론과 공개용 모델은 사용하지 않는다.
- `models/public/model.joblib`, `data/trades_cheongju.csv`: 위치 제한 자료를 쓰지 않은 공개용 모델(cheongju-public-20261112-v1)과 청주 4개 구 실거래 자료.
- 고정 검증 계약이 원래 경로를 요구하는 공개 거래 스냅샷·검토 자료·기존 모델은 `.work/`와 `outputs/`의 **허용 목록에 있는 파일만** Git으로 추적한다. 나머지 개인 작업 폴더는 계속 제외한다.

큰 모델과 원본 압축파일은 Git LFS로 저장한다. 팀원도 Git LFS를 한 번 설치한 뒤
일반 `git clone`/`git pull`로 코드와 같은 버전의 실제 파일을 받는다. 포인터만 받은 경우
설치 스크립트의 `git lfs pull`로 복구하며 포인터 파일로 예측 서버를 시작하지 않는다.

이전 로컬 처리 기록의 `external_upload_allowed=false`는 당시 판단 기록으로 보존한다.
이번 변경은 사용자의 비공개 팀 공유 지시를 기록하는 것이며, 제공기관 약정 원문이나
개별 승인 범위를 별도로 확인했다는 뜻은 아니다. 비공개 팀 저장소로 관리하고 외부 재배포·공개 전환은 별도 판단한다.

[설치와 실행](../docs/TEAM_SETUP.md)
