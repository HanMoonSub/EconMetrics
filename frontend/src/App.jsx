import { useCallback, useEffect, useRef, useState } from 'react'
import ApartmentLookup from './components/ApartmentLookup.jsx'
import { PredictionError } from './api/predict.js'
import { getTrialStatus, predictTrial, searchTrialApartments } from './api/trial.js'
import { formatPriceManwon, validatePredictionInput } from './utils/prediction.js'
import './App.css'

export default function App() {
  const [form, setForm] = useState({ area: '', floor: '', built_year: '' })
  const [fieldErrors, setFieldErrors] = useState({})
  const [status, setStatus] = useState('idle')
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [selectedApartment, setSelectedApartment] = useState(null)
  const [demo, setDemo] = useState(null)
  const [demoError, setDemoError] = useState('')
  const [connectionAttempt, setConnectionAttempt] = useState(0)
  const [catalogKey, setCatalogKey] = useState(0)
  const activeRequest = useRef(null)
  const currentYear = new Date().getFullYear()
  const isLoading = status === 'loading'

  useEffect(() => () => activeRequest.current?.abort(), [])

  useEffect(() => {
    const controller = new AbortController()
    setDemo(null); setDemoError('')
    getTrialStatus({ signal: controller.signal }).then(setDemo).catch((cause) => {
      if (!controller.signal.aborted) setDemoError(cause.message)
    })
    return () => controller.abort()
  }, [connectionAttempt])

  const clearPrediction = useCallback(() => {
    activeRequest.current?.abort()
    activeRequest.current = null
    setResult(null)
    setError('')
    setStatus('idle')
  }, [])

  const selectApartment = useCallback((item) => {
    setSelectedApartment(item)
    if (item) setForm((previous) => ({ ...previous, built_year: String(item.built_year) }))
    setFieldErrors({})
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
    if (!demo || !selectedApartment) {
      setError(!demo ? '예측 모델이 연결되지 않았습니다.' : '단지를 먼저 선택하세요.')
      return
    }
    const { values, errors } = validatePredictionInput(form, currentYear)
    for (const name of ['area', 'floor', 'built_year']) {
      if (values && !errors[name] && (values[name] < demo.feature_bounds[name].min || values[name] > demo.feature_bounds[name].max)) {
        errors[name] = `${demo.feature_bounds[name].min}~${demo.feature_bounds[name].max} 범위로 입력해주세요.`
      }
    }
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
      const response = await predictTrial({ region_code: '43113', apartment_id: selectedApartment.apartment_id, ...values }, { signal: controller.signal, context: demo })
      // An edited form or a newer request must never show an old response.
      if (activeRequest.current !== controller) return
      setResult({ price: response.predicted_price, inputs: values,
        apartmentName: selectedApartment.display_name, asOfDate: response.as_of_date,
        dataEndDate: response.data_end_date })
      setStatus('success')
    } catch (cause) {
      if (activeRequest.current !== controller) return
      setError(cause instanceof PredictionError
        ? cause.message : '예측 결과를 불러오지 못했습니다. 다시 시도해주세요.')
      setStatus('error')
      if (cause.code === 'stale_context') setConnectionAttempt((n) => n + 1)
    } finally {
      if (activeRequest.current === controller) activeRequest.current = null
    }
  }

  return (
    <main className="app" aria-label="EconMetrics">
      <section className="card" aria-labelledby="prediction-title">
        <p className="eyebrow">청주시 흥덕구 · 아파트 매매</p>
        <h1 id="prediction-title">아파트 매매가격 예측</h1>
        <p className="description">전용면적·층수·건축연도를 입력하세요.</p>
        {demoError && <div className="request-error" role="alert"><p>{demoError}</p>
          <button type="button" className="secondary-button" onClick={() => setConnectionAttempt((n) => n + 1)}>다시 연결</button>
        </div>}

        <ApartmentLookup key={catalogKey} predictionMode search={searchTrialApartments} onContextChange={clearPrediction} onSelectionChange={selectApartment} />

        <h2 className="prediction-heading">예상 매매가 조회</h2>
        <p className="field-help">선택한 단지와 입력 조건으로 계산합니다.</p>

        <form className="area-form" onSubmit={handleSubmit} noValidate aria-busy={isLoading}>
          <label htmlFor="area">전용면적 (㎡)</label>
          <input id="area" name="area" type="number" inputMode="decimal" min={demo?.feature_bounds.area.min ?? 0} max={demo?.feature_bounds.area.max ?? 1000}
            step="any" placeholder="예: 84.5" value={form.area} onChange={handleChange} required
            aria-invalid={Boolean(fieldErrors.area)} aria-describedby="area-help area-error" />
          <p className="field-help" id="area-help">{demo ? `${demo.feature_bounds.area.min}~${demo.feature_bounds.area.max}㎡` : '전용면적을 입력하세요.'}</p>
          <p className="field-error" id="area-error">{fieldErrors.area}</p>

          <div className="field-grid">
            <div>
              <label htmlFor="floor">층수</label>
              <input id="floor" name="floor" type="number" inputMode="numeric" min="1" max={demo?.feature_bounds.floor.max ?? 100}
                step="1" placeholder="예: 10" value={form.floor} onChange={handleChange} required
                aria-invalid={Boolean(fieldErrors.floor)} aria-describedby="floor-help floor-error" />
              <p className="field-help" id="floor-help">{demo ? `${demo.feature_bounds.floor.min}~${demo.feature_bounds.floor.max}층` : '층수를 입력하세요.'}</p>
              <p className="field-error" id="floor-error">{fieldErrors.floor}</p>
            </div>
            <div>
              <label htmlFor="built_year">건축년도</label>
              <input id="built_year" name="built_year" type="number" inputMode="numeric" min={demo?.feature_bounds.built_year.min ?? 1900}
                max={demo?.feature_bounds.built_year.max ?? currentYear} step="1" placeholder="예: 2015" value={form.built_year}
                onChange={handleChange} required aria-invalid={Boolean(fieldErrors.built_year)}
                aria-describedby="year-help year-error" />
              <p className="field-help" id="year-help">{demo ? `${demo.feature_bounds.built_year.min}~${demo.feature_bounds.built_year.max}` : `1900~${currentYear}`}년</p>
              <p className="field-error" id="year-error">{fieldErrors.built_year}</p>
            </div>
          </div>
          <button type="submit" disabled={isLoading || !demo || !selectedApartment}>
            {isLoading ? '계산 중…' : !demo ? (demoError ? '모델 연결 필요' : '모델 연결 중') : !selectedApartment ? '단지를 선택하세요' : '예상 가격 확인'}
          </button>
          <button type="button" className="secondary-button" onClick={() => {
            clearPrediction(); setForm({ area: '', floor: '', built_year: '' }); setFieldErrors({});
            setSelectedApartment(null); setCatalogKey((n) => n + 1)
          }}>입력 초기화</button>
        </form>

        {isLoading && <p className="request-status" role="status">가격을 계산 중입니다.</p>}
        {error && <div className="request-error" role="alert">{error}</div>}
        {result && (
          <section className="result" aria-label="예측 결과" role="status">
            <p className="result-label">예상 매매금액</p>
            <p className="result-price">{formatPriceManwon(result.price)}</p>
            <p className="result-inputs">
              {result.apartmentName} · {result.inputs.area}㎡ · {result.inputs.floor}층 · {result.inputs.built_year}년 건축
            </p>
            <p className="result-note">조회일 {result.asOfDate} · 금액은 반올림해 표시합니다.</p>
          </section>
        )}
        <p className="model-note">참고용 예상 금액이며 실제 거래와 차이가 있을 수 있습니다.</p>
      </section>
    </main>
  )
}
