import React, { useEffect, useRef, useState } from 'react';
import styles from './HomePage.module.css';
import { getSummary } from '../../api/market.js';
import { formatPriceManwon } from '../../utils/prediction.js';

export default function HomePage() {
  const observerRef = useRef(null);

  // API 명세서 기반 상태 관리 (초기값 '-')
  const [stats, setStats] = useState({
    totalTrades: '-',
    recentTrades: '-',
    modelMae: '-',
    latestPrice: '-',
    chartHeights: ['40%', '65%', '50%', '85%', '70%'],
  });

  useEffect(() => {
    const controller = new AbortController();

    // 백엔드 API(/api/v1/summary)에서 메인 요약 데이터 가져오기
    const fetchHomeStats = async () => {
      try {
        const data = await getSummary({ signal: controller.signal });
        if (!data) return;

        // 1. 누적 학습 실거래가 데이터 건수
        const totalTradesStr = data.trade_count
          ? `${data.trade_count.toLocaleString()}건`
          : '-';

        // 2. 최근 청주시 아파트 거래 횟수 (최근 월 거래 건수)
        const monthly = data.monthly_median_prices || [];
        const latestPoint = monthly[monthly.length - 1];
        const recentTradesStr = latestPoint?.trade_count
          ? `${latestPoint.trade_count.toLocaleString()}건`
          : '-';

        // 3. 예측 모델 신뢰도 / 평균 오차 (명세서 규칙: '신뢰도 %' 대신 평균 오차 mae_manwon 표기)
        let maeStr = '-';
        if (data.model?.mae_manwon) {
          try {
            maeStr = `±${formatPriceManwon(data.model.mae_manwon)}`;
          } catch {
            maeStr = `±${Math.round(data.model.mae_manwon).toLocaleString()}만 원`;
          }
        }

        // 대시보드 미니카드: 최근 청주시 실거래 중앙가 (명세서 규칙: 모델 예측값 아닌 실거래가 중앙값)
        let latestPriceStr = '-';
        if (data.latest_median_price) {
          try {
            latestPriceStr = formatPriceManwon(data.latest_median_price);
          } catch {
            latestPriceStr = `${Math.round(data.latest_median_price).toLocaleString()}만원`;
          }
        }

        // 월별 추이 막대 높이 계산
        let computedHeights = ['40%', '65%', '50%', '85%', '70%'];
        if (monthly.length > 0) {
          const prices = monthly.map((p) => p.median_price || 0);
          const max = Math.max(...prices);
          const min = Math.min(...prices.filter((p) => p > 0));
          if (max > 0) {
            computedHeights = prices.map((p) => {
              if (max === min) return '65%';
              const ratio = (p - min) / (max - min);
              return `${Math.round(35 + ratio * 50)}%`;
            });
          }
        }

        setStats({
          totalTrades: totalTradesStr,
          recentTrades: recentTradesStr,
          modelMae: maeStr,
          latestPrice: latestPriceStr,
          chartHeights: computedHeights,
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

  useEffect(() => {
    // 스크롤 감지 리빌 인터랙션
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
          <div className={styles.heroButtons}>
            <a href="#/predict" className={styles.primaryBtn}>
              실시간 가격 예측
            </a>
            <a href="#/ranking" className={styles.secondaryBtn}>
              전국 집값 랭킹
            </a>
          </div>
        </div>

        {/* 2. 대시보드 그래픽 (베이지 라이트 모드) */}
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

              <div className={styles.chartContainer}>
                <div className={styles.chartBarGroup}>
                  {stats.chartHeights.map((height, idx) => (
                    <div
                      key={idx}
                      className={idx === stats.chartHeights.length - 1 ? styles.barHighlight : styles.bar}
                      style={{ height }}
                    />
                  ))}
                </div>
                <div className={styles.chartGridLine}></div>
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

      {/* 4. 서비스 기능 카드 */}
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
