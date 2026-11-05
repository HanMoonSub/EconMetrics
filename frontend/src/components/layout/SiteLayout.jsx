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
        <a className={styles.brand} href="#/">EconMetrics</a>
        <nav className={styles.navigation} aria-label="주 메뉴">
          {links.map(({ path, label }) => (
            <a key={path} href={`#${path}`} aria-current={currentPath === path ? 'page' : undefined}>
              {label}
            </a>
          ))}
        </nav>
      </header>
      {children}
    </div>
  )
}
