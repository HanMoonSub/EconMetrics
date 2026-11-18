import React, { useEffect, useRef, useState, useCallback } from 'react';
import styles from './HomePage.module.css';
import { getSummary, getRankings } from '../../api/market.js';
import { searchEnsembleApartments } from '../../api/ensemble.js';
import { formatPriceManwon } from '../../utils/prediction.js';

export default function HomePage() {
  const observerRef = useRef(null);
  const searchContainerRef = useRef(null);

  // 1. 메인 통계 상태
  const [stats, setStats] = useState({
    totalTrades: '-',
    recentTrades: '-',
    modelMae: '-',
    latestPrice: '-',
    apartmentCount: '-',
    dataStartDate: '2024-01-01',
    dataEndDate: '2026-09-30',
    accuracyRate: '-',
    monthlyPoints: [],
  });

  // 2. 빠른 검색바 상태
  const [searchQuery, setSearchQuery] = useState('');
  const [searchResults, setSearchResults] = useState([]);
  const [isSearching, setIsSearching] = useState(false);
  const [isSearchOpen, setIsSearchOpen] = useState(false);

  // 3. 실거래 Top 3 프리뷰 상태
  const [topRankSort, setTopRankSort] = useState('price'); // 'price' | 'trade_count'
  const [topRankings, setTopRankings] = useState([]);
  const [isLoadingTopRank, setIsLoadingTopRank] = useState(false);

  // 백엔드 API(/api/v1/summary)에서 메인 요약 데이터 가져오기
  useEffect(() => {
    const controller = new AbortController();

    const fetchHomeStats = async () => {
      try {
        const data = await getSummary({ signal: controller.signal });
        if (!data) return;

        // 누적 실거래가 건수
        const totalTradesStr = data.trade_count
          ? `${data.trade_count.toLocaleString()}건`
          : '-';

        // 최근 청주시 아파트 거래 횟수 (최근 월 거래 건수)
        const monthly = data.monthly_median_prices || [];
        const latestPoint = monthly[monthly.length - 1];
        const recentTradesStr = latestPoint?.trade_count
          ? `${latestPoint.trade_count.toLocaleString()}건`
          : '-';

        // 예측 모델 평균 오차
        let maeStr = '-';
        if (data.model?.mae_manwon) {
          try {
            maeStr = `±${formatPriceManwon(data.model.mae_manwon)}`;
          } catch {
            maeStr = `±${Math.round(data.model.mae_manwon).toLocaleString()}만 원`;
          }
        }

        // 최근 청주시 실거래 중앙가
        let latestPriceStr = '-';
        if (data.latest_median_price) {
          try {
            latestPriceStr = formatPriceManwon(data.latest_median_price);
          } catch {
            latestPriceStr = `${Math.round(data.latest_median_price).toLocaleString()}만원`;
          }
        }

        // 월별 추이 포인트 가공 (실제 5~6개월 실거래 데이터)
        let processedPoints = [];
        if (monthly.length > 0) {
          const prices = monthly.map((p) => p.median_price || 0);
          const max = Math.max(...prices);
          const min = Math.min(...prices.filter((p) => p > 0));

          processedPoints = monthly.map((p, idx) => {
            const isLatest = idx === monthly.length - 1;
            // 35% ~ 88% 비율로 정규화
            const ratio = max > min ? (p.median_price - min) / (max - min) : 0.6;
            const height = `${Math.round(35 + ratio * 53)}%`;

            // 월 라벨: '2026-05' -> '5월'
            const monthNumber = p.month?.split('-')[1];
            const label = monthNumber ? `${parseInt(monthNumber, 10)}월` : p.month;

            let formatted = '-';
            try {
              formatted = formatPriceManwon(p.median_price);
            } catch {
              formatted = `${Math.round(p.median_price).toLocaleString()}만`;
            }

            return {
              month: p.month,
              label,
              price: p.median_price,
              formattedPrice: formatted,
              tradeCount: p.trade_count,
              height,
              isLatest,
            };
          });
        }

        setStats({
          totalTrades: totalTradesStr,
          recentTrades: recentTradesStr,
          modelMae: maeStr,
          latestPrice: latestPriceStr,
          apartmentCount: data.apartment_count ? `${data.apartment_count.toLocaleString()}개` : '601개',
          dataStartDate: data.data_start_date || '2024-01-01',
          dataEndDate: data.data_end_date || '2026-09-30',
          accuracyRate: data.model?.within_10_percent_rate
            ? `${(data.model.within_10_percent_rate * 100).toFixed(1)}%`
            : '82.2%',
          monthlyPoints: processedPoints,
        });
      } catch (error) {
        if (error.name !== 'AbortError') {
          console.error('메인 요약 API(/api/v1/summary) 호출 실패:', error);
        }
      }
    };

    fetchHomeStats();

    return () => {
      controller.abort();
    };
  }, []);

  // 빠른 검색 디바운스 처리
  useEffect(() => {
    const trimmed = searchQuery.trim();
    if (!trimmed) {
      setSearchResults([]);
      setIsSearchOpen(false);
      return;
    }

    const controller = new AbortController();
    const timer = setTimeout(async () => {
      setIsSearching(true);
      try {
        const data = await searchEnsembleApartments(trimmed, { limit: 6, signal: controller.signal });
        setSearchResults(data.items || []);
        setIsSearchOpen(true);
      } catch (err) {
        if (err.name !== 'AbortError') {
          setSearchResults([]);
        }
      } finally {
        setIsSearching(false);
      }
    }, 220);

    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [searchQuery]);

  // 검색 결과 외부 클릭 시 드롭다운 닫기
  useEffect(() => {
    function handleClickOutside(event) {
      if (searchContainerRef.current && !searchContainerRef.current.contains(event.target)) {
        setIsSearchOpen(false);
      }
    }
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  // 단지 선택 시 예측 페이지로 즉시 이동
  const handleSelectApartment = useCallback((apt) => {
    try {
      sessionStorage.setItem('econmetrics_preselected_apartment', JSON.stringify(apt));
    } catch {
      /* 무시 */
    }
    window.location.hash = '#/predict';
  }, []);

  // Top 3 단지 랭킹 조회
  useEffect(() => {
    const controller = new AbortController();
    setIsLoadingTopRank(true);

    getRankings({ sort: topRankSort, limit: 3, period: '3m' }, { signal: controller.signal })
      .then((data) => {
        setTopRankings(data.items || []);
      })
      .catch((err) => {
        if (err.name !== 'AbortError') {
          console.error('Top 3 랭킹 조회 실패:', err);
        }
      })
      .finally(() => {
        setIsLoadingTopRank(false);
      });

    return () => controller.abort();
  }, [topRankSort]);

  // 스크롤 감지 리빌 인터랙션
  useEffect(() => {
    const observerCallback = (entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          entry.target.classList.add(styles.active);
        }
      });
    };

    const observerOptions = { threshold: 0.15 };
    observerRef.current = new IntersectionObserver(observerCallback, observerOptions);
    const revealElements = document.querySelectorAll(`.${styles.reveal}`);

    revealElements.forEach((el) => observerRef.current.observe(el));

    return () => {
      if (observerRef.current) observerRef.current.disconnect();
    };
  }, []);

  return (
    <div className={styles.pageContainer}>
      {/* 1. 메인 히어로 섹션 */}
      <section className={styles.heroSection}>
        <div className={`${styles.heroText} ${styles.reveal}`}>
          <span className={styles.badge}>Data-Driven Real Estate AI</span>
          <h1 className={styles.mainTitle}>
            부동산 시장의 미래를<br />
            <span className={styles.highlight}>데이터로 예측하다</span>
          </h1>
          <p className={styles.subTitle}>
            국토교통부 실거래가 데이터와 머신러닝 알고리즘을 결합하여<br />
            가장 정밀한 아파트 시세 예측 및 전국 랭킹 분석을 제공합니다.
          </p>

          {/* 1-1. 아파트 단지 빠른 검색바 */}
          <div className={styles.quickSearchContainer} ref={searchContainerRef}>
            <div className={styles.searchBar}>
              <svg className={styles.searchIcon} fill="none" stroke="currentColor" viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
              </svg>
              <input
                type="text"
                className={styles.searchInput}
                placeholder="단지명이나 동 이름을 입력하세요 (예: 지웰시티, 복대동)..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                onFocus={() => {
                  if (searchResults.length > 0) setIsSearchOpen(true);
                }}
              />
              {isSearching && <span className={styles.searchSpinner}></span>}
              {searchQuery && !isSearching && (
                <button
                  type="button"
                  className={styles.clearSearchBtn}
                  onClick={() => {
                    setSearchQuery('');
                    setSearchResults([]);
                    setIsSearchOpen(false);
                  }}
                  aria-label="검색어 지우기"
                >
                  ✕
                </button>
              )}
            </div>

            {/* 자동완성 드롭다운 */}
            {isSearchOpen && searchResults.length > 0 && (
              <ul className={styles.searchDropdown}>
                {searchResults.map((apt) => (
                  <li
                    key={apt.apartment_id}
                    className={styles.searchItem}
                    onClick={() => handleSelectApartment(apt)}
                  >
                    <div className={styles.itemInfo}>
                      <div className={styles.itemName}>
                        {apt.display_name}
                        {apt.prediction_available && (
                          <span className={styles.availBadge}>예측 가능</span>
                        )}
                      </div>
                      <div className={styles.itemMeta}>
                        {apt.district_name} {apt.dong_name} · {apt.built_year}년 준공
                      </div>
                    </div>
                    <div className={styles.itemBadge}>
                      <span className={styles.tradesCount}>최근 {apt.recent_trades}건</span>
                      <span className={styles.itemArrow}>예측 →</span>
                    </div>
                  </li>
                ))}
              </ul>
            )}
            {isSearchOpen && searchResults.length === 0 && !isSearching && searchQuery.trim() && (
              <div className={styles.searchDropdownEmpty}>
                검색된 단지가 없습니다. 단지명 또는 동 이름을 확인해주세요.
              </div>
            )}
          </div>

          <div className={styles.heroButtons}>
            <a href="#/predict" className={styles.primaryBtn}>
              실시간 가격 예측
            </a>
            <a href="#/ranking" className={styles.secondaryBtn}>
              전국 집값 랭킹
            </a>
          </div>
        </div>

        {/* 2. 대시보드 그래픽 (실제 최근 월별 실거래 추이 연동) */}
        <div className={`${styles.heroImageWrapper} ${styles.reveal}`}>
          <div className={styles.mockupCard}>
            <div className={styles.mockupHeader}>
              <div className={styles.dots}>
                <span className={styles.dotRed}></span>
                <span className={styles.dotYellow}></span>
                <span className={styles.dotGreen}></span>
              </div>
              <span className={styles.mockupTitle}>EconMetrics AI Engine v2.4</span>
            </div>
            
            <div className={styles.mockupBody}>
              <div className={styles.mockupStatRow}>
                <div className={styles.miniCard}>
                  <span className={styles.miniCardLabel}>최근 청주시 중앙 시세</span>
                  <span className={styles.miniCardValue}>{stats.latestPrice}</span>
                </div>
                <div className={styles.miniCard}>
                  <span className={styles.miniCardLabel}>예측 평균 오차</span>
                  <span className={styles.miniCardValue}>{stats.modelMae}</span>
                </div>
              </div>

              {/* 2-1. 실제 월별 시세 추이 인터랙티브 차트 */}
              <div className={styles.chartWrapper}>
                <div className={styles.chartHeader}>
                  <span className={styles.chartTitle}>최근 5개월 실거래 추이</span>
                  <span className={styles.chartSubtitle}>월별 실거래 중앙값</span>
                </div>
                <div className={styles.chartContainer}>
                  <div className={styles.chartBarGroup}>
                    {stats.monthlyPoints.length > 0 ? (
                      stats.monthlyPoints.map((pt) => (
                        <div key={pt.month} className={styles.barColumn}>
                          <div className={styles.barTooltip}>
                            <span className={styles.tooltipPrice}>{pt.formattedPrice}</span>
                            <span className={styles.tooltipTrades}>{pt.tradeCount}건 거래</span>
                          </div>
                          <div
                            className={pt.isLatest ? styles.barHighlight : styles.bar}
                            style={{ height: pt.height }}
                          />
                          <span className={`${styles.barMonthLabel} ${pt.isLatest ? styles.monthHighlight : ''}`}>
                            {pt.label}
                          </span>
                        </div>
                      ))
                    ) : (
                      // 데이터 로딩 전 fallback
                      ['40%', '65%', '50%', '85%', '70%'].map((h, i) => (
                        <div key={i} className={styles.barColumn}>
                          <div className={i === 3 ? styles.barHighlight : styles.bar} style={{ height: h }} />
                        </div>
                      ))
                    )}
                  </div>
                  <div className={styles.chartGridLine}></div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* 3. 통계 카운터: 실거래가 데이터, 최근 청주시 아파트 거래 횟수, 신뢰도 순서 */}
      <section className={`${styles.statsSection} ${styles.reveal}`}>
        <div className={styles.statBox}>
          <h3>{stats.totalTrades}</h3>
          <p>누적 학습 실거래가 데이터</p>
        </div>
        <div className={styles.statDivider}></div>
        <div className={styles.statBox}>
          <h3>{stats.recentTrades}</h3>
          <p>최근 청주시 아파트 거래 횟수</p>
        </div>
        <div className={styles.statDivider}></div>
        <div className={styles.statBox}>
          <h3>{stats.modelMae}</h3>
          <p>예측 모델 평균 오차</p>
        </div>
      </section>

      {/* 4. 데이터 기준일 및 분석 커버리지 배너 (투명성 강화) */}
      <section className={`${styles.coverageSection} ${styles.reveal}`}>
        <div className={styles.coverageBanner}>
          <div className={styles.coverageHeader}>
            <div className={styles.coverageIcon}>
              <svg fill="none" stroke="currentColor" viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 12l2 2 4-4m5.618-4.016A11.955 11.955 0 0112 2.944a11.955 11.955 0 01-8.618 3.04A12.02 12.02 0 003 9c0 5.591 3.824 10.29 9 11.622 5.176-1.332 9-6.03 9-11.622 0-1.042-.133-2.052-.382-3.016z" />
              </svg>
            </div>
            <div>
              <h4 className={styles.coverageTitle}>국토교통부 실거래가 기반 투명한 검증 데이터</h4>
              <p className={styles.coverageDesc}>
                EconMetrics는 비현실적인 추정이 아닌, 공식 검증된 실거래 데이터와 머신러닝 예측 오차 범위를 투명하게 공개합니다.
              </p>
            </div>
          </div>
          <div className={styles.coverageBadges}>
            <div className={styles.coverageBadgeItem}>
              <span className={styles.badgeItemLabel}>데이터 수집 기준</span>
              <strong className={styles.badgeItemValue}>2024.01 ~ 2026.09 ({stats.totalTrades})</strong>
            </div>
            <div className={styles.badgeDivider}></div>
            <div className={styles.coverageBadgeItem}>
              <span className={styles.badgeItemLabel}>분석 커버리지</span>
              <strong className={styles.badgeItemValue}>청주시 4개 구 전역 ({stats.apartmentCount} 단지)</strong>
            </div>
            <div className={styles.badgeDivider}></div>
            <div className={styles.coverageBadgeItem}>
              <span className={styles.badgeItemLabel}>예측 검증 오차</span>
              <strong className={styles.badgeItemValue}>MAE {stats.modelMae} (오차 10% 이내 {stats.accuracyRate})</strong>
            </div>
          </div>
        </div>
      </section>

      {/* 5. 최근 청주시 실거래 Top 3 미니 프리뷰 섹션 */}
      <section className={`${styles.topPreviewSection} ${styles.reveal}`}>
        <div className={styles.topPreviewHeader}>
          <div>
            <span className={styles.subBadge}>Market Insights</span>
            <h2 className={styles.previewTitle}>최근 청주시 실거래 대표 단지 Top 3</h2>
            <p className={styles.previewSubTitle}>최근 3개월 국토교통부 실거래 중앙값 기준 대표 단지 현황입니다.</p>
          </div>
          <div className={styles.tabGroup}>
            <button
              type="button"
              className={`${styles.tabBtn} ${topRankSort === 'price' ? styles.tabActive : ''}`}
              onClick={() => setTopRankSort('price')}
            >
              최고가 순
            </button>
            <button
              type="button"
              className={`${styles.tabBtn} ${topRankSort === 'trade_count' ? styles.tabActive : ''}`}
              onClick={() => setTopRankSort('trade_count')}
            >
              거래 활발 순
            </button>
          </div>
        </div>

        <div className={styles.topCardsGrid}>
          {isLoadingTopRank ? (
            <div className={styles.loadingBox}>
              <span className={styles.searchSpinner}></span>
              <p>단지 랭킹을 불러오는 중입니다...</p>
            </div>
          ) : (
            topRankings.map((item) => (
              <div key={item.apartment_id} className={styles.topCard}>
                <div className={styles.topCardHeader}>
                  <span className={`${styles.rankBadge} ${styles[`rank${item.rank}`] || styles.rankDefault}`}>
                    {item.rank}위
                  </span>
                  <span className={styles.topCardTrades}>최근 {item.trade_count}건 거래</span>
                </div>
                <h3 className={styles.topCardName}>{item.name}</h3>
                <p className={styles.topCardMeta}>
                  {item.district_name} {item.dong_name} · {item.built_year}년 준공
                </p>
                <div className={styles.topCardPriceBox}>
                  <span className={styles.priceLabel}>대표면적 {Math.round(item.representative_area)}㎡ 중앙가</span>
                  <strong className={styles.priceValue}>{formatPriceManwon(item.median_price)}</strong>
                </div>
                <div className={styles.topCardActions}>
                  <button
                    type="button"
                    className={styles.predictBtn}
                    onClick={() => handleSelectApartment({
                      apartment_id: item.apartment_id,
                      name: item.name,
                      display_name: item.name,
                      district_name: item.district_name,
                      dong_name: item.dong_name,
                      built_year: item.built_year,
                      prediction_available: true,
                    })}
                  >
                    시세 예측하기 <span>→</span>
                  </button>
                </div>
              </div>
            ))
          )}
        </div>

        <div className={styles.viewMoreRow}>
          <a href="#/ranking" className={styles.viewMoreLink}>
            전국 집값 랭킹 전체보기 <span>→</span>
          </a>
        </div>
      </section>

      {/* 6. 핵심 분석 서비스 카드 */}
      <section className={styles.featureSection}>
        <div className={`${styles.sectionHeader} ${styles.reveal}`}>
          <h2>핵심 분석 서비스</h2>
          <p>원하는 부동산 정보를 한눈에 파악하세요</p>
        </div>

        <div className={styles.cardGrid}>
          {/* 가격 예측 카드 */}
          <a href="#/predict" className={`${styles.featureCard} ${styles.reveal}`}>
            <div className={styles.cardHeaderBox}>
              <div className={styles.iconCircle}>
                <svg fill="none" stroke="currentColor" viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M7 12l3-3 3 3 4-4M8 21l4-4 4 4M3 4h18M4 4h16v12a1 1 0 01-1 1H5a1 1 0 01-1-1V4z"></path>
                </svg>
              </div>
              <span className={styles.cardTag}>AI Prediction</span>
            </div>
            <div className={styles.cardBody}>
              <h3>아파트 가격 예측</h3>
              <p>
                지역, 전용면적, 세대수, 준공연도 등 세부 조건에 따른
                향후 실거래 예상 가격을 분석합니다.
              </p>
              <div className={styles.cardArrow}>
                예측 시작하기 <span>→</span>
              </div>
            </div>
          </a>

          {/* 집값 랭킹 카드 */}
          <a href="#/ranking" className={`${styles.featureCard} ${styles.reveal}`}>
            <div className={styles.cardHeaderBox}>
              <div className={styles.iconCircle}>
                <svg fill="none" stroke="currentColor" viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z"></path>
                </svg>
              </div>
              <span className={styles.cardTag}>Ranking & Insights</span>
            </div>
            <div className={styles.cardBody}>
              <h3>전국 집값 랭킹</h3>
              <p>
                전국 주요 지역별 최고가 아파트 순위부터 상승률 top 단지까지
                한눈에 파악할 수 있는 대시보드를 제공합니다.
              </p>
              <div className={styles.cardArrow}>
                랭킹 조회하기 <span>→</span>
              </div>
            </div>
          </a>
        </div>
      </section>
    </div>
  );
}
