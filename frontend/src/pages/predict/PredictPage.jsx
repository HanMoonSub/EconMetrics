import { useCallback, useEffect, useRef, useState } from 'react'
import ApartmentLookup from './components/ApartmentLookup.jsx'
import { PredictionError } from '../../api/predict.js'
import { getTrialConfigurations, getTrialStatus, predictTrial, searchTrialApartments } from '../../api/trial.js'
import { formatPriceManwon, validatePredictionInput } from '../../utils/prediction.js'
import styles from './PredictPage.module.css'

// 단계형 입력: ① 단지 선택 → ② 조건 입력 → ③ 예상 가격
const STEPS = [
  { id: 1, label: '단지 선택' },
  { id: 2, label: '조건 입력' },
  { id: 3, label: '예상 가격' },
]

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
  const [step, setStep] = useState(1)
  const activeRequest = useRef(null)
  const panelRefs = useRef([])
  const isFirstRender = useRef(true)
  const currentYear = new Date().getFullYear()
  const isLoading = status === 'loading'
  const currentConfigurations = configurations.data?.apartment_id === selectedApartment?.apartment_id
    && configurations.data?.as_of_date === demo?.as_of_date ? configurations.data : null
  const areas = currentConfigurations?.areas ?? []
  const floors = areas.find((item) => String(item.area) === form.area)?.floors ?? []
  const hasSelection = floors.includes(Number(form.floor))

  // 앞 단계 조건이 사라지면(단지 해제, 결과 초기화) 갈 수 있는 단계로 되돌린다.
  const reachable = { 1: true, 2: Boolean(selectedApartment), 3: Boolean(result) }
  const completed = { 1: Boolean(selectedApartment), 2: Boolean(result), 3: false }
  const currentStep = step === 3 && !result ? (selectedApartment ? 2 : 1)
    : step === 2 && !selectedApartment ? 1 : step

  useEffect(() => () => activeRequest.current?.abort(), [])

  // 단계가 바뀌면 새 단계로 포커스를 옮겨 키보드·스크린리더 사용자도 흐름을 따라가게 한다.
  useEffect(() => {
    if (isFirstRender.current) { isFirstRender.current = false; return }
    panelRefs.current[currentStep]?.focus()
  }, [currentStep])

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
    clearPrediction()
    setSelectedApartment(item)
    setForm({ area: '', floor: '', built_year: item ? String(item.built_year) : '' })
    setConfigurations({ status: 'idle', data: null, error: '' })
    setFieldErrors({})
  }, [clearPrediction])

  useEffect(() => {
    if (!selectedApartment || !demo) return
    const controller = new AbortController()
    clearPrediction()
    setForm({ area: '', floor: '', built_year: String(selectedApartment.built_year) })
    setConfigurations({ status: 'loading', data: null, error: '' })
    getTrialConfigurations(selectedApartment, { signal: controller.signal, context: demo }).then((data) => {
      if (!controller.signal.aborted) setConfigurations({ status: 'success', data, error: '' })
    }).catch((cause) => {
      if (!controller.signal.aborted) {
        setConfigurations({ status: 'error', data: null, error: cause.message })
        if (cause.code === 'stale_context') setConnectionAttempt((n) => n + 1)
      }
    })
    return () => controller.abort()
  }, [selectedApartment, demo, configurationAttempt, clearPrediction])

  function goToStep(target) {
    if (reachable[target] && !isLoading) setStep(target)
  }

  function resetAll() {
    clearPrediction(); setForm({ area: '', floor: '', built_year: '' }); setFieldErrors({})
    setSelectedApartment(null); setConfigurations({ status: 'idle', data: null, error: '' }); setCatalogKey((n) => n + 1)
    setStep(1)
  }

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
        dataEndDate: response.data_end_date, facilitySnapshotDate: response.facility_snapshot_date })
      setStatus('success')
      setStep(3)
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

  const panelProps = (id) => ({
    ref: (element) => { panelRefs.current[id] = element },
    className: styles['step-panel'],
    hidden: currentStep !== id,
    tabIndex: -1,
    'aria-label': `${id}단계: ${STEPS[id - 1].label}`,
  })

  return (
    <main className={styles['app']} aria-label="EconMetrics">
      <section className={styles['card']} aria-labelledby="prediction-title">
        <p className={styles['eyebrow']}>청주시 흥덕구 · 아파트 매매</p>
        <h1 id="prediction-title">아파트 매매가격 예측</h1>
        <p className={styles['description']}>단지를 고르고 전용면적과 층수를 선택하면 예상 매매가를 알려드려요.</p>
        {demoError && <div className={styles['request-error']} role="alert"><p>{demoError}</p>
          <button type="button" className={styles['secondary-button']} onClick={() => setConnectionAttempt((n) => n + 1)}>다시 연결</button>
        </div>}

        <nav aria-label="예측 단계">
          <ol className={styles['stepper']}>
            {STEPS.map(({ id, label }) => {
              const state = currentStep === id ? 'step-active' : completed[id] ? 'step-done' : ''
              return (
                <li key={id} className={`${styles['step']} ${state ? styles[state] : ''} ${reachable[id] ? styles['step-reachable'] : ''}`}>
                  <button type="button" className={styles['step-button']} onClick={() => goToStep(id)}
                    disabled={!reachable[id] || isLoading} aria-current={currentStep === id ? 'step' : undefined}
                    aria-label={`${id}단계 ${label}${completed[id] ? ' (완료)' : ''}`}>
                    <span className={styles['step-number']} aria-hidden="true">{completed[id] && currentStep !== id ? '✓' : id}</span>
                    <span className={styles['step-label']}>{label}</span>
                  </button>
                </li>
              )
            })}
          </ol>
        </nav>

        {/* 1단계: 단지 선택. 검색 결과를 유지하도록 숨기기만 하고 마운트는 유지한다. */}
        <div {...panelProps(1)}>
          <ApartmentLookup key={catalogKey} predictionMode search={searchTrialApartments} onContextChange={clearPrediction} onSelectionChange={selectApartment} />
          <div className={styles['step-actions']}>
            <button type="button" className={styles['primary-button']} disabled={!selectedApartment} onClick={() => goToStep(2)}>
              {selectedApartment ? '다음: 조건 입력' : '단지를 선택하세요'}
            </button>
          </div>
        </div>

        {/* 2단계: 전용면적·층수 입력 */}
        <div {...panelProps(2)}>
          <h2 className={styles['prediction-heading']}>조건 입력</h2>
          {selectedApartment && <div className={styles['selected-summary']}>
            <p><strong>{selectedApartment.display_name}</strong><br />
              {selectedApartment.dong_name} · {selectedApartment.built_year}년 건축</p>
            <button type="button" className={styles['secondary-button']} onClick={() => goToStep(1)} disabled={isLoading}>단지 변경</button>
          </div>}
          {demo && <p className={styles['field-help']}>학교·버스 접근성 12개 변수를 함께 반영합니다.
            시설 자료 기준 {demo.facility_snapshot_date} · 거리는 직선거리입니다.</p>}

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
            <button type="submit" disabled={isLoading || !demo || !hasSelection}>
              {isLoading ? '계산 중…' : !demo ? (demoError ? '모델 연결 필요' : '모델 연결 중') : !form.area ? '전용면적을 선택하세요' : !form.floor ? '층수를 선택하세요' : '예상 가격 확인'}
            </button>
            <button type="button" className={styles['secondary-button']} onClick={() => goToStep(1)} disabled={isLoading}>이전 단계</button>
          </form>

          {isLoading && <p className={styles['request-status']} role="status">가격을 계산 중입니다.</p>}
          {error && <div className={styles['request-error']} role="alert">{error}</div>}
        </div>

        {/* 3단계: 결과 */}
        <div {...panelProps(3)}>
          <h2 className={styles['prediction-heading']}>예상 가격</h2>
          {result && (
            <section className={styles['result']} aria-label="예측 결과" role="status">
              <p className={styles['result-label']}>예상 매매금액</p>
              <p className={styles['result-price']}>{formatPriceManwon(result.price)}</p>
              <p className={styles['result-inputs']}>
                {result.apartmentName} · {result.inputs.area}㎡ · {result.inputs.floor}층 · {result.inputs.built_year}년 건축
              </p>
              <p className={styles['result-note']}>조회일 {result.asOfDate} · 금액은 반올림해 표시합니다.</p>
              <p className={styles['result-note']}>학교·버스 접근성 반영 · 거래 자료 {result.dataEndDate}까지
                · 시설 자료 {result.facilitySnapshotDate} 기준</p>
            </section>
          )}
          <div className={`${styles['step-actions']} ${styles['step-actions-wrap']}`}>
            <button type="button" className={styles['primary-button']} onClick={() => goToStep(2)}>조건 바꾸기</button>
            <button type="button" className={styles['secondary-button']} onClick={() => goToStep(1)}>다른 단지 보기</button>
            <button type="button" className={styles['secondary-button']} onClick={resetAll}>처음부터 다시</button>
          </div>
        </div>

        <p className={styles['model-note']}>참고용 예상 금액이며 실제 거래와 차이가 있을 수 있습니다.</p>
      </section>
    </main>
  )
}
