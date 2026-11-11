
import React, { useState } from 'react';
import styles from './RankingPage.module.css';

// 청주시 흥덕구 아파트 랭킹 데이터
const hungdeokData = [
  { id: 1, name: '지웰시티 푸르지오 3차', location: '복대동', price: '785,000,000', change: '+2.4%', area: '84㎡' },
  { id: 2, name: '청주 가경 아이파크 3단지', location: '가경동', price: '720,000,000', change: '+1.5%', area: '84㎡' },
  { id: 3, name: '청주 가경 아이파크 4단지', location: '가경동', price: '695,000,000', change: '+0.8%', area: '84㎡' },
  { id: 4, name: '신영지웰시티 1차', location: '복대동', price: '650,000,000', change: '-0.5%', area: '99㎡' },
  { id: 5, name: '청주 가경 자이', location: '가경동', price: '590,000,000', change: '+1.1%', area: '84㎡' },
  { id: 6, name: '오송역 파라곤 센트럴시티 1차', location: '오송읍', price: '480,000,000', change: '+3.2%', area: '59㎡' },
  { id: 7, name: '오송역 대광로제비앙', location: '오송읍', price: '455,000,000', change: '+0.0%', area: '84㎡' },
  { id: 8, name: '테크노폴리스 지웰푸르지오', location: '송절동', price: '440,000,000', change: '-0.9%', area: '84㎡' },
];

export default function RankingPage() {
  const [selectedDong, setSelectedDong] = useState('전체');

  const filteredData = selectedDong === '전체' 
    ? hungdeokData 
    : hungdeokData.filter(item => item.location === selectedDong);

  return (
    <div className={styles.rankingContainer}>
      
      {/* 상단 필터 바 */}
      <div className={styles.filterBar}>
        <div className={styles.filterSection}>
          <span className={styles.filterLabel}>Region (청주시 흥덕구11111)</span>
          <div className={styles.regionTags}>
            {['전체', '복대동', '가경동', '오송읍', '송절동'].map((dong) => (
              <button
                key={dong}
                className={`${styles.tagBtn} ${selectedDong === dong ? styles.activeTag : ''}`}
                onClick={() => setSelectedDong(dong)}
              >
                {dong}
              </button>
            ))}
          </div>
        </div>

        <div className={styles.filterSection}>
          <span className={styles.filterLabel}>Area</span>
          <select className={styles.selectBox}>
            <option>전체 면적 (㎡)</option>
            <option>59㎡ ~ 84㎡</option>
            <option>85㎡ 이상</option>
          </select>
        </div>

        <div className={styles.filterSection}>
          <span className={styles.filterLabel}>Building Type</span>
          <div className={styles.buildingTag}>Apt (아파트)</div>
        </div>
      </div>

      {/* 3단 대시보드 레이아웃 */}
      <div className={styles.mainLayout}>
        
        {/* 좌측: Top 10 가격 Gainers 바 차트 박스 */}
        <div className={styles.sideCard}>
          <h3 className={styles.cardTitle}>Top 10 가격 Gainers</h3>
          <div className={styles.barGraphArea}>
            {[85, 72, 68, 55, 48, 40, 32, 25].map((val, idx) => (
              <div key={idx} className={styles.barRow}>
                <span className={styles.barRank}>#{idx + 1}</span>
                <div className={styles.barTrack}>
                  <div className={styles.barFill} style={{ width: `${val}%` }}></div>
                </div>
              </div>
            ))}
          </div>
        </div>

        {/* 중앙: 메인 랭킹 테이블 */}
        <div className={styles.centerCard}>
          <table className={styles.rankTable}>
            <thead>
              <tr>
                <th>Rank</th>
                <th>Apartment Name</th>
                <th>Location</th>
                <th>Predicted Price (KRW)</th>
                <th>Price Change %</th>
                <th>Trend</th>
              </tr>
            </thead>
            <tbody>
              {filteredData.map((item, index) => (
                <tr key={item.id}>
                  <td>
                    <span className={`${styles.rankBadge} ${index === 0 ? styles.gold : index === 1 ? styles.silver : index === 2 ? styles.bronze : ''}`}>
                      #{index + 1}
                    </span>
                  </td>
                  <td className={styles.aptName}>{item.name}</td>
                  <td className={styles.locText}>{item.location}</td>
                  <td className={styles.priceText}>{item.price}</td>
                  <td className={item.change.startsWith('+') ? styles.up : styles.down}>
                    {item.change}
                  </td>
                  <td>
                    <div className={styles.miniWave}>📈</div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {/* 우측: 가격 후행 추이 그래프 박스 */}
        <div className={styles.sideCard}>
          <h3 className={styles.cardTitle}>가격 후행 추이1111</h3>
          <div className={styles.trendGraphArea}>
            <div className={styles.waveVisual}></div>
            <p className={styles.trendDesc}>AI 모델 기반 흥덕구 실거래가 변동 추이 분석 완료</p>
          </div>
        </div>

      </div>
    </div>
  );
}















