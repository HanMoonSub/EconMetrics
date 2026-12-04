import React, { useState, useEffect, useRef, useCallback } from 'react';
import styles from './RankingPage.module.css';

// 만원 단위 숫자를 '억' 단위 문자열로 변환 (예: 115250 -> "11.53억")
function formatToEok(manwonValue) {
  const num = Number(manwonValue);
  if (!Number.isFinite(num) || num <= 0) return '-';
  const eok = num / 10000;
  return `${Number(eok.toFixed(2))}억`;
}

// 정렬 기준별 그래프 메타데이터 및 값 포맷
function getChartMetricConfig(sortBy) {
  if (sortBy === 'trade_count') {
    return {
      titleSuffix: '월별 거래량 추이',
      strokeColor: '#a8732f',
      fillColor: '#b5823f',
      labelColor: '#7a5214',
      allowZero: true,
      formatValue: (val) => {
        const num = Number(val);
        if (!Number.isFinite(num)) return '-';
        return `${Math.round(num)}건`;
      },
    };
  }
  if (sortBy === 'change_rate') {
    return {
      titleSuffix: '월별 가격변동률 추이',
      strokeColor: '#dc2626',
      fillColor: '#ef4444',
      labelColor: '#991b1b',
      allowZero: false,
      formatValue: (val) => {
        const num = Number(val);
        if (!Number.isFinite(num)) return '-';
        const rounded = Number(num.toFixed(2));
        return `${rounded > 0 ? '+' : ''}${rounded}%`;
      },
    };
  }
  return {
    titleSuffix: '시간별 가격 추이',
    strokeColor: '#2d3a56',
    fillColor: '#3d4d70',
    labelColor: '#1f2a3d',
    allowZero: false,
    formatValue: (val) => formatToEok(val),
  };
}

// trendPoints 배열에서 현재 정렬 기준(sortBy)에 맞는 시리즈 추출
function buildMetricSeries(points, sortBy) {
  if (!Array.isArray(points) || points.length === 0) return [];

  if (sortBy === 'trade_count') {
    return points
      .map((pt, idx) => {
        const raw = pt.trade_count ?? pt.count ?? pt.trades ?? pt.volume;
        const val = Number(raw);
        if (!Number.isFinite(val)) return null;
        return {
          month: pt.month || `${idx + 1}월`,
          value: val,
        };
      })
      .filter(Boolean);
  }

  if (sortBy === 'change_rate') {
    const hasExplicitRate = points.some((pt) => Number.isFinite(Number(pt.change_rate)));
    if (hasExplicitRate) {
      return points
        .map((pt, idx) => {
          const val = Number(pt.change_rate);
          if (!Number.isFinite(val)) return null;
          return {
            month: pt.month || `${idx + 1}월`,
            value: val,
          };
        })
        .filter(Boolean);
    }

    // 백엔드 trend 응답에 change_rate 필드가 없으면 월별 median_price 전월 대비 변동률(%) 계산
    const validPrices = points
      .map((pt, idx) => ({
        month: pt.month || `${idx + 1}월`,
        price: Number(pt.median_price),
      }))
      .filter((item) => Number.isFinite(item.price) && item.price > 0);

    return validPrices.map((item, idx) => {
      if (idx === 0) {
        return { month: item.month, value: 0 };
      }
      const prevPrice = validPrices[idx - 1].price;
      const rate = prevPrice > 0 ? ((item.price - prevPrice) / prevPrice) * 100 : 0;
      return {
        month: item.month,
        value: Number(rate.toFixed(2)),
      };
    });
  }

  return points
    .map((pt, idx) => {
      const val = Number(pt.median_price);
      if (!Number.isFinite(val) || val <= 0) return null;
      return {
        month: pt.month || `${idx + 1}월`,
        value: val,
      };
    })
    .filter(Boolean);
}

