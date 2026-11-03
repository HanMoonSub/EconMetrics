import { useCallback, useEffect, useRef, useState } from 'react'
import ApartmentLookup from './components/ApartmentLookup.jsx'
import ModelInputReview from './components/ModelInputReview.jsx'
import { PredictionError, predictPrice } from './api/predict.js'
import { formatPriceManwon, validatePredictionInput } from './utils/prediction.js'
import './App.css'

export default function App() {
  const [form, setForm] = useState({ area: '', floor: '', built_year: '' })
  const [fieldErrors, setFieldErrors] = useState({})
  const [status, setStatus] = useState('idle')
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [selectedApartment, setSelectedApartment] = useState(null)
  const [contextVersion, setContextVersion] = useState(0)
  const activeRequest = useRef(null)
  const currentYear = new Date().getFullYear()
  const isLoading = status === 'loading'

  useEffect(() => () => activeRequest.current?.abort(), [])

  const clearPrediction = useCallback(() => {
    setContextVersion((previous) => previous + 1)
    activeRequest.current?.abort()
    activeRequest.current = null
    setResult(null)
    setError('')
    setStatus('idle')
  }, [])

  function handleChange(event) {
    const { name, value } = event.target
    activeRequest.current?.abort()
    activeRequest.current = null
    setForm((previous) => ({ ...previous, [name]: value }))
    setFieldErrors((previous) => ({ ...previous, [name]: '' }))
    setResult(null)
    setError('')
    setStatus('idle')
  }

  async function handleSubmit(event) {
    event.preventDefault()
    if (activeRequest.current) return
    const { values, errors } = validatePredictionInput(form, currentYear)
    setFieldErrors(errors)
    setResult(null)
    setError('')
    if (Object.keys(errors).length) {
      setStatus('idle')
      event.currentTarget.elements.namedItem(Object.keys(errors)[0])?.focus()
      return
    }

    const controller = new AbortController()
    activeRequest.current = controller
    setStatus('loading')
    try {
      const response = await predictPrice(values, { signal: controller.signal })
      // An edited form or a newer request must never show an old response.
      if (activeRequest.current !== controller) return
      setResult({ price: response.predicted_price, inputs: values })
      setStatus('success')
    } catch (cause) {
      if (activeRequest.current !== controller) return
      setError(cause instanceof PredictionError
        ? cause.message : '예측 결과를 불러오지 못했습니다. 다시 시도해주세요.')
      setStatus('error')
    } finally {
      if (activeRequest.current === controller) activeRequest.current = null
    }
  }

  return (
    <main className="app" aria-label="EconMetrics">
      <section className="card" aria-labelledby="prediction-title">
        <p className="eyebrow">청주시 흥덕구 · 아파트 매매</p>
        <h1 id="prediction-title">아파트 매매가격 예측</h1>
        <p className="description">아파트 조건을 입력하고 예상 매매금액을 확인해보세요.</p>

        <ApartmentLookup onContextChange={clearPrediction} onSelectionChange={setSelectedApartment} />

        <h2 className="prediction-heading">기본 조건으로 가격 예측</h2>
        <p className="field-help">면적·층·건축년도만 사용하는 기존 모델입니다.</p>

        <form className="area-form" onSubmit={handleSubmit} noValidate aria-busy={isLoading}>
          <label htmlFor="area">전용면적 (㎡)</label>
          <input id="area" name="area" type="number" inputMode="decimal" min="0" max="1000"
            step="any" placeholder="예: 84.5" value={form.area} onChange={handleChange} required
            aria-invalid={Boolean(fieldErrors.area)} aria-describedby="area-help area-error" />
          <p className="field-help" id="area-help">0보다 크고 1,000㎡ 이하</p>
          <p className="field-error" id="area-error">{fieldErrors.area}</p>

          <div className="field-grid">
            <div>
              <label htmlFor="floor">층수</label>
              <input id="floor" name="floor" type="number" inputMode="numeric" min="1" max="100"
                step="1" placeholder="예: 10" value={form.floor} onChange={handleChange} required
                aria-invalid={Boolean(fieldErrors.floor)} aria-describedby="floor-help floor-error" />
              <p className="field-help" id="floor-help">지상 1~100층</p>
              <p className="field-error" id="floor-error">{fieldErrors.floor}</p>
            </div>
            <div>
              <label htmlFor="built_year">건축년도</label>
              <input id="built_year" name="built_year" type="number" inputMode="numeric" min="1900"
                max={currentYear} step="1" placeholder="예: 2015" value={form.built_year}
                onChange={handleChange} required aria-invalid={Boolean(fieldErrors.built_year)}
                aria-describedby="year-help year-error" />
              <p className="field-help" id="year-help">1900~{currentYear}년</p>
              <p className="field-error" id="year-error">{fieldErrors.built_year}</p>
            </div>
          </div>
          <button type="submit" disabled={isLoading}>
            {isLoading ? '예측 중…' : status === 'error' ? '다시 예측하기' : '예상 가격 확인'}
          </button>
        </form>

        {isLoading && <p className="request-status" role="status">예상 가격을 계산하고 있어요.</p>}
        {error && <div className="request-error" role="alert">{error}</div>}
        {result && (
          <section className="result" aria-label="예측 결과" role="status">
            <p className="result-label">예상 매매금액</p>
            <p className="result-price">{formatPriceManwon(result.price)}</p>
            <p className="result-inputs">
              {result.inputs.area}㎡ · {result.inputs.floor}층 · {result.inputs.built_year}년 건축
            </p>
            <p className="result-note">표시 금액은 반올림한 예상값입니다.</p>
          </section>
        )}
        <p className="model-note">흥덕구의 과거 실거래로 학습한 모델의 예상 가격이며, 실제 거래금액과 다를 수 있습니다.</p>
        <ModelInputReview selected={selectedApartment} form={form} contextVersion={contextVersion}
          onFieldErrors={setFieldErrors} onDateChange={clearPrediction} />
      </section>
    </main>
  )
}
