import styles from './HomePage.module.css'

export default function HomePage() {
  return (
    <main className={styles.page}>
      <section className={styles.content} aria-labelledby="home-title">
        <h1 id="home-title">홈</h1>
        <div className={styles.actions}>
          <a href="#/predict">가격 예측으로 이동</a>
          <a href="#/ranking">집값 랭킹으로 이동</a>
        </div>
      </section>
    </main>
  )
}
