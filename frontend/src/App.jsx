import { useState } from 'react'
import './App.css'


export default function App() {
  // 이 main 안에 입력 폼, 결과 화면 등의 컴포넌트를 추가하세요.
  const [area, setArea] = useState('')
  const [confirmedArea, setConfirmedArea] = useState(null)
  function handleSubmit(event){
    event.preventDefault()
    setConfirmedArea(area)
  }

  return(
   <main className="app" aria-label="EconMetrics">
    <section className="card">
      <h1>아파트 매매가격 예측</h1>
      <p>전용면적을 입력하고 입력값을 확인해보세요</p>

      <form className="area-form" onSubmit={handleSubmit}>
        <label htmlFor="area">전용면적(m)</label>

        <input
          id="area"
          type="number"
          min="0.01"
          step="any"
          placeholder="예: 84.5"
          value={area}
          onChange={(event) => setArea(event.target.value)}
          required
        />

        <button type="submit">입력값 확인</button>
      </form>

      {confirmedArea !== null &&(
        <p className="result" role="status">
          입력한 전용면적은 {confirmedArea}m입니다.
          </p>
      )}
    </section>
  </main>
  )
}