export default function RankingPage() {
  const [selectedDong, setSelectedDong] = useState('전체');
  const [sortBy, setSortBy] = useState('price'); // 'price' | 'change_rate' | 'trade_count'
  const [rankingList, setRankingList] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  // 패널 열림 여부(isPanelOpen)와 표시할 아파트 데이터(activeApt)를 분리하여 부드럽게 개폐
  const [activeApt, setActiveApt] = useState(null);
  const [isPanelOpen, setIsPanelOpen] = useState(false);
  const [trendPoints, setTrendPoints] = useState([]);
  const [trendLoading, setTrendLoading] = useState(false);

  const mainLayoutRef = useRef(null);
  const sideCardRef = useRef(null);
  const desiredViewportTopRef = useRef(24);
  const targetTopRef = useRef(0);
  const currentTopRef = useRef(0);
  const rafIdRef = useRef(null);
  const clearDataTimerRef = useRef(null);

  // 현재 스크롤과 클릭한 행의 뷰포트 기준 위치로부터 목표 Y좌표 계산
  const computeTargetTop = useCallback(() => {
    if (!mainLayoutRef.current) return 0;

    const layoutRect = mainLayoutRef.current.getBoundingClientRect();
    const cardHeight = sideCardRef.current?.offsetHeight || 440;
    const maxTopInLayout = Math.max(0, mainLayoutRef.current.offsetHeight - cardHeight);

    const maxViewportTop = Math.max(24, window.innerHeight - cardHeight - 24);
    const clampedViewportTop = Math.min(
      Math.max(24, desiredViewportTopRef.current),
      maxViewportTop
    );

    const nextTop = clampedViewportTop - layoutRect.top;
    return Math.min(Math.max(0, nextTop), maxTopInLayout);
  }, []);

  // 카드의 transform을 스르륵 보간하며 갱신하는 애니메이션 루프
  const startSmoothFollowLoop = useCallback(
    (snapImmediately = false) => {
      targetTopRef.current = computeTargetTop();
      if (snapImmediately) {
        currentTopRef.current = targetTopRef.current;
      }

      if (rafIdRef.current) {
        cancelAnimationFrame(rafIdRef.current);
        rafIdRef.current = null;
      }

      const tick = () => {
        targetTopRef.current = computeTargetTop();
        const diff = targetTopRef.current - currentTopRef.current;

        if (Math.abs(diff) < 0.35) {
          currentTopRef.current = targetTopRef.current;
        } else {
          currentTopRef.current += diff * 0.14;
        }

        if (sideCardRef.current) {
          const slideX = isPanelOpen ? 0 : 24;
          const scale = isPanelOpen ? 1 : 0.98;
          sideCardRef.current.style.transform = `translate3d(${slideX}px, ${currentTopRef.current.toFixed(
            2
          )}px, 0) scale(${scale})`;
        }

        rafIdRef.current = requestAnimationFrame(tick);
      };

      rafIdRef.current = requestAnimationFrame(tick);
    },
    [computeTargetTop, isPanelOpen]
  );

  // 아파트 추이 데이터 조회 공통 함수
  const loadApartmentTrend = useCallback(async (item) => {
    const fallbackPoints = Array.isArray(item.sparkline)
      ? item.sparkline
          .filter((val) => val !== null && val !== undefined && Number.isFinite(Number(val)))
          .map((val, idx) => ({
            month: `${idx + 1}구간`,
            median_price: Number(val),
          }))
      : [];

    if (!item.apartment_id) {
      setTrendPoints(fallbackPoints);
      return;
    }

    try {
      setTrendLoading(true);
      const res = await fetch(
        `/api/v1/apartments/${encodeURIComponent(item.apartment_id)}/trend?months=12`
      );
      if (res.ok) {
        const trendData = await res.json();
        const points = Array.isArray(trendData.points) ? trendData.points : [];
        setTrendPoints(points.length > 0 ? points : fallbackPoints);
      } else {
        setTrendPoints(fallbackPoints);
      }
    } catch (err) {
      console.error(err);
      setTrendPoints(fallbackPoints);
    } finally {
      setTrendLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!isPanelOpen) {
      if (rafIdRef.current) {
        cancelAnimationFrame(rafIdRef.current);
        rafIdRef.current = null;
      }
      return;
    }

    startSmoothFollowLoop(false);

    const handleScrollOrResize = () => {
      targetTopRef.current = computeTargetTop();
      if (!rafIdRef.current) {
        startSmoothFollowLoop(false);
      }
    };

    window.addEventListener('scroll', handleScrollOrResize, { passive: true });
    window.addEventListener('resize', handleScrollOrResize);

    return () => {
      window.removeEventListener('scroll', handleScrollOrResize);
      window.removeEventListener('resize', handleScrollOrResize);
      if (rafIdRef.current) {
        cancelAnimationFrame(rafIdRef.current);
        rafIdRef.current = null;
      }
    };
  }, [isPanelOpen, startSmoothFollowLoop, computeTargetTop, trendPoints.length, trendLoading, sortBy]);

  useEffect(() => {
    return () => {
      if (clearDataTimerRef.current) {
        clearTimeout(clearDataTimerRef.current);
      }
      if (rafIdRef.current) {
        cancelAnimationFrame(rafIdRef.current);
      }
    };
  }, []);

  // 오른쪽 그래프 패널을 접으면서 닫기
  const closeTrendPanel = () => {
    setIsPanelOpen(false);
    if (clearDataTimerRef.current) {
      clearTimeout(clearDataTimerRef.current);
    }
    clearDataTimerRef.current = setTimeout(() => {
      setActiveApt(null);
      setTrendPoints([]);
      currentTopRef.current = 0;
      targetTopRef.current = 0;
    }, 440);
  };

  // 백엔드 시세·랭킹 API (/api/v1/rankings) 호출
  useEffect(() => {
    const controller = new AbortController();

    async function fetchRankingData() {
      try {
        setLoading(true);
        setError(null);
        const params = new URLSearchParams({
          sort: sortBy,
          limit: '20',
        });
        if (selectedDong !== '전체') {
          params.set('dong', selectedDong);
        }

        const response = await fetch(`/api/v1/rankings?${params.toString()}`, {
          signal: controller.signal,
        });
        if (!response.ok) {
          throw new Error('랭킹 데이터를 불러오는 데 실패했습니다.');
        }
        const data = await response.json();
        setRankingList(Array.isArray(data.items) ? data.items : []);
      } catch (err) {
        if (err.name === 'AbortError') return;
        console.error(err);
        setError(err.message);
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      }
    }

    fetchRankingData();
    return () => controller.abort();
  }, [sortBy, selectedDong]);

  // 정렬 기준이 바뀌어도 선택된 단지는 유지하면서 해당 단지의 최신 요약 수치만 동기화
  useEffect(() => {
    if (!isPanelOpen || !activeApt || rankingList.length === 0) return;

    const currentKey = activeApt.apartment_id || activeApt.name;
    const matchedItem = rankingList.find(
      (item) => (item.apartment_id || item.name) === currentKey
    );
    if (matchedItem) {
      setActiveApt((prev) => (prev ? { ...prev, ...matchedItem } : matchedItem));
    }
  }, [rankingList, isPanelOpen]);

  // 아파트 행 클릭 시 해당 행 높이에서 열리고 이후 위/아래 스크롤을 스르륵 추종
  const handleSelectApartment = async (item, rowElement) => {
    if (clearDataTimerRef.current) {
      clearTimeout(clearDataTimerRef.current);
      clearDataTimerRef.current = null;
    }

    const currentKey = activeApt?.apartment_id || activeApt?.name;
    const targetKey = item.apartment_id || item.name;

    if (isPanelOpen && currentKey && currentKey === targetKey) {
      closeTrendPanel();
      return;
    }

    const wasClosed = !isPanelOpen;

    if (rowElement && mainLayoutRef.current) {
      const rowRect = rowElement.getBoundingClientRect();
      const estimatedCardHeight = sideCardRef.current?.offsetHeight || 440;
      const maxViewportTop = Math.max(24, window.innerHeight - estimatedCardHeight - 24);
      desiredViewportTopRef.current = Math.min(Math.max(24, rowRect.top), maxViewportTop);
    }

    setActiveApt(item);
    requestAnimationFrame(() => {
      setIsPanelOpen(true);
      const nextTop = computeTargetTop();
      targetTopRef.current = nextTop;
      if (wasClosed) {
        currentTopRef.current = nextTop;
      }
      if (sideCardRef.current) {
        sideCardRef.current.style.transform = `translate3d(0px, ${currentTopRef.current.toFixed(
          2
        )}px, 0) scale(1)`;
      }
    });
    setTrendPoints([]);

    await loadApartmentTrend(item);
  };

  // 백엔드에서 동 필터를 지원하지 않는 응답이 올 경우에 대비한 2차 필터링
  const filteredData =
    selectedDong === '전체'
      ? rankingList
      : rankingList.filter((item) => !item.dong_name || item.dong_name === selectedDong);

  const sortOptions = [
    { key: 'price', label: '가격순' },
    { key: 'change_rate', label: '가격변동순' },
    { key: 'trade_count', label: '거래량순' },
  ];

  // 현재 정렬 기준(sortBy)에 맞는 그래프 지표 및 데이터 계산
  const metricConfig = getChartMetricConfig(sortBy);
  const metricSeries = buildMetricSeries(trendPoints, sortBy);

  // 선 그래프(SVG) 계산 (720 x 360)
  const svgWidth = 720;
  const svgHeight = 360;
  const padLeft = 64;
  const padRight = 28;
  const padTop = 32;
  const padBottom = 54;
  const plotWidth = svgWidth - padLeft - padRight;
  const plotHeight = svgHeight - padTop - padBottom;

  const numericValues = metricSeries
    .map((pt) => Number(pt.value))
    .filter((val) => Number.isFinite(val));

  const rawMin = numericValues.length > 0 ? Math.min(...numericValues) : 0;
  const rawMax = numericValues.length > 0 ? Math.max(...numericValues) : 0;
  const hasSpread = rawMax > rawMin;
  const padAmount = hasSpread
    ? (rawMax - rawMin) * 0.12
    : Math.max(Math.abs(rawMax) * 0.1, sortBy === 'trade_count' ? 2 : 1);

  const minVal =
    sortBy === 'change_rate'
      ? rawMin - padAmount
      : Math.max(0, rawMin - padAmount);
  const maxVal = rawMax + padAmount;
  const rangeVal = Math.max(maxVal - minVal, 0.0001);

  const chartCoords = metricSeries.map((pt, idx) => {
    const val = Number(pt.value) || 0;
    const x =
      metricSeries.length > 1
        ? padLeft + (idx / (metricSeries.length - 1)) * plotWidth
        : padLeft + plotWidth / 2;
    const normalized = Math.min(1, Math.max(0, (val - minVal) / rangeVal));
    const y = padTop + plotHeight - normalized * plotHeight;
    return {
      x,
      y,
      val,
      month: pt.month || `${idx + 1}월`,
    };
  });

  const linePathD = chartCoords
    .map((coord, idx) => `${idx === 0 ? 'M' : 'L'} ${coord.x.toFixed(1)} ${coord.y.toFixed(1)}`)
    .join(' ');

  const areaPathD =
    chartCoords.length > 1
      ? `${linePathD} L ${chartCoords[chartCoords.length - 1].x.toFixed(1)} ${(
          padTop + plotHeight
        ).toFixed(1)} L ${chartCoords[0].x.toFixed(1)} ${(padTop + plotHeight).toFixed(1)} Z`
      : '';

  const fixedPillBtnStyle = (active, activeBg, activeBorder, activeColor) => ({
    boxSizing: 'border-box',
    height: '36px',
    padding: '0 15px',
    lineHeight: '34px',
    borderRadius: '2px',
    border: `1px solid ${active ? activeBorder : '#e6ddd0'}`,
    background: active ? activeBg : 'transparent',
    color: active ? activeColor : '#4a4238',
    fontSize: '13px',
    fontWeight: 500,
    cursor: 'pointer',
    whiteSpace: 'nowrap',
    flexShrink: 0,
    transition: 'background-color 0.15s ease, color 0.15s ease, border-color 0.15s ease',
  });

  const smoothCurve = 'cubic-bezier(0.16, 1, 0.3, 1)';
  const gradientId = `metricLineFill-${sortBy}`;

  return (
    <div
      className={styles.rankingContainer}
      style={{
        boxSizing: 'border-box',
        width: '100%',
        maxWidth: '1280px',
        margin: '0 auto',
        padding: '72px 40px 112px',
      }}
    >
      <header className={styles.pageHead}>
        <span className={styles.pageEyebrow}>Market Ranking</span>
        <h1 className={styles.pageTitle}>청주시 집값 랭킹</h1>
        <p className={styles.pageDesc}>실거래 중앙값으로 매긴 단지 순위입니다. 단지를 누르면 월별 추이를 볼 수 있어요.</p>
      </header>

      {/* 상단 필터 및 정렬 바 */}
      <div
        className={styles.filterBar}
        style={{
          boxSizing: 'border-box',
          width: '100%',
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          flexWrap: 'wrap',
          gap: '16px',
          background: '#fbf9f5',
          border: '1px solid #e6ddd0',
          borderRadius: '4px',
          padding: '18px 24px',
          marginBottom: '20px',
          boxShadow: 'var(--shadow)',
        }}
      >
        {/* 좌측: 지역(동) 필터 */}
        <div className={styles.filterSection} style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
          <span
            className={styles.filterLabel}
            style={{ fontSize: '12px', fontWeight: 600, color: '#7a7064' }}
          >
            지역 (청주시 흥덕구)
          </span>
          <div className={styles.regionTags} style={{ display: 'flex', flexWrap: 'wrap', gap: '8px' }}>
            {['전체', '복대동', '가경동', '오송읍', '송절동'].map((dong) => {
              const active = selectedDong === dong;
              return (
                <button
                  key={dong}
                  type="button"
                  className={`${styles.tagBtn} ${active ? styles.activeTag : ''}`}
                  onClick={() => setSelectedDong(dong)}
                  style={fixedPillBtnStyle(active, '#0b0f14', '#0b0f14', '#e3b873')}
                >
                  {dong}
                </button>
              );
            })}
          </div>
        </div>

        {/* 우측: 정렬 기준 */}
        <div className={styles.filterSection} style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
          <span
            className={styles.filterLabel}
            style={{ fontSize: '12px', fontWeight: 600, color: '#7a7064' }}
          >
            정렬 기준
          </span>
          <div className={styles.regionTags} style={{ display: 'flex', gap: '8px' }}>
            {sortOptions.map((opt) => {
              const active = sortBy === opt.key;
              return (
                <button
                  key={opt.key}
                  type="button"
                  className={`${styles.tagBtn} ${active ? styles.activeTag : ''}`}
                  onClick={() => setSortBy(opt.key)}
                  style={fixedPillBtnStyle(active, '#f3e8d6', '#c99a57', '#17140f')}
                >
                  {opt.label}
                </button>
              );
            })}
          </div>
        </div>
      </div>

      {/* 메인 영역 */}
      <div
        ref={mainLayoutRef}
        className={styles.mainLayout}
        style={{
          position: 'relative',
          boxSizing: 'border-box',
          width: '100%',
          display: 'flex',
          alignItems: 'stretch',
          overflow: 'visible',
        }}
      >
        {/* 좌측/중앙: 메인 랭킹 테이블 카드 */}
        <div
          className={styles.centerCard}
          style={{
            boxSizing: 'border-box',
            flex: '1 1 0%',
            minWidth: 0,
            background: '#fbf9f5',
            border: '1px solid #e6ddd0',
            borderRadius: '4px',
            padding: '8px 0',
            boxShadow: 'var(--shadow)',
            overflowX: 'auto',
            transition: `all 0.42s ${smoothCurve}`,
          }}
        >
          {loading ? (
            <div style={{ textAlign: 'center', padding: '56px 20px', color: '#7a7064', fontSize: '14px' }}>
              실거래 랭킹 데이터를 불러오는 중입니다...
            </div>
          ) : error ? (
            <div style={{ textAlign: 'center', padding: '56px 20px', color: '#dc2626', fontSize: '14px' }}>
              에러 발생: {error}
            </div>
          ) : filteredData.length === 0 ? (
            <div style={{ textAlign: 'center', padding: '56px 20px', color: '#7a7064', fontSize: '14px' }}>
              선택한 조건에 해당하는 아파트 데이터가 없습니다.
            </div>
          ) : (
            <table
              className={styles.rankTable}
              style={{
                width: '100%',
                borderCollapse: 'collapse',
                fontVariantNumeric: 'tabular-nums',
              }}
            >
              <thead>
                <tr
                  style={{
                    borderBottom: '1px solid #e6ddd0',
                    color: '#8b8379',
                    fontSize: '11px',
                    fontWeight: 500,
                    letterSpacing: '0.12em',
                    textAlign: 'left',
                  }}
                >
                  <th style={{ padding: '14px 20px', width: '76px' }}>순위</th>
                  <th style={{ padding: '14px 16px' }}>아파트명</th>
                  <th style={{ padding: '14px 16px', width: '110px' }}>위치</th>
                  <th style={{ padding: '14px 16px', width: '130px', textAlign: 'right' }}>가격</th>
                  <th style={{ padding: '14px 24px', width: '130px', textAlign: 'right' }}>가격변동률</th>
                </tr>
              </thead>
              <tbody>
                {filteredData.map((item, index) => {
                  const aptName = item.name;
                  const location = item.dong_name;
                  const price = item.median_price;
                  const changeRate = item.change_rate;

                  const isUp = changeRate > 0;
                  const isDown = changeRate < 0;
                  const formattedChange =
                    changeRate !== undefined && changeRate !== null
                      ? `${changeRate > 0 ? '+' : ''}${changeRate}%`
                      : '-';

                  const isSelected =
                    isPanelOpen &&
                    activeApt &&
                    (activeApt.apartment_id || activeApt.name) ===
                      (item.apartment_id || item.name);

                  return (
                    <tr
                      key={item.apartment_id || index}
                      onClick={(e) => handleSelectApartment(item, e.currentTarget)}
                      style={{
                        cursor: 'pointer',
                        borderBottom: '1px solid #f3ede4',
                        backgroundColor: isSelected ? '#f3e8d6' : 'transparent',
                        boxShadow: isSelected ? 'inset 2px 0 0 #c99a57' : 'none',
                        transition: 'background-color 0.2s ease',
                      }}
                      onMouseEnter={(e) => {
                        if (!isSelected) e.currentTarget.style.backgroundColor = '#f6f1e9';
                      }}
                      onMouseLeave={(e) => {
                        if (!isSelected) e.currentTarget.style.backgroundColor = 'transparent';
                      }}
                    >
                      <td style={{ padding: '15px 20px' }}>
                        <span
                          className={`${styles.rankBadge} ${
                            index === 0
                              ? styles.gold
                              : index === 1
                              ? styles.silver
                              : index === 2
                              ? styles.bronze
                              : ''
                          }`}
                        >
                          {String(item.rank || index + 1).padStart(2, '0')}
                        </span>
                      </td>

                      <td
                        className={styles.aptName}
                        style={{
                          padding: '15px 16px',
                          fontWeight: 600,
                          color: isSelected ? '#3b2a1e' : '#1f1a15',
                          fontSize: '14px',
                          transition: 'color 0.2s ease',
                        }}
                      >
                        {aptName || '정보 없음'}
                      </td>

                      <td
                        className={styles.locText}
                        style={{ padding: '15px 16px', color: '#5f554a', fontSize: '13px' }}
                      >
                        {location || '흥덕구'}
                      </td>

                      <td
                        className={styles.priceText}
                        style={{
                          padding: '15px 16px',
                          textAlign: 'right',
                          fontFamily: 'var(--serif)',
                          fontWeight: 500,
                          color: '#17140f',
                          fontSize: '16px',
                        }}
                      >
                        {formatToEok(price)}
                      </td>

                      <td
                        className={isUp ? styles.up : isDown ? styles.down : ''}
                        style={{
                          padding: '15px 24px',
                          textAlign: 'right',
                          fontWeight: 600,
                          fontSize: '13px',
                          color: isUp ? '#b3392f' : isDown ? '#2f5fa8' : '#8b8379',
                        }}
                      >
                        {formattedChange}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>

        {/* 우측 슬라이드 & 스르륵 보간 추종 그래프 패널 */}
        <div
          style={{
            position: 'relative',
            boxSizing: 'border-box',
            flex: '0 0 auto',
            width: isPanelOpen ? '600px' : '0px',
            marginLeft: isPanelOpen ? '24px' : '0px',
            opacity: isPanelOpen ? 1 : 0,
            overflow: 'visible',
            pointerEvents: isPanelOpen ? 'auto' : 'none',
            transition: `width 0.42s ${smoothCurve}, margin-left 0.42s ${smoothCurve}, opacity 0.34s ease`,
            zIndex: 10,
          }}
        >
          {activeApt && (
            <div
              ref={sideCardRef}
              className={styles.sideCard}
              style={{
                position: 'absolute',
                top: 0,
                left: 0,
                boxSizing: 'border-box',
                width: '600px',
                background: '#fbf9f5',
                border: '1px solid #e6ddd0',
                borderRadius: '4px',
                padding: '24px',
                boxShadow: 'var(--shadow)',
                willChange: 'transform',
                transform: isPanelOpen
                  ? `translate3d(0px, ${currentTopRef.current}px, 0) scale(1)`
                  : `translate3d(24px, ${currentTopRef.current}px, 0) scale(0.98)`,
                transition: 'opacity 0.34s ease',
              }}
            >
              <div
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'flex-start',
                  gap: '12px',
                  marginBottom: '18px',
                  paddingBottom: '14px',
                  borderBottom: '1px solid #f3ede4',
                }}
              >
                <div>
                  <h3
                    className={styles.cardTitle}
                    style={{ margin: 0, fontSize: '22px', fontWeight: 400, color: '#17140f' }}
                  >
                    {activeApt.name || '선택 단지'} {metricConfig.titleSuffix}
                  </h3>
                  <div style={{ marginTop: '6px', fontSize: '13px', color: '#7a7064' }}>
                    {activeApt.dong_name || '흥덕구'} · 현재{' '}
                    <strong style={{ color: '#1f1a15' }}>{formatToEok(activeApt.median_price)}</strong> · 변동률{' '}
                    <strong style={{ color: '#1f1a15' }}>
                      {activeApt.change_rate !== undefined && activeApt.change_rate !== null
                        ? `${activeApt.change_rate > 0 ? '+' : ''}${activeApt.change_rate}%`
                        : '-'}
                    </strong>{' '}
                    · 거래량 <strong style={{ color: '#1f1a15' }}>{activeApt.trade_count ?? '-'}</strong>건
                  </div>
                </div>
                <button
                  type="button"
                  onClick={closeTrendPanel}
                  style={{
                    border: '1px solid #e6ddd0',
                    background: '#faf6f0',
                    color: '#5f554a',
                    borderRadius: '8px',
                    padding: '6px 12px',
                    cursor: 'pointer',
                    fontSize: '13px',
                    fontWeight: 500,
                    flexShrink: 0,
                  }}
                >
                  닫기
                </button>
              </div>

              {trendLoading ? (
                <div style={{ padding: '72px 0', textAlign: 'center', fontSize: '14px', color: '#7a7064' }}>
                  추이 데이터를 불러오는 중...
                </div>
              ) : chartCoords.length > 0 ? (
                <div>
                  <svg
                    viewBox={`0 0 ${svgWidth} ${svgHeight}`}
                    style={{ width: '100%', height: 'auto', display: 'block' }}
                  >
                    <defs>
                      <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
                        <stop offset="0%" stopColor={metricConfig.fillColor} stopOpacity="0.18" />
                        <stop offset="100%" stopColor={metricConfig.fillColor} stopOpacity="0.0" />
                      </linearGradient>
                    </defs>

                    <line
                      x1={padLeft}
                      y1={padTop}
                      x2={svgWidth - padRight}
                      y2={padTop}
                      stroke="#e6ddd0"
                      strokeDasharray="4 4"
                    />
                    <text x={padLeft - 10} y={padTop + 4} textAnchor="end" fontSize="13" fill="#7a7064">
                      {metricConfig.formatValue(maxVal)}
                    </text>

                    <line
                      x1={padLeft}
                      y1={padTop + plotHeight}
                      x2={svgWidth - padRight}
                      y2={padTop + plotHeight}
                      stroke="#d8cab6"
                    />
                    <text
                      x={padLeft - 10}
                      y={padTop + plotHeight + 4}
                      textAnchor="end"
                      fontSize="13"
                      fill="#7a7064"
                    >
                      {metricConfig.formatValue(minVal)}
                    </text>

                    {areaPathD && <path d={areaPathD} fill={`url(#${gradientId})`} />}

                    <path
                      d={linePathD}
                      fill="none"
                      stroke={metricConfig.strokeColor}
                      strokeWidth="3.5"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />

                    {chartCoords.map((pt, idx) => (
                      <g key={`${pt.month}-${idx}`}>
                        <circle
                          cx={pt.x}
                          cy={pt.y}
                          r="5.5"
                          fill={metricConfig.strokeColor}
                          stroke="#ffffff"
                          strokeWidth="2.5"
                        />
                        <text
                          x={pt.x}
                          y={pt.y - 11}
                          textAnchor="middle"
                          fontSize="12"
                          fontWeight="600"
                          fill={metricConfig.labelColor}
                        >
                          {metricConfig.formatValue(pt.val)}
                        </text>
                        <text
                          x={pt.x}
                          y={svgHeight - 16}
                          textAnchor="middle"
                          fontSize="12"
                          fill="#5f554a"
                        >
                          {pt.month}
                        </text>
                      </g>
                    ))}
                  </svg>
                </div>
              ) : (
                <div style={{ padding: '56px 0', textAlign: 'center', color: '#7a7064', fontSize: '14px' }}>
                  <div>
                    현재 가격: <strong style={{ color: '#1f1a15' }}>{formatToEok(activeApt.median_price)}</strong> · 거래량:{' '}
                    <strong style={{ color: '#1f1a15' }}>{activeApt.trade_count ?? '-'}건</strong>
                  </div>
                  <div style={{ marginTop: '8px' }}>표시할 {metricConfig.titleSuffix} 데이터가 없습니다.</div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}