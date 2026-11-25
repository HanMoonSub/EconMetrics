"""Generate a sleek, high-resolution SVG diagram for EconMetrics System Architecture."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMG_DIR = ROOT / 'docs/images'
IMG_DIR.mkdir(parents=True, exist_ok=True)
SVG_PATH = IMG_DIR / 'system_architecture.svg'
ARTIFACT_DIR = Path(r"C:\Users\kimse\.gemini\antigravity\brain\359ca405-31bb-49bf-820b-fbccc8d343f3")
ARTIFACT_SVG = ARTIFACT_DIR / 'system_architecture.svg'

svg_content = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1360 980" width="1360" height="980" style="background:#0b130e; font-family:'Pretendard', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;">
  <defs>
    <!-- Gradients -->
    <linearGradient id="bgGrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#0a120d"/>
      <stop offset="100%" stop-color="#111c15"/>
    </linearGradient>
    <linearGradient id="cardGradDark" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#14241b"/>
      <stop offset="100%" stop-color="#0d1812"/>
    </linearGradient>
    <linearGradient id="headerGrad" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="#1b4332"/>
      <stop offset="100%" stop-color="#2d6a4f"/>
    </linearGradient>
    <linearGradient id="tier1Grad" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="#1b4332"/>
      <stop offset="100%" stop-color="#40916c"/>
    </linearGradient>
    <linearGradient id="tier2Grad" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="#205072"/>
      <stop offset="100%" stop-color="#329da8"/>
    </linearGradient>
    <linearGradient id="tier3Grad" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="#5c3d75"/>
      <stop offset="100%" stop-color="#8b5a9f"/>
    </linearGradient>
    <linearGradient id="tier4Grad" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="#7a4419"/>
      <stop offset="100%" stop-color="#b06c28"/>
    </linearGradient>
    <linearGradient id="cardHighlight" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#203d2e"/>
      <stop offset="100%" stop-color="#15281e"/>
    </linearGradient>
    
    <!-- Filter: Glow / Shadow -->
    <filter id="boxShadow" x="-10%" y="-10%" width="120%" height="120%">
      <feDropShadow dx="0" dy="6" stdDeviation="8" flood-color="#000000" flood-opacity="0.45"/>
    </filter>
    <filter id="badgeShadow" x="-10%" y="-10%" width="120%" height="120%">
      <feDropShadow dx="0" dy="2" stdDeviation="3" flood-color="#000000" flood-opacity="0.3"/>
    </filter>

    <!-- Marker: Arrows -->
    <marker id="arrow" viewBox="0 0 10 10" refX="6" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="#52b788"/>
    </marker>
    <marker id="arrowBlue" viewBox="0 0 10 10" refX="6" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="#48cae4"/>
    </marker>
    <marker id="arrowPurple" viewBox="0 0 10 10" refX="6" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="#b5838d"/>
    </marker>
  </defs>

  <!-- Background -->
  <rect width="1360" height="980" fill="url(#bgGrad)"/>
  
  <!-- Subtle Grid Pattern in Background -->
  <g opacity="0.04" stroke="#ffffff" stroke-width="1">
    <line x1="0" y1="120" x2="1360" y2="120"/>
    <line x1="0" y1="320" x2="1360" y2="320"/>
    <line x1="0" y1="520" x2="1360" y2="520"/>
    <line x1="0" y1="720" x2="1360" y2="720"/>
    <line x1="200" y1="0" x2="200" y2="980"/>
    <line x1="500" y1="0" x2="500" y2="980"/>
    <line x1="800" y1="0" x2="800" y2="980"/>
    <line x1="1100" y1="0" x2="1100" y2="980"/>
  </g>

  <!-- ================= TOP HEADER ================= -->
  <g transform="translate(60, 36)">
    <!-- Pill Badge -->
    <rect x="0" y="0" width="170" height="28" rx="14" fill="#1b4332" stroke="#40916c" stroke-width="1"/>
    <text x="85" y="18" fill="#d8f3dc" font-size="11" font-weight="700" text-anchor="middle" letter-spacing="0.5">SYSTEM ARCHITECTURE</text>
    
    <!-- Title -->
    <text x="0" y="62" fill="#ffffff" font-size="28" font-weight="800" letter-spacing="-0.5">EconMetrics 플랫폼 시스템 아키텍처</text>
    <text x="0" y="85" fill="#95d5b2" font-size="14" font-weight="400">머신러닝 기반 실거래가 시세 예측 및 청주시 4개 구 아파트 랭킹 분석 엔드투엔드 파이프라인</text>
    
    <!-- Metadata Chips -->
    <g transform="translate(860, 20)">
      <rect x="0" y="0" width="180" height="48" rx="8" fill="#16281e" stroke="#2d6a4f" stroke-width="1"/>
      <text x="90" y="22" fill="#9ca3af" font-size="11" text-anchor="middle">분석 커버리지</text>
      <text x="90" y="39" fill="#52b788" font-size="13" font-weight="700" text-anchor="middle">청주시 4개 구 (601개 단지)</text>
      
      <rect x="195" y="0" width="185" height="48" rx="8" fill="#16281e" stroke="#2d6a4f" stroke-width="1"/>
      <text x="287" y="22" fill="#9ca3af" font-size="11" text-anchor="middle">실거래 데이터셋</text>
      <text x="287" y="39" fill="#52b788" font-size="13" font-weight="700" text-anchor="middle">32,128건 검증 (2024~2026)</text>
    </g>
  </g>

  <!-- ================= 1. CLIENT / FRONTEND TIER ================= -->
  <g transform="translate(60, 140)">
    <!-- Container -->
    <rect width="1240" height="155" rx="14" fill="url(#cardGradDark)" stroke="#1b4332" stroke-width="1.5" filter="url(#boxShadow)"/>
    
    <!-- Header Tag -->
    <rect x="18" y="-12" width="220" height="24" rx="6" fill="url(#tier1Grad)" filter="url(#badgeShadow)"/>
    <text x="128" y="4" fill="#ffffff" font-size="11" font-weight="700" text-anchor="middle">1. CLIENT / FRONTEND (React 19)</text>

    <!-- Sub-Cards Grid -->
    <!-- Card 1: Home Page -->
    <g transform="translate(24, 25)">
      <rect width="280" height="110" rx="10" fill="url(#cardHighlight)" stroke="#2d6a4f" stroke-width="1"/>
      <rect x="14" y="14" width="26" height="26" rx="6" fill="#1b4332"/>
      <text x="27" y="31" fill="#74c69d" font-size="14" font-weight="700" text-anchor="middle">H</text>
      <text x="48" y="32" fill="#ffffff" font-size="14" font-weight="700">HomePage</text>
      <text x="14" y="58" fill="#95d5b2" font-size="11">• 단지 빠른 검색바 (220ms 디바운스)</text>
      <text x="14" y="76" fill="#95d5b2" font-size="11">• 5개월 실거래가 추이 차트</text>
      <text x="14" y="94" fill="#95d5b2" font-size="11">• 최근 거래 Top 3 프리뷰 &amp; 신뢰 배너</text>
    </g>

    <!-- Card 2: Predict Page -->
    <g transform="translate(324, 25)">
      <rect width="280" height="110" rx="10" fill="url(#cardHighlight)" stroke="#2d6a4f" stroke-width="1"/>
      <rect x="14" y="14" width="26" height="26" rx="6" fill="#1b4332"/>
      <text x="27" y="31" fill="#74c69d" font-size="14" font-weight="700" text-anchor="middle">P</text>
      <text x="48" y="32" fill="#ffffff" font-size="14" font-weight="700">PredictPage</text>
      <text x="14" y="58" fill="#95d5b2" font-size="11">• 3단계 단지/면적/층수 선택 인터랙션</text>
      <text x="14" y="76" fill="#95d5b2" font-size="11">• 앙상블 예상 매매가 산출 (만원)</text>
      <text x="14" y="94" fill="#95d5b2" font-size="11">• 과거 오차 기반 신뢰 가격 범위 표기</text>
    </g>

    <!-- Card 3: Ranking Page -->
    <g transform="translate(624, 25)">
      <rect width="280" height="110" rx="10" fill="url(#cardHighlight)" stroke="#2d6a4f" stroke-width="1"/>
      <rect x="14" y="14" width="26" height="26" rx="6" fill="#1b4332"/>
      <text x="27" y="31" fill="#74c69d" font-size="14" font-weight="700" text-anchor="middle">R</text>
      <text x="48" y="32" fill="#ffffff" font-size="14" font-weight="700">RankingPage</text>
      <text x="14" y="58" fill="#95d5b2" font-size="11">• 청주 4개 구/동/면적/기간 다차원 필터</text>
      <text x="14" y="76" fill="#95d5b2" font-size="11">• 면적 왜곡 방지 (㎡당 실거래가 기준)</text>
      <text x="14" y="94" fill="#95d5b2" font-size="11">• 단지별 월별 스파크라인 트렌드</text>
    </g>

    <!-- Card 4: Client API Layer -->
    <g transform="translate(924, 25)">
      <rect width="292" height="110" rx="10" fill="#11241a" stroke="#40916c" stroke-dasharray="4 3" stroke-width="1"/>
      <text x="14" y="32" fill="#52b788" font-size="13" font-weight="700">API Client Services</text>
      <text x="14" y="56" fill="#b7e4c7" font-size="11">• market.js (getSummary, getRankings)</text>
      <text x="14" y="74" fill="#b7e4c7" font-size="11">• ensemble.js (predictEnsemble, search)</text>
      <text x="14" y="92" fill="#b7e4c7" font-size="11">• AbortController &amp; Timeout 취소 안전성</text>
    </g>
  </g>

  <!-- Connective Arrows: Tier 1 -> Tier 2 -->
  <g stroke="#52b788" stroke-width="2" fill="none" opacity="0.8">
    <path d="M 680 295 L 680 340" marker-end="url(#arrow)"/>
    <text x="690" y="322" fill="#74c69d" font-size="11" font-weight="600">REST API / JSON</text>
  </g>

  <!-- ================= 2. API GATEWAY & APPLICATION SERVER TIER ================= -->
  <g transform="translate(60, 345)">
    <!-- Container -->
    <rect width="1240" height="150" rx="14" fill="url(#cardGradDark)" stroke="#205072" stroke-width="1.5" filter="url(#boxShadow)"/>
    
    <!-- Header Tag -->
    <rect x="18" y="-12" width="240" height="24" rx="6" fill="url(#tier2Grad)" filter="url(#badgeShadow)"/>
    <text x="138" y="4" fill="#ffffff" font-size="11" font-weight="700" text-anchor="middle">2. API GATEWAY (FastAPI + Uvicorn)</text>

    <!-- Modules Grid -->
    <!-- Box 1: Web Serving & Router -->
    <g transform="translate(24, 26)">
      <rect width="260" height="100" rx="8" fill="#132733" stroke="#2b6b8b" stroke-width="1"/>
      <text x="14" y="26" fill="#90e0ef" font-size="13" font-weight="700">Single-Origin Gateway</text>
      <text x="14" y="45" fill="#caf0f8" font-size="11">backend/web.py</text>
      <text x="14" y="68" fill="#90e0ef" font-size="11">• Frontend SPA 정적 파일 호스팅</text>
      <text x="14" y="86" fill="#90e0ef" font-size="11">• 단일 포트 (8012) CORS 원천 차단</text>
    </g>

    <!-- Box 2: Market Summary & Ranking API -->
    <g transform="translate(304, 26)">
      <rect width="290" height="100" rx="8" fill="#132733" stroke="#2b6b8b" stroke-width="1"/>
      <text x="14" y="26" fill="#90e0ef" font-size="13" font-weight="700">Market &amp; Trend Routers</text>
      <text x="14" y="45" fill="#caf0f8" font-size="11">backend/market.py</text>
      <text x="14" y="68" fill="#90e0ef" font-size="11">• GET /api/v1/summary</text>
      <text x="14" y="86" fill="#90e0ef" font-size="11">• GET /api/v1/rankings &amp; /filters</text>
    </g>

    <!-- Box 3: Ensemble Prediction API -->
    <g transform="translate(614, 26)">
      <rect width="300" height="100" rx="8" fill="#132733" stroke="#2b6b8b" stroke-width="1"/>
      <text x="14" y="26" fill="#90e0ef" font-size="13" font-weight="700">Prediction Routers</text>
      <text x="14" y="45" fill="#caf0f8" font-size="11">backend/ensemble_model.py</text>
      <text x="14" y="68" fill="#90e0ef" font-size="11">• POST /api/v1/ensemble/predictions</text>
      <text x="14" y="86" fill="#90e0ef" font-size="11">• GET /api/v1/ensemble/model</text>
    </g>

    <!-- Box 4: Complex Catalog API -->
    <g transform="translate(934, 26)">
      <rect width="282" height="100" rx="8" fill="#132733" stroke="#2b6b8b" stroke-width="1"/>
      <text x="14" y="26" fill="#90e0ef" font-size="13" font-weight="700">Apartment Catalog Routers</text>
      <text x="14" y="45" fill="#caf0f8" font-size="11">backend/apartment_catalog.py</text>
      <text x="14" y="68" fill="#90e0ef" font-size="11">• GET /api/v1/ensemble/apartments</text>
      <text x="14" y="86" fill="#90e0ef" font-size="11">• GET /configurations &amp; /areas</text>
    </g>
  </g>

  <!-- Connective Arrows: Tier 2 -> Tier 3 -->
  <g stroke="#48cae4" stroke-width="2" fill="none" opacity="0.8">
    <path d="M 680 495 L 680 540" marker-end="url(#arrowBlue)"/>
    <text x="690" y="522" fill="#90e0ef" font-size="11" font-weight="600">Model Inference / Analytics Query</text>
  </g>

  <!-- ================= 3. MACHINE LEARNING & ANALYTICS SERVICE TIER ================= -->
  <g transform="translate(60, 545)">
    <!-- Container -->
    <rect width="1240" height="155" rx="14" fill="url(#cardGradDark)" stroke="#5c3d75" stroke-width="1.5" filter="url(#boxShadow)"/>
    
    <!-- Header Tag -->
    <rect x="18" y="-12" width="270" height="24" rx="6" fill="url(#tier3Grad)" filter="url(#badgeShadow)"/>
    <text x="153" y="4" fill="#ffffff" font-size="11" font-weight="700" text-anchor="middle">3. ML &amp; ANALYTICS SERVICE (Python 3.13)</text>

    <!-- Engine 1: Market Data Engine -->
    <g transform="translate(24, 26)">
      <rect width="280" height="105" rx="8" fill="#251733" stroke="#72498d" stroke-width="1"/>
      <text x="14" y="26" fill="#e0aaff" font-size="13" font-weight="700">Real-Trade Median Engine</text>
      <text x="14" y="50" fill="#c77dff" font-size="11">• 4개 구 월별 실거래 중앙값 산출</text>
      <text x="14" y="68" fill="#c77dff" font-size="11">• 전월 대비 변동률 (㎡ 단가 기준)</text>
      <text x="14" y="86" fill="#c77dff" font-size="11">• 최소 3건 이상 단지 필터링 보증</text>
    </g>

    <!-- Engine 2: Random Forest & Ensemble -->
    <g transform="translate(324, 26)">
      <rect width="280" height="105" rx="8" fill="#251733" stroke="#72498d" stroke-width="1"/>
      <text x="14" y="26" fill="#e0aaff" font-size="13" font-weight="700">Ensemble Price Estimator</text>
      <text x="14" y="50" fill="#c77dff" font-size="11">• RandomForestRegressor (300 Trees)</text>
      <text x="14" y="68" fill="#c77dff" font-size="11">• 면적(area), 층수(floor), 준공년(built)</text>
      <text x="14" y="86" fill="#c77dff" font-size="11">• 최근 1년 단지별 참조 풀 결합</text>
    </g>

    <!-- Engine 3: Spatial Feature Processing -->
    <g transform="translate(624, 26)">
      <rect width="280" height="105" rx="8" fill="#251733" stroke="#72498d" stroke-width="1"/>
      <text x="14" y="26" fill="#e0aaff" font-size="13" font-weight="700">Spatial Proximity Engine</text>
      <text x="14" y="50" fill="#c77dff" font-size="11">• 12개 공간 접근성 피처 추출</text>
      <text x="14" y="68" fill="#c77dff" font-size="11">• 초·중·고교 및 버스 정류장 반경 거리</text>
      <text x="14" y="86" fill="#c77dff" font-size="11">• 공간적 잔차 보정 추정 (Spatial Residual)</text>
    </g>

    <!-- Engine 4: Model Reliability Validator -->
    <g transform="translate(924, 26)">
      <rect width="292" height="105" rx="8" fill="#251733" stroke="#72498d" stroke-width="1"/>
      <text x="14" y="26" fill="#e0aaff" font-size="13" font-weight="700">Validation &amp; Error Bounds</text>
      <text x="14" y="50" fill="#c77dff" font-size="11">• MAE(평균 절대 오차) ±1,330만 원</text>
      <text x="14" y="68" fill="#c77dff" font-size="11">• 10% 이내 오차 적합률 82.2% 달성</text>
      <text x="14" y="86" fill="#c77dff" font-size="11">• 결정계수 R² = 0.945 고정밀 검증</text>
    </g>
  </g>

  <!-- Connective Arrows: Tier 3 -> Tier 4 -->
  <g stroke="#b5838d" stroke-width="2" fill="none" opacity="0.8">
    <path d="M 680 700 L 680 745" marker-end="url(#arrowPurple)"/>
    <text x="690" y="727" fill="#e0aaff" font-size="11" font-weight="600">Dataset Loading / Model Joblib</text>
  </g>

  <!-- ================= 4. DATA STORAGE & MODEL REGISTRY TIER ================= -->
  <g transform="translate(60, 750)">
    <!-- Container -->
    <rect width="1240" height="150" rx="14" fill="url(#cardGradDark)" stroke="#7a4419" stroke-width="1.5" filter="url(#boxShadow)"/>
    
    <!-- Header Tag -->
    <rect x="18" y="-12" width="280" height="24" rx="6" fill="url(#tier4Grad)" filter="url(#badgeShadow)"/>
    <text x="158" y="4" fill="#ffffff" font-size="11" font-weight="700" text-anchor="middle">4. DATA STORAGE &amp; MODEL REGISTRY</text>

    <!-- Storage 1: MOLIT Real-Trade DB -->
    <g transform="translate(24, 26)">
      <rect width="280" height="100" rx="8" fill="#2d1d11" stroke="#8d5628" stroke-width="1"/>
      <text x="14" y="26" fill="#ffd166" font-size="13" font-weight="700">국토교통부 실거래가 저장소</text>
      <text x="14" y="45" fill="#f4a261" font-size="11">runtime/data/trades_cheongju.csv</text>
      <text x="14" y="68" fill="#e9c46a" font-size="11">• 32,128건 청주시 전역 실거래 레코드</text>
      <text x="14" y="86" fill="#e9c46a" font-size="11">• 해제 거래 정제 및 계약일 정규화</text>
    </g>

    <!-- Storage 2: K-apt Complex Catalog -->
    <g transform="translate(324, 26)">
      <rect width="280" height="100" rx="8" fill="#2d1d11" stroke="#8d5628" stroke-width="1"/>
      <text x="14" y="26" fill="#ffd166" font-size="13" font-weight="700">K-apt 공동주택 메타데이터</text>
      <text x="14" y="45" fill="#f4a261" font-size="11">data/processed/cheongju_catalog_*.json</text>
      <text x="14" y="68" fill="#e9c46a" font-size="11">• 청주시 4개 구 601개 단지 전수 조사</text>
      <text x="14" y="86" fill="#e9c46a" font-size="11">• 전용면적별 층 분포 인벤토리 구축</text>
    </g>

    <!-- Storage 3: Model Artifacts -->
    <g transform="translate(624, 26)">
      <rect width="280" height="100" rx="8" fill="#2d1d11" stroke="#8d5628" stroke-width="1"/>
      <text x="14" y="26" fill="#ffd166" font-size="13" font-weight="700">머신러닝 모델 아티팩트</text>
      <text x="14" y="45" fill="#f4a261" font-size="11">runtime/models/public/model.joblib</text>
      <text x="14" y="68" fill="#e9c46a" font-size="11">• 경량 서빙용 추론 직렬화 모델</text>
      <text x="14" y="86" fill="#e9c46a" font-size="11">• public_model_policy_20261112.json</text>
    </g>

    <!-- Storage 4: Diagnostic Reports & Plan Locks -->
    <g transform="translate(924, 26)">
      <rect width="292" height="100" rx="8" fill="#2d1d11" stroke="#8d5628" stroke-width="1"/>
      <text x="14" y="26" fill="#ffd166" font-size="13" font-weight="700">검증 보고서 및 재현성 잠금</text>
      <text x="14" y="45" fill="#f4a261" font-size="11">reports/cheongju_public_20261112/</text>
      <text x="14" y="68" fill="#e9c46a" font-size="11">• ratio_study.json &amp; september_diagnostic</text>
      <text x="14" y="86" fill="#e9c46a" font-size="11">• SHA-256 해시 잠금 (plan_lock.json)</text>
    </g>
  </g>

  <!-- ================= FOOTER / SIGNATURE ================= -->
  <g transform="translate(60, 935)">
    <text x="0" y="16" fill="#6b7280" font-size="12">EconMetrics Engineering Architecture • All 4 Cheongju Districts (43111, 43112, 43113, 43114) • Version 2.1</text>
    <text x="1240" y="16" fill="#52b788" font-size="12" font-weight="600" text-anchor="end">Production Ready • Single-Origin Server (Port 8012)</text>
  </g>
</svg>
"""

SVG_PATH.write_text(svg_content, encoding='utf-8')
print(f"Saved SVG to {SVG_PATH}")

try:
    ARTIFACT_SVG.write_text(svg_content, encoding='utf-8')
    print(f"Saved SVG to {ARTIFACT_SVG}")
except Exception as e:
    print(f"Artifact directory write error: {e}")
