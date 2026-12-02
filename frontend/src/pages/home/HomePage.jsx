import { useEffect, useState } from 'react'
import ScrollStoryHero from './components/ScrollStoryHero.jsx'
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

  const totalTrades = summary?.trade_count
  const recentTrades = summary?.monthly_median_prices?.at(-1)?.trade_count
  const maeValue = summary?.model?.mae_manwon ?? modelInfo?.mae_manwon
  const formatCount = (value) => (value === null || value === undefined ? '-' : Number(value).toLocaleString())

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
      <ScrollStoryHero
        search={
          <div className={styles.searchContainer}>
            <div className={styles.searchInputBox}>
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" className={styles.searchIcon} aria-hidden="true">
                <circle cx="11" cy="11" r="8" />
                <line x1="21" y1="21" x2="16.65" y2="16.65" />
              </svg>
              <input
                type="text"
                className={styles.searchInput}
                aria-label="단지 검색"
                placeholder="다른 단지 찾기 (예: 지웰시티, 복대동)"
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
        }
      />

      {/* Data trust band: continues the night of the hero film */}
      <section className={styles.trustBand} aria-labelledby="trust-title">
        <div className={styles.trustInner}>
          <div className={styles.trustCopy}>
            <span className={styles.eyebrowGold}>Verified Data</span>
            <h2 id="trust-title" className={styles.trustTitle}>
              추정이 아닌 <em>실거래</em>로,<br />오차까지 숨기지 않습니다
            </h2>
            <p className={styles.trustDesc}>
              국토교통부 실거래가 공개 자료로 학습하고, 실제 거래와 비교한 평균 오차를 그대로 공개합니다.
            </p>
          </div>
          <dl className={styles.figures}>
            <div className={styles.figure}>
              <dt className={styles.figureLabel}>누적 학습 실거래</dt>
              <dd className={styles.figureValue}>{formatCount(totalTrades)}<small>건</small></dd>
            </div>
            <div className={styles.figure}>
              <dt className={styles.figureLabel}>최근 한 달 청주시 거래</dt>
              <dd className={styles.figureValue}>{formatCount(recentTrades)}<small>건</small></dd>
            </div>
            <div className={styles.figure}>
              <dt className={styles.figureLabel}>예측 모델 평균 오차</dt>
              <dd className={styles.figureValue}>
                ±{maeValue === undefined || maeValue === null ? '-' : Math.round(maeValue).toLocaleString()}<small>만 원</small>
              </dd>
            </div>
          </dl>
        </div>
      </section>

      {/* Market Insights Top 3 */}
      <section className={styles.insightsSection} aria-labelledby="insights-title">
        <div className={styles.insightsHeader}>
          <div>
            <span className={styles.eyebrow}>Market Insights</span>
            <h2 id="insights-title" className={styles.sectionTitle}>청주시 대표 단지 Top 3</h2>
            <p className={styles.sectionDesc}>최근 3개월 국토교통부 실거래 중앙값 기준입니다.</p>
          </div>

          <div className={styles.sortTabs} role="group" aria-label="정렬 기준">
            <button
              type="button"
              aria-pressed={rankSort === 'price'}
              className={rankSort === 'price' ? styles.sortTabActive : styles.sortTab}
              onClick={() => setRankSort('price')}
            >
              최고가 순
            </button>
            <button
              type="button"
              aria-pressed={rankSort === 'trade_count'}
              className={rankSort === 'trade_count' ? styles.sortTabActive : styles.sortTab}
              onClick={() => setRankSort('trade_count')}
            >
              거래 활발 순
            </button>
          </div>
        </div>

        <div className={styles.topCardsGrid}>
          {topApartments.map((apt, idx) => {
            const rank = idx + 1
            const name = apt.name || '-'
            const district = apt.district_name || ''
            const dong = apt.dong_name || ''
            const buildYear = apt.built_year ? `${apt.built_year}년 준공` : ''
            const area = apt.representative_area || apt.area || 84
            const price = apt.median_price ?? apt.price ?? 0
            const tradeCount = apt.trade_count ?? 0

            return (
              <article key={apt.apartment_id || name} className={styles.topCard}>
                <div className={styles.topCardHeader}>
                  <span className={styles.rankNumber}>{String(rank).padStart(2, '0')}</span>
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
                  시세 예측하기 <span aria-hidden="true">→</span>
                </a>
              </article>
            )
          })}
        </div>

        <div className={styles.moreLinkWrapper}>
          <a href="#/ranking" className={styles.moreRankingLink}>
            청주시 집값 랭킹 전체보기 <span aria-hidden="true">→</span>
          </a>
        </div>
      </section>

      {/* Services */}
      <section className={styles.servicesSection} aria-labelledby="services-title">
        <div className={styles.servicesHeader}>
          <span className={styles.eyebrow}>Services</span>
          <h2 id="services-title" className={styles.sectionTitle}>핵심 분석 서비스</h2>
        </div>

        <div className={styles.servicesGrid}>
          <a href="#/predict" className={`${styles.serviceCard} ${styles.serviceCardPhoto}`}>
            <span className={styles.serviceIndex}>01 · AI Prediction</span>
            <h3 className={styles.serviceCardTitle}>아파트 가격 예측</h3>
            <p className={styles.serviceCardDesc}>
              단지와 전용면적, 층을 고르면 같은 단지의 최근 거래를 바탕으로 오늘 기준 예상가와 오차 범위를 보여 드립니다.
            </p>
            <span className={styles.serviceCardLink}>예측 시작하기 <span aria-hidden="true">→</span></span>
          </a>

          <a href="#/ranking" className={styles.serviceCard}>
            <span className={styles.serviceIndex}>02 · Ranking &amp; Insights</span>
            <h3 className={styles.serviceCardTitle}>청주시 집값 랭킹</h3>
            <p className={styles.serviceCardDesc}>
              동별 최고가 단지부터 가격 변동률, 거래가 활발한 단지까지 순위와 월별 추이를 한눈에 비교합니다.
            </p>
            <span className={styles.serviceCardLink}>랭킹 조회하기 <span aria-hidden="true">→</span></span>
          </a>
        </div>
      </section>
    </div>
  )
}
