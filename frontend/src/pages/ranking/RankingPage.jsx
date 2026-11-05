import styles from './RankingPage.module.css'

export default function RankingPage() {
  return (
    <main className={styles.page}>
      <section className={styles.content} aria-labelledby="ranking-title">
        <h1 id="ranking-title">집값 랭킹</h1>
        <div className={styles.actions}>
          <a href="#/">홈으로 이동</a>
          <a href="#/predict">가격 예측으로 이동</a>
        </div>
      </section>
    </main>
  )
}
