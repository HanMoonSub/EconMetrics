import { useCallback, useEffect, useRef, useState } from 'react'
import ApartmentLookup from './components/ApartmentLookup.jsx'
import { PredictionError } from '../../api/predict.js'
import { getEnsembleConfigurations, getEnsembleStatus, predictEnsemble, searchEnsembleApartments } from '../../api/ensemble.js'
import { formatPriceManwon, validatePredictionInput } from '../../utils/prediction.js'
import styles from './PredictPage.module.css'

export default function PredictPage() {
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
  const [configurations, setConfigurations] = useState({ status: 'idle', data: null, error: '' })
  const [configurationAttempt, setConfigurationAttempt] = useState(0)
  const activeRequest = useRef(null)
  const currentYear = new Date().getFullYear()
  const isLoading = status === 'loading'
  const currentConfigurations = configurations.data?.apartment_id === selectedApartment?.apartment_id
    ? configurations.data : null
  const unavailable = selectedApartment?.prediction_available === false
  const areas = currentConfigurations?.areas ?? []
  const floors = areas.find((item) => String(item.area) === form.area)?.floors ?? []
  const hasSelection = floors.includes(Number(form.floor))

  useEffect(() => () => activeRequest.current?.abort(), [])

  useEffect(() => {
    const controller = new AbortController()
    setDemo(null); setDemoError('')
    getEnsembleStatus({ signal: controller.signal }).then(setDemo).catch((cause) => {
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
    clearPrediction()
    setSelectedApartment(item)
    setForm({ area: '', floor: '', built_year: item ? String(item.built_year) : '' })
    setConfigurations({ status: 'idle', data: null, error: '' })
    setFieldErrors({})
  }, [clearPrediction])

  useEffect(() => {
    try {
      const saved = sessionStorage.getItem('econmetrics_preselected_apartment')
      if (saved) {
        sessionStorage.removeItem('econmetrics_preselected_apartment')
        const item = JSON.parse(saved)
        if (item?.apartment_id) {
          selectApartment(item)
        }
      }
    } catch {
      /* ignore */
    }
  }, [selectApartment])

  useEffect(() => {
    if (!selectedApartment || !demo) return
    const controller = new AbortController()
    clearPrediction()
    setForm({ area: '', floor: '', built_year: String(selectedApartment.built_year) })
    setConfigurations({ status: 'loading', data: null, error: '' })
    getEnsembleConfigurations(selectedApartment.apartment_id, { signal: controller.signal }).then((data) => {
      if (!controller.signal.aborted) setConfigurations({ status: 'success', data, error: '' })
    }).catch((cause) => {
      if (!controller.signal.aborted) {
        setConfigurations({ status: 'error', data: null, error: cause.message })
        if (cause.code === 'stale_context') setConnectionAttempt((n) => n + 1)
      }
    })
    return () => controller.abort()
  }, [selectedApartment, demo, configurationAttempt, clearPrediction])

  function handleChange(event) {
    const { name, value } = event.target
    activeRequest.current?.abort()
    activeRequest.current = null
    setForm((previous) => ({ ...previous, [name]: value, ...(name === 'area' ? { floor: '' } : {}) }))
    setFieldErrors((previous) => ({ ...previous, [name]: '', ...(name === 'area' ? { floor: '' } : {}) }))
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
    if (!areas.some((item) => item.area === values.area)) errors.area = '거래 자료에서 확인된 전용면적을 선택해주세요.'
    if (!hasSelection) errors.floor = '선택한 면적에서 확인된 층수를 선택해주세요.'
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
      const response = await predictEnsemble({ apartment_id: selectedApartment.apartment_id, area: values.area, floor: values.floor }, { signal: controller.signal })
      // An edited form or a newer request must never show an old response.
      if (activeRequest.current !== controller) return
      setResult({ price: response.predicted_price, inputs: values,
        apartmentName: `${selectedApartment.district_name} ${selectedApartment.display_name}`, asOfDate: response.as_of_date,
        dataEndDate: response.data_end_date, referenceRows: response.reference_rows_365d,
        range: response.price_ranges.find((r) => r.level === '80') ?? null })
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
    <main className={styles['app']} aria-label="EconMetrics">
      <section className={styles['card']} aria-labelledby="prediction-title">
        <p className={styles['eyebrow']}>청주시 상당·서원·흥덕·청원구 · 아파트 매매</p>
        <h1 id="prediction-title">아파트 매매가격 예측</h1>
        <p className={styles['description']}>단지를 고른 뒤 전용면적과 층수를 선택하세요.</p>
        {demoError && <div className={styles['request-error']} role="alert"><p>{demoError}</p>
          <button type="button" className={styles['secondary-button']} onClick={() => setConnectionAttempt((n) => n + 1)}>다시 연결</button>
        </div>}

        <ApartmentLookup key={catalogKey} predictionMode search={searchEnsembleApartments} onContextChange={clearPrediction} onSelectionChange={selectApartment} />

        <h2 className={styles['prediction-heading']}>예상 매매가 조회</h2>
        <p className={styles['field-help']}>선택한 단지와 입력 조건으로 계산합니다.</p>
        {demo && <p className={styles['field-help']}>같은 단지·평형의 과거 거래와 단지 정보(세대수·최고층 등)를 쓰는 두 모델의 평균입니다.
          거래 자료 {demo.data_end_date}까지 · 조회일 30일 전 거래까지 참고합니다.</p>}
        {unavailable && <p className={styles['request-status']} role="status">이 단지는 최근 1년 거래가 3건 미만이라 예측하지 않습니다. 다른 단지를 선택해주세요.</p>}

        {configurations.status === 'loading' && <p className={styles['request-status']} role="status">선택 가능한 면적과 층수를 불러오는 중입니다.</p>}
        {configurations.status === 'error' && <div className={styles['request-error']} role="alert">
          <p>{configurations.error}</p>
          <button type="button" className={styles['secondary-button']} onClick={() => setConfigurationAttempt((n) => n + 1)}>면적·층수 다시 불러오기</button>
        </div>}
        {currentConfigurations && areas.length === 0 && <p className={styles['request-status']} role="status">거래 자료에서 확인된 면적·층이 없어 조회할 수 없습니다. 다른 단지를 선택해주세요.</p>}

        <form className={styles['area-form']} onSubmit={handleSubmit} noValidate aria-busy={isLoading}>
          <label htmlFor="area">전용면적 (㎡)</label>
          <select id="area" name="area" value={form.area} onChange={handleChange} required disabled={!areas.length}
            aria-invalid={Boolean(fieldErrors.area)} aria-describedby="area-help area-error">
            <option value="">{!selectedApartment ? '단지를 먼저 선택하세요' : '전용면적을 선택하세요'}</option>
            {areas.map(({ area }) => <option key={area} value={String(area)}>{area}㎡</option>)}
          </select>
          <p className={styles['field-help']} id="area-help">거래 자료에서 확인된 면적·층만 표시하며, 단지 전체 구성과 다를 수 있습니다.</p>
          <p className={styles['field-error']} id="area-error">{fieldErrors.area}</p>

          <div className={styles['field-grid']}>
            <div>
              <label htmlFor="floor">층수</label>
              <select id="floor" name="floor" value={form.floor} onChange={handleChange} required disabled={!floors.length}
                aria-invalid={Boolean(fieldErrors.floor)} aria-describedby="floor-help floor-error">
                <option value="">{!form.area ? '면적을 먼저 선택하세요' : '층수를 선택하세요'}</option>
                {floors.map((floor) => <option key={floor} value={String(floor)}>{floor}층</option>)}
              </select>
              <p className={styles['field-help']} id="floor-help">선택한 면적과 함께 확인된 층수입니다.</p>
              <p className={styles['field-error']} id="floor-error">{fieldErrors.floor}</p>
            </div>
            <div>
              <label htmlFor="built_year">건축년도</label>
              <input id="built_year" name="built_year" type="text" value={form.built_year} readOnly placeholder="단지 선택 시 표시"
                aria-invalid={Boolean(fieldErrors.built_year)} aria-describedby="year-help year-error" />
              <p className={styles['field-help']} id="year-help">선택한 단지의 신고 건축연도입니다.</p>
              <p className={styles['field-error']} id="year-error">{fieldErrors.built_year}</p>
            </div>
          </div>
          <button type="submit" disabled={isLoading || !demo || !hasSelection || unavailable}>
            {isLoading ? '계산 중…' : !demo ? (demoError ? '모델 연결 필요' : '모델 연결 중') : !selectedApartment ? '단지를 선택하세요' : !form.area ? '전용면적을 선택하세요' : !form.floor ? '층수를 선택하세요' : '예상 가격 확인'}
          </button>
          <button type="button" className={styles['secondary-button']} onClick={() => {
            clearPrediction(); setForm({ area: '', floor: '', built_year: '' }); setFieldErrors({});
            setSelectedApartment(null); setConfigurations({ status: 'idle', data: null, error: '' }); setCatalogKey((n) => n + 1)
          }}>입력 초기화</button>
        </form>

        {isLoading && <p className={styles['request-status']} role="status">가격을 계산 중입니다.</p>}
        {error && <div className={styles['request-error']} role="alert">{error}</div>}
        {result && (
          <section className={styles['result']} aria-label="예측 결과" role="status">
            <p className={styles['result-label']}>예상 매매금액</p>
            <p className={styles['result-price']}>{formatPriceManwon(result.price)}</p>
            <p className={styles['result-inputs']}>
              {result.apartmentName} · {result.inputs.area}㎡ · {result.inputs.floor}층 · {result.inputs.built_year}년 건축
            </p>
            <p className={styles['result-note']}>조회일 {result.asOfDate} · 금액은 반올림해 표시합니다.</p>
            {result.range && <p className={styles['result-inputs']}>
              과거 오차 기준 범위 {formatPriceManwon(result.range.low)} ~ {formatPriceManwon(result.range.high)}</p>}
            {result.range && <p className={styles['result-note']}>개발 기간 거래의 80%가 이 오차 안에 들었습니다
              (2026년 9월 실제 거래는 {Math.round(result.range.september_coverage * 100)}%). 보장 범위가 아닙니다.</p>}
            <p className={styles['result-note']}>최근 1년 같은 단지 거래 {result.referenceRows}건 참고 · 거래 자료 {result.dataEndDate}까지</p>
          </section>
        )}
        <p className={styles['model-note']}>참고용 예상 금액이며 실제 거래와 차이가 있을 수 있습니다.</p>
      </section>
    </main>
  )
}
