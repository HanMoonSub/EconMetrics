# EconMetrics 프론트엔드

React + Vite + JavaScript(JSX) 기본 프로젝트입니다. 실행하면 흰색 빈 화면이 표시됩니다. 화면 디자인이나 예시 가격은 넣지 않았습니다. 모델과 예측 API가 없어도 화면을 개발할 수 있습니다.

## 실행

Node.js 20.19 이상(20.x) 또는 22.12 이상이 필요합니다. 팀에서는 같은 Node.js 버전을 사용하는 것을 권장합니다.

저장소 루트에서:

```bash
cd frontend
npm ci
npm run dev
```

터미널에 표시되는 주소를 브라우저에서 엽니다. 기본 주소는 `http://localhost:5173`입니다. 파일을 저장하면 화면에 반영됩니다.

## 어디에 코드를 추가하나요?

```text
frontend/
├── public/                 # 그대로 제공할 이미지 등 정적 파일
├── src/
│   ├── api/
│   │   └── predict.js      # 예측 API 요청 함수
│   ├── assets/             # 코드에서 import할 이미지 등
│   ├── components/         # 입력 폼, 결과 카드, 그래프 등
│   ├── App.jsx             # 메인 화면: 여기부터 수정
│   ├── App.css             # 화면 스타일
│   ├── index.css           # 공통 스타일
│   └── main.jsx            # React 시작 지점
├── .env.example            # API 주소 설정 예시
├── index.html              # 페이지 제목과 React 진입 HTML
├── package.json            # 실행 명령과 사용 패키지
├── package-lock.json       # 팀원 간 설치 버전 고정
└── vite.config.js          # 개발 서버 설정
```

`src/App.jsx`의 `<main>` 안에 JSX를 추가하면 됩니다. 화면이 커지면 `src/components/`에 컴포넌트를 만들고 `App.jsx`에서 가져와 배치하세요. 새 패키지가 필요하면 설치한 뒤 `package.json`과 `package-lock.json`을 함께 커밋합니다.

팀원이 별도의 React 프로젝트를 각각 만들 필요는 없습니다. 이 프로젝트 안에서 컴포넌트별로 나누고, `App.jsx`와 공통 스타일을 함께 바꿀 때는 담당자를 조율하세요.

## 예측 API 연결하기

`src/api/predict.js`에 `predictPrice` 함수를 준비했습니다. 현재 화면에서는 호출하지 않습니다. 서버 실행은 [백엔드 안내](../backend/README.md), 요청·응답 규칙은 [API 명세](../docs/API_SPEC.md)를 참고하세요.

백엔드를 실행한 뒤 입력값을 **숫자형으로 변환**해서 전달하세요. HTML 입력창에서 읽은 값은 보통 문자열입니다.

```jsx
import { predictPrice } from './api/predict.js'

// 제출 이벤트 등에서 실행
const result = await predictPrice({
  area: Number(area),
  floor: Number(floor),
  built_year: Number(builtYear),
})
// result.predicted_price의 단위는 만원입니다.
```

입력 검증, 로딩 표시, `try/catch` 오류 처리와 결과 표시는 화면 개발 시 추가해야 합니다. 이 함수에는 예시 가격을 반환하는 대체 동작이 없습니다.

기본 서버 주소는 `http://localhost:8000`입니다. 다른 주소를 쓰려면 `frontend/.env.example`을 `frontend/.env.local`로 복사하고 `VITE_API_BASE_URL`을 수정한 뒤 개발 서버를 다시 시작하세요. `VITE_` 설정은 브라우저에 공개되므로 비밀키를 넣지 않습니다. 백엔드에서는 프론트엔드 주소에 대한 CORS 허용 설정이 필요합니다.

## 빌드 확인

```bash
npm run build
npm run preview
```

배포용 결과는 `dist/`에 생성됩니다. `node_modules/`, `dist/`, 개인 환경설정 파일은 Git에 올리지 않습니다.

참고: [Vite 시작 안내](https://vite.dev/guide/), [React 프로젝트 구성 안내](https://react.dev/learn/build-a-react-app-from-scratch).
