import styles from './SiteLayout.module.css'

const links = [
  { path: '/', label: '홈' },
  { path: '/predict', label: '가격 예측' },
  { path: '/ranking', label: '집값 랭킹' },
]

export default function SiteLayout({ currentPath, children }) {
  return (
    <div className={styles.layout}>
      <header className={styles.header}>
        <a className={styles.brand} href="#/">
          <span className={styles.brandMark}>Econ<em>Metrics</em></span>
          <span className={styles.brandSub}>Cheongju Residences</span>
        </a>
        <nav className={styles.navigation} aria-label="주 메뉴">
          {links.map(({ path, label }) => (
            <a key={path} href={`#${path}`} aria-current={currentPath === path ? 'page' : undefined}>
              {label}
            </a>
          ))}
        </nav>
      </header>
      <div className={styles.main}>{children}</div>
      <footer className={styles.footer}>
        <div className={styles.footerInner}>
          <div>
            <p className={styles.footerBrand}>Econ<em>Metrics</em></p>
            <p className={styles.footerText}>
              국토교통부 실거래가 공개 자료로 학습한 청주시 아파트 매매가격 예측 서비스입니다.
              예측값은 참고용이며 실제 거래 가격과 다를 수 있습니다.
            </p>
          </div>
          <p className={styles.footerMeta}>
            청주시 상당 · 서원 · 흥덕 · 청원<br />
            Data · 국토교통부 실거래가
          </p>
        </div>
      </footer>
    </div>
  )
}
