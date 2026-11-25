import { useEffect, useState } from 'react'
import styles from './HomePage.module.css'

// Format Korean Won values into 억/만 원 units.
function formatKoreanPrice(manWon) {
  if (manWon === null || manWon === undefined || Number.isNaN(Number(manWon))) return '-'
  const num = Math.round(Number(manWon))
  const eok = Math.floor(num / 10000)
  const man = num % 10000
  if (eok > 0 && man > 0) return `${eok}억 ${man.toLocaleString()}만 원`
  if (eok > 0) return `${eok}억 원`
  return `${man.toLocaleString()}만 원`
}

// Check whether the user typed an administrative area name (동, 읍, 면, 리, 구) rather than a specific apartment name.
function isAreaKeyword(text) {
  const trimmed = text.trim()
  if (!trimmed) return false
  return /^[가-힣0-9]+(동|읍|면|리|구|가)$/.test(trimmed)
}

export default function HomePage() {
  const [summary, setSummary] = useState(null)
  const [modelInfo, setModelInfo] = useState(null)
  const [rankSort, setRankSort] = useState('price')
  const [topApartments, setTopApartments] = useState([])
  const [searchQuery, setSearchQuery] = useState('')
  const [searchResults, setSearchResults] = useState([])
  const [showDropdown, setShowDropdown] = useState(false)

  // Fetch initial dashboard summary and model info.
  useEffect(() => {
    fetch('/api/v1/summary')
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (data) setSummary(data)
      })
      .catch(() => {})

    fetch('/api/v1/ensemble/model')
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (data) setModelInfo(data)
      })
      .catch(() => {})
  }, [])

  // Fetch Top 3 apartments based on selected sort tab.
  useEffect(() => {
    fetch(`/api/v1/rankings?sort=${rankSort}&district=&dong=&area_band=all&period=3m&limit=3&offset=0`)
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        const items = data?.items || data?.rankings || (Array.isArray(data) ? data : [])
        setTopApartments(items.slice(0, 3))
      })
      .catch(() => setTopApartments([]))
  }, [rankSort])

  // Search apartments for hero quick search autocomplete.
  useEffect(() => {
    const trimmed = searchQuery.trim()
    if (!trimmed) {
      setSearchResults([])
      return
    }

    const timer = setTimeout(() => {
      fetch(`/api/v1/ensemble/apartments?q=${encodeURIComponent(trimmed)}&limit=6&offset=0`)
        .then((res) => (res.ok ? res.json() : null))
        .then((data) => {
          const items = data?.items || (Array.isArray(data) ? data : [])
          setSearchResults(items)
          setShowDropdown(true)
        })
        .catch(() => setSearchResults([]))
    }, 150)

    return () => clearTimeout(timer)
  }, [searchQuery])

  // Build predict page hash URL pointing directly to step 2 (condition input) for a specific apartment.
  const buildPredictUrl = (apt) => {
    const params = new URLSearchParams()
    const id = apt.apartment_id || apt.id
    const name = apt.display_name || apt.apartment_name || apt.name
    const district = apt.district_name || apt.district
    const dong = apt.dong_name || apt.dong
    const buildYear = apt.built_year || apt.build_year
    const area = apt.representative_area || apt.area
    if (id) params.set('id', id)
    if (name) params.set('name', name)
    if (district) params.set('district', district)
    if (dong) params.set('dong', dong)
    if (buildYear) params.set('build_year', buildYear)
    if (area) params.set('area', Math.round(Number(area)))
    params.set('step', '2')
    return `#/predict?${params.toString()}`
  }

  // Navigate to step 1 (filtered by dong/area) if an area keyword was entered, or step 2 for a specific apartment.
  const handleQuickPredict = async (e) => {
    const trimmed = searchQuery.trim()
    if (!trimmed) return

    e.preventDefault()

    // 동/읍/면/리/구 입력 시 특정 단지로 바로 들어가지 않고 1단계 단지 선택 목록으로 이동
    if (isAreaKeyword(trimmed)) {
      window.location.hash = `/predict?q=${encodeURIComponent(trimmed)}&step=1`
      return
    }

    if (searchResults.length > 0) {
      window.location.hash = buildPredictUrl(searchResults[0]).slice(1)
      return
    }

    try {
      const res = await fetch(`/api/v1/ensemble/apartments?q=${encodeURIComponent(trimmed)}&limit=1&offset=0`)
      const data = res.ok ? await res.json() : null
      const items = data?.items || (Array.isArray(data) ? data : [])
      if (items.length > 0) {
        window.location.hash = buildPredictUrl(items[0]).slice(1)
        return
      }
    } catch {
      // Fallback to query string if API lookup fails.
    }

    window.location.hash = `/predict?q=${encodeURIComponent(trimmed)}&step=1`
  }

  const totalTrades = summary?.total_trades ?? summary?.total_count ?? 32128
  const recentTrades = summary?.recent_trades ?? summary?.recent_count ?? 692
  const maeValue = modelInfo?.mae ?? summary?.mae ?? 1212
  const medianPrice = summary?.median_price ?? summary?.recent_median_price ?? 23300

  const monthlyTrend =
    summary?.monthly_trend?.slice(-5) || [
      { month: '5월', value: 25800, count: 745 },
      { month: '6월', value: 24900, count: 718 },
      { month: '7월', value: 23800, count: 684 },
      { month: '8월', value: 23500, count: 661 },
      { month: '9월', value: 23300, count: recentTrades },
    ]
  const maxTrendValue = Math.max(...monthlyTrend.map((d) => Number(d.value || d.median_price || 1)), 1)

  const trimmedQuery = searchQuery.trim()
  const areaMode = isAreaKeyword(trimmedQuery)
  const primaryPredictHref = !trimmedQuery
    ? '#/predict'
    : areaMode
      ? `#/predict?q=${encodeURIComponent(trimmedQuery)}&step=1`
      : searchResults.length > 0
        ? buildPredictUrl(searchResults[0])
        : `#/predict?q=${encodeURIComponent(trimmedQuery)}&step=1`

  return (
    <div className={styles.pageWrapper}>
      {/* Hero Section */}
      <section className={styles.heroSection}>
        <div className={styles.heroLeft}>
          <span className={styles.heroBadge}>Data-Driven Real Estate AI</span>
          <h1 className={styles.heroTitle}>
            부동산 시장의 미래를
            <br />
            데이터로 예측하다
          </h1>
          <p className={styles.heroSubtitle}>
            국토교통부 실거래가 데이터와 머신러닝 알고리즘을 결합하여
            <br />
            가장 정밀한 아파트 시세 예측 및 전국 랭킹 분석을 제공합니다.
          </p>

          {/* Quick Search Bar */}
          <div className={styles.searchContainer}>
            <div className={styles.searchInputBox}>
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#9ca3af" strokeWidth="2">
                <circle cx="11" cy="11" r="8" />
                <line x1="21" y1="21" x2="16.65" y2="16.65" />
              </svg>
              <input
                type="text"
                className={styles.searchInput}
                placeholder="단지명이나 동 이름을 입력하세요 (예: 지웰시티, 복대동)..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') handleQuickPredict(e)
                }}
                onFocus={() => (searchResults.length > 0 || areaMode) && setShowDropdown(true)}
                onBlur={() => setTimeout(() => setShowDropdown(false), 180)}
              />
            </div>

            {showDropdown && (searchResults.length > 0 || areaMode) && (
              <ul className={styles.searchDropdown}>
                {areaMode && (
                  <li>
                    <a
                      href={`#/predict?q=${encodeURIComponent(trimmedQuery)}&step=1`}
                      className={styles.searchResultItem}
                    >
                      <span className={styles.resultName}>‘{trimmedQuery}’ 전체 단지 목록 보기</span>
                      <span className={styles.resultMeta}>단지 선택 →</span>
                    </a>
                  </li>
                )}
                {searchResults.map((item) => {
                  const itemName = item.display_name || item.apartment_name || item.name
                  const itemDistrict = item.district_name || item.district || ''
                  const itemDong = item.dong_name || item.dong || ''
                  return (
                    <li key={item.apartment_id || item.id || itemName}>
                      <a href={buildPredictUrl(item)} className={styles.searchResultItem}>
                        <span className={styles.resultName}>{itemName}</span>
                        <span className={styles.resultMeta}>
                          {itemDistrict} {itemDong}
                        </span>
                      </a>
                    </li>
                  )
                })}
              </ul>
            )}
          </div>

          <div className={styles.heroActions}>
            <a href={primaryPredictHref} onClick={handleQuickPredict} className={styles.primaryBtn}>
              실시간 가격 예측
            </a>
            <a href="#/ranking" className={styles.secondaryBtn}>
              전국 집값 랭킹
            </a>
          </div>
        </div>

        {/* Hero Right Mockup Card */}
        <div className={styles.heroRight}>
          <div className={styles.mockupWindow}>
            <div className={styles.mockupTopBar}>
              <div className={styles.windowDots}>
                <span className={styles.dotRed} />
                <span className={styles.dotYellow} />
                <span className={styles.dotGreen} />
              </div>
              <span className={styles.mockupHeaderTitle}>EconMetrics AI Engine v2.4</span>
            </div>

            <div className={styles.mockupMetricRow}>
              <div className={styles.mockupMetricBox}>
                <span className={styles.mockupMetricLabel}>최근 청주시 중앙 시세</span>
                <strong className={styles.mockupMetricValue}>{formatKoreanPrice(medianPrice)}</strong>
              </div>
              <div className={styles.mockupMetricBox}>
                <span className={styles.mockupMetricLabel}>예측 평균 오차</span>
                <strong className={styles.mockupMetricValue}>±{Number(maeValue).toLocaleString()}만 원</strong>
              </div>
            </div>

            <div className={styles.mockupChartBox}>
              <div className={styles.chartHeader}>
                <span className={styles.chartTitle}>최근 5개월 실거래 추이</span>
                <span className={styles.chartSub}>월별 거래 건수 · 중앙가</span>
              </div>
              <div className={styles.barGroup}>
                {monthlyTrend.map((item, idx) => {
                  const val = Number(item.value || item.median_price || 0)
                  const count = item.count ?? item.trade_count ?? item.trades
                  const heightPercent = Math.max(26, Math.round((val / maxTrendValue) * 100))
                  const isLatest = idx === monthlyTrend.length - 1
                  return (
                    <div key={item.month || idx} className={styles.barCol}>
                      {count !== undefined && count !== null && (
                        <span className={isLatest ? styles.barCountActive : styles.barCount}>
                          {Number(count).toLocaleString()}건
                        </span>
                      )}
                      <div className={styles.barTrack}>
                        <div
                          className={isLatest ? styles.barFillActive : styles.barFill}
                          style={{ height: `${heightPercent}%` }}
                        />
                      </div>
                      <span className={isLatest ? styles.barLabelActive : styles.barLabel}>
                        {item.month}
                      </span>
                    </div>
                  )
                })}
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Unified Stats & Data Trust Section */}
      <section className={styles.statsSection}>
        <div className={styles.unifiedStatsCard}>
          <div className={styles.trustHeader}>
            <div className={styles.trustIconBox}>
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#174b3c" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
                <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
                <polyline points="9 12 11 14 15 10" />
              </svg>
            </div>
            <div>
              <h3 className={styles.trustTitle}>국토교통부 실거래가 기반 투명한 검증 데이터</h3>
              <p className={styles.trustDesc}>
                EconMetrics는 비현실적인 추정이 아닌, 공식 검증된 실거래 데이터와 머신러닝 예측 오차 범위를 투명하게 공개합니다.
              </p>
            </div>
          </div>

          <div className={styles.horizontalDivider} />

          <div className={styles.statsGrid}>
            <div className={styles.statItem}>
              <strong className={styles.statValue}>{Number(totalTrades).toLocaleString()}건</strong>
              <span className={styles.statLabel}>누적 학습 실거래가 데이터</span>
            </div>
            <div className={styles.statDivider} />
            <div className={styles.statItem}>
              <strong className={styles.statValue}>{Number(recentTrades).toLocaleString()}건</strong>
              <span className={styles.statLabel}>최근 청주시 아파트 거래 횟수</span>
            </div>
            <div className={styles.statDivider} />
            <div className={styles.statItem}>
              <strong className={styles.statValue}>±{Number(maeValue).toLocaleString()}만 원</strong>
              <span className={styles.statLabel}>예측 모델 평균 오차</span>
            </div>
          </div>
        </div>
      </section>

      {/* Market Insights Top 3 Section */}
      <section className={styles.insightsSection}>
        <div className={styles.insightsHeader}>
          <div>
            <span className={styles.sectionEyebrow}>Market Insights</span>
            <h2 className={styles.sectionTitle}>최근 청주시 실거래 대표 단지 Top 3</h2>
            <p className={styles.sectionDesc}>
              최근 3개월 국토교통부 실거래 중앙값 기준 대표 단지 현황입니다.
            </p>
          </div>

          <div className={styles.sortToggleGroup}>
            <button
              type="button"
              className={rankSort === 'price' ? styles.sortBtnActive : styles.sortBtn}
              onClick={() => setRankSort('price')}
            >
              최고가 순
            </button>
            <button
              type="button"
              className={rankSort === 'trade_count' ? styles.sortBtnActive : styles.sortBtn}
              onClick={() => setRankSort('trade_count')}
            >
              거래 활발 순
            </button>
          </div>
        </div>

        <div className={styles.topCardsGrid}>
          {topApartments.map((apt, idx) => {
            const rank = idx + 1
            const name = apt.apartment_name || apt.name || '-'
            const district = apt.district || ''
            const dong = apt.dong || ''
            const buildYear = apt.build_year ? `${apt.build_year}년 준공` : ''
            const area = apt.representative_area || apt.area || 84
            const price = apt.median_price ?? apt.price ?? 0
            const tradeCount = apt.trade_count ?? 0

            return (
              <div key={apt.apartment_id || name} className={styles.topCard}>
                <div className={styles.topCardHeader}>
                  <span className={`${styles.rankBadge} ${styles[`rankBadge${rank}`]}`}>
                    {rank}위
                  </span>
                  <span className={styles.tradeCountText}>최근 {tradeCount}건 거래</span>
                </div>

                <h3 className={styles.aptName}>{name}</h3>
                <p className={styles.aptMeta}>
                  {district} {dong} {buildYear ? `· ${buildYear}` : ''}
                </p>

                <div className={styles.priceBox}>
                  <span className={styles.priceBoxLabel}>대표면적 {Math.round(Number(area))}㎡ 중앙가</span>
                  <strong className={styles.priceBoxValue}>{formatKoreanPrice(price)}</strong>
                </div>

                <a href={buildPredictUrl(apt)} className={styles.cardPredictBtn}>
                  시세 예측하기 <span>→</span>
                </a>
              </div>
            )
          })}
        </div>

        <div className={styles.moreLinkWrapper}>
          <a href="#/ranking" className={styles.moreRankingLink}>
            전국 집값 랭킹 전체보기 <span>→</span>
          </a>
        </div>
      </section>

      {/* Core Analysis Services Section */}
      <section className={styles.servicesSection}>
        <div className={styles.servicesHeader}>
          <h2 className={styles.servicesTitle}>핵심 분석 서비스</h2>
          <p className={styles.servicesSubtitle}>원하는 부동산 정보를 한눈에 파악하세요</p>
        </div>

        <div className={styles.servicesGrid}>
          <div className={styles.serviceCard}>
            <div className={styles.serviceCardTop}>
              <div className={styles.serviceIconBox}>
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#174b3c" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
                  <polyline points="22 7 13.5 15.5 8.5 10.5 2 17" />
                  <polyline points="16 7 22 7 22 13" />
                </svg>
              </div>
              <span className={styles.serviceTag}>AI Prediction</span>
            </div>

            <h3 className={styles.serviceCardTitle}>아파트 가격 예측</h3>
            <p className={styles.serviceCardDesc}>
              지역, 전용면적, 세대수, 준공연도 등 세부 조건에 따른 향후 실거래 예상 가격을 분석합니다.
            </p>
            <a href="#/predict" className={styles.serviceCardLink}>
              예측 시작하기 <span>→</span>
            </a>
          </div>

          <div className={styles.serviceCard}>
            <div className={styles.serviceCardTop}>
              <div className={styles.serviceIconBox}>
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#174b3c" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
                  <line x1="18" y1="20" x2="18" y2="10" />
                  <line x1="12" y1="20" x2="12" y2="4" />
                  <line x1="6" y1="20" x2="6" y2="14" />
                </svg>
              </div>
              <span className={styles.serviceTag}>Ranking & Insights</span>
            </div>

            <h3 className={styles.serviceCardTitle}>전국 집값 랭킹</h3>
            <p className={styles.serviceCardDesc}>
              전국 주요 지역별 최고가 아파트 순위부터 상승률 top 단지까지 한눈에 파악할 수 있는 대시보드를 제공합니다.
            </p>
            <a href="#/ranking" className={styles.serviceCardLink}>
              랭킹 조회하기 <span>→</span>
            </a>
          </div>
        </div>
      </section>
    </div>
  )
}