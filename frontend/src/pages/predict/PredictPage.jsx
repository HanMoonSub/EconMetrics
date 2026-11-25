import { useCallback, useEffect, useRef, useState } from 'react'
import ApartmentLookup from './components/ApartmentLookup.jsx'
import BuildingIcon from './components/BuildingIcon.jsx'
import PriceTrendChart from './components/PriceTrendChart.jsx'
import { PredictionError } from '../../api/predict.js'
import { getEnsembleConfigurations, getEnsembleStatus, predictEnsemble, searchEnsembleApartments } from '../../api/ensemble.js'
import { formatPriceManwon, validatePredictionInput } from '../../utils/prediction.js'
import styles from './PredictPage.module.css'

// 단계형 입력: ① 단지 선택 → ② 조건 입력 → ③ 예상 가격
const STEPS = [
  { id: 1, label: '단지 선택' },
  { id: 2, label: '조건 입력' },
  { id: 3, label: '예상 가격' },
]

// 단계마다 바뀌는 질문형 제목
const STEP_COPY = {
  1: ['어떤 단지가 궁금하세요?', '단지명이나 동 이름으로 찾아서 하나를 골라주세요.'],
  2: ['어떤 집의 가격이 궁금하세요?', '거래 자료에서 확인된 면적과 층 중에서 골라주세요.'],
  3: ['아파트 매매가격 예측', '최근 실거래가와 오늘 기준 예상가를 비교해 보세요.'],
}

const numberFormat = new Intl.NumberFormat('ko-KR')
const SQM_PER_PYEONG = 3.305785

// 히어로 숫자용: '6억 7,079' + '만 원'처럼 숫자와 단위를 나눈다.
function splitPrice(price) {
  const rounded = Math.round(price)
  if (rounded < 1) return { amount: formatPriceManwon(price), unit: '' }
  const eok = Math.floor(rounded / 10000)
  const man = rounded % 10000
  if (!man) return { amount: `${numberFormat.format(eok)}억`, unit: '원' }
  return { amount: `${eok ? `${numberFormat.format(eok)}억 ` : ''}${numberFormat.format(man)}`, unit: '만 원' }
}

// 면적은 소수 둘째 자리까지만 보여준다 (값은 원래대로 전송).
const formatArea = (area) => numberFormat.format(Math.round(Number(area) * 100) / 100)

// 층대: 최근 실거래가를 같은 층대끼리 비교할 때 쓴다.
const floorBand = (floor) => (floor <= 5 ? '저층' : floor <= 15 ? '중층' : '고층')
const FLOOR_BAND_RANGE = { 저층: '1~5층', 중층: '6~15층', 고층: '16층 이상' }

// 최근 실거래가 대비 오늘 기준 예상가의 차이 (만원). 상승은 빨강, 하락은 파랑.
function compareRecent(price, recent) {
  if (!recent || !Number.isFinite(recent.median) || recent.median <= 0) return null
  const diff = Math.round(price - recent.median)
  const rate = (diff / recent.median) * 100
  const sign = diff > 0 ? '+' : diff < 0 ? '−' : '±'
  return {
    trend: diff > 0 ? 'up' : diff < 0 ? 'down' : 'flat',
    text: `최근 실거래보다 ${sign}${numberFormat.format(Math.abs(diff))}만 원 (${Math.abs(rate).toFixed(1)}% ${diff > 0 ? '높음' : diff < 0 ? '낮음' : '같음'})`,
  }
}

const formatManwon = (value) => `${numberFormat.format(Math.round(value))}만 원`

// API 응답 또는 URL 파라미터에서 전달된 단지 객체의 필드명을 통일한다.
function normalizeApartment(raw) {
  if (!raw) return null
  const apartment_id = raw.apartment_id ?? raw.id
  if (!apartment_id) return null
  return {
    ...raw,
    apartment_id,
    display_name: raw.display_name ?? raw.apartment_name ?? raw.name ?? '',
    district_name: raw.district_name ?? raw.district ?? '',
    dong_name: raw.dong_name ?? raw.dong ?? '',
    built_year: raw.built_year ?? raw.build_year ?? '',
    prediction_available: raw.prediction_available !== false,
  }
}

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
  const [areaFilterQuery, setAreaFilterQuery] = useState('')
  const [configurations, setConfigurations] = useState({ status: 'idle', data: null, error: '' })
  const [configurationAttempt, setConfigurationAttempt] = useState(0)
  const [step, setStep] = useState(1)
  const activeRequest = useRef(null)
  const panelRefs = useRef([])
  const isFirstRender = useRef(true)
  const currentYear = new Date().getFullYear()
  const isLoading = status === 'loading'
  const currentConfigurations = configurations.data?.apartment_id === selectedApartment?.apartment_id
    ? configurations.data : null
  // 최근 1년 거래가 3건 미만인 단지는 예측하지 않는다.
  const unavailable = selectedApartment?.prediction_available === false
  const areas = currentConfigurations?.areas ?? []
  const floors = areas.find((item) => String(item.area) === form.area)?.floors ?? []
  const hasSelection = floors.includes(Number(form.floor))

  // 앞 단계 조건이 사라지면(단지 해제, 결과 초기화) 갈 수 있는 단계로 되돌린다.
  const reachable = { 1: true, 2: Boolean(selectedApartment) && selectedApartment.prediction_available !== false, 3: Boolean(result) }
  const completed = { 1: reachable[2], 2: Boolean(result), 3: false }
  const currentStep = step === 3 && !result ? (selectedApartment ? 2 : 1)
    : step === 2 && !selectedApartment ? 1 : step

  useEffect(() => () => activeRequest.current?.abort(), [])

  // 앞 단계로 되돌아간 경우 저장된 단계도 맞춰 둔다. 안 그러면 단지를 고르는 순간 예전 단계로 건너뛴다.
  useEffect(() => { if (step !== currentStep) setStep(currentStep) }, [step, currentStep])

  // 단계가 바뀌면 새 단계로 포커스를 옮겨 키보드·스크린리더 사용자도 흐름을 따라가게 한다.
  useEffect(() => {
    if (isFirstRender.current) { isFirstRender.current = false; return }
    panelRefs.current[currentStep]?.focus()
  }, [currentStep])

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

  // 메인페이지 또는 랭킹페이지에서 전달된 파라미터를 처리한다.
  useEffect(() => {
    let cancelled = false

    const applyPreselected = (rawItem) => {
      const normalized = normalizeApartment(rawItem)
      if (!normalized || cancelled) return
      selectApartment(normalized)
      if (normalized.prediction_available !== false) {
        setStep(2)
      }
    }

    // 1) sessionStorage 전달 처리 (집값 랭킹 페이지 등)
    try {
      const saved = sessionStorage.getItem('econmetrics_preselected_apartment')
      if (saved) {
        sessionStorage.removeItem('econmetrics_preselected_apartment')
        applyPreselected(JSON.parse(saved))
        return
      }
    } catch {
      /* ignore */
    }

    // 2) URL 해시 쿼리 파라미터 처리
    const hashQuery = window.location.hash.split('?')[1] || ''
    if (!hashQuery) return

    const params = new URLSearchParams(hashQuery)
    const id = params.get('id')
    const name = params.get('name')
    const q = params.get('q')
    const requestedStep = params.get('step')
    const keyword = name || q

    // URL 파라미터 정리 (뒤로가기·단지 변경 시 재실행 방지)
    window.history.replaceState(null, '', '#/predict')

    // 동/지역 검색(step=1 또는 id 없이 q만 전달된 경우): 1단계 단지 선택 페이지에서 해당 동만 표시
    if (!id && q && (requestedStep === '1' || !name)) {
      setAreaFilterQuery(q.trim())
      setCatalogKey((n) => n + 1)
      setStep(1)
      return
    }

    if (!id && !keyword) return

    if (keyword) {
      fetch(`/api/v1/ensemble/apartments?q=${encodeURIComponent(keyword)}&limit=20&offset=0`)
        .then((res) => (res.ok ? res.json() : null))
        .then((data) => {
          if (cancelled) return
          const items = data?.items || (Array.isArray(data) ? data : [])
          const matched = (id && items.find((apt) => String(apt.apartment_id ?? apt.id) === String(id))) || items[0]
          if (matched) {
            applyPreselected(matched)
          } else if (id) {
            applyPreselected({
              apartment_id: id,
              display_name: name || '',
              district_name: params.get('district') || '',
              dong_name: params.get('dong') || '',
              built_year: params.get('build_year') || '',
            })
          }
        })
        .catch(() => {
          if (id) {
            applyPreselected({
              apartment_id: id,
              display_name: name || '',
              district_name: params.get('district') || '',
              dong_name: params.get('dong') || '',
              built_year: params.get('build_year') || '',
            })
          }
        })
    } else if (id) {
      applyPreselected({
        apartment_id: id,
        display_name: name || '',
        district_name: params.get('district') || '',
        dong_name: params.get('dong') || '',
        built_year: params.get('build_year') || '',
      })
    }

    return () => {
      cancelled = true
    }
  }, [selectApartment])

  // 메인페이지에서 동 이름(예: 복대동)으로 진입했을 때 해당 동의 단지만 조회되도록 검색 함수를 감싼다.
  // 메인페이지에서 동 이름(예: 복대동)으로 진입했을 때 해당 동의 단지만 조회되도록 검색 함수를 감싼다.
  const searchApartmentsWithAreaFilter = useCallback(async (firstArg, secondArg) => {
    const activeArea = areaFilterQuery.trim()
    if (!activeArea) {
      return searchEnsembleApartments(firstArg, secondArg)
    }

    const isStringArg = typeof firstArg === 'string'
    const userTypedQuery = isStringArg
      ? firstArg.trim()
      : String(firstArg?.q ?? firstArg?.query ?? '').trim()

    const mergedQuery = userTypedQuery
      ? (userTypedQuery.includes(activeArea) ? userTypedQuery : `${activeArea} ${userTypedQuery}`)
      : activeArea

    const response = isStringArg
      ? await searchEnsembleApartments(mergedQuery, secondArg)
      : await searchEnsembleApartments({ ...(firstArg || {}), q: mergedQuery }, secondArg)

    const filterByExactArea = (list) => {
      if (!Array.isArray(list)) return list
      if (activeArea.endsWith('구')) {
        const matched = list.filter((apt) => (apt.district_name ?? apt.district ?? '') === activeArea)
        return matched.length > 0 ? matched : list
      }
      const matched = list.filter((apt) => (apt.dong_name ?? apt.dong ?? '') === activeArea)
      return matched.length > 0 ? matched : list
    }

    if (Array.isArray(response)) {
      return filterByExactArea(response)
    }
    if (response && Array.isArray(response.items)) {
      const filteredItems = filterByExactArea(response.items)
      // 현재 페이지의 모든 항목이 해당 지역과 일치하면 백엔드 전체 개수(total)를 그대로 유지
      const isAllMatched = filteredItems.length === response.items.length
      return {
        ...response,
        items: filteredItems,
        total: isAllMatched
          ? response.total
          : filteredItems.length,
      }
    }
    return response
  }, [areaFilterQuery])

  const clearAreaFilter = useCallback(() => {
    setAreaFilterQuery('')
    setCatalogKey((n) => n + 1)
  }, [])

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

  function goToStep(target) {
    if (reachable[target] && !isLoading) setStep(target)
  }

  function resetAll() {
    clearPrediction(); setForm({ area: '', floor: '', built_year: '' }); setFieldErrors({})
    setSelectedApartment(null); setConfigurations({ status: 'idle', data: null, error: '' })
    setAreaFilterQuery(''); setCatalogKey((n) => n + 1)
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
    setFieldErrors(errors)
    setResult(null)
    setError('')
    if (Object.keys(errors).length) {
      setStatus('idle')
      const target = event.currentTarget.elements.namedItem(Object.keys(errors)[0])
      // 라디오 묶음이면 첫 번째 선택지로 포커스를 옮긴다.
      const focusable = target && typeof target.focus === 'function' ? target : target?.[0]
      focusable?.focus?.()
      return
    }

    const controller = new AbortController()
    activeRequest.current = controller
    setStatus('loading')
    try {
      const response = await predictEnsemble({ apartment_id: selectedApartment.apartment_id, area: values.area, floor: values.floor }, { signal: controller.signal })
      // An edited form or a newer request must never show an old response.
      if (activeRequest.current !== controller) return
      setResult({ price: response.predicted_price, inputs: values, apartmentId: selectedApartment.apartment_id,
        apartmentName: selectedApartment.display_name, districtName: selectedApartment.district_name,
        dongName: selectedApartment.dong_name, asOfDate: response.as_of_date,
        dataEndDate: response.data_end_date, referenceRows: response.reference_rows_365d,
        range: response.price_ranges.find((r) => r.level === '80') ?? null,
        // TODO(API): 같은 면적·같은 층대 최근 6개월 실거래 중앙값 { median, count, start, end, scope }
        recent: response.recent_trades_summary ?? null })
      setStatus('success')
      setStep(3)
    } catch (cause) {
      if (activeRequest.current !== controller) return
      setError(cause instanceof PredictionError
        ? cause.message : '예측 결과를 불러오지 못했습니다. 다시 시도해주세요.')
      setStatus('error')
    } finally {
      if (activeRequest.current === controller) activeRequest.current = null
    }
  }

  const panelProps = (id, extraClass) => ({
    ref: (element) => { panelRefs.current[id] = element },
    className: `${styles['step-panel']} ${styles[extraClass]}`,
    hidden: currentStep !== id,
    tabIndex: -1,
    'aria-label': `${id}단계: ${STEPS[id - 1].label}`,
  })

  return (
    <main className={styles['app']} aria-label="EconMetrics">
      <section className={styles['shell']} aria-labelledby="prediction-title">
        <header className={styles['intro']}>
          <p className={styles['eyebrow']}>청주시 상당·서원·흥덕·청원구 · 아파트 매매</p>
          <h1 id="prediction-title">{STEP_COPY[currentStep][0]}</h1>
          <p className={styles['description']}>{STEP_COPY[currentStep][1]}</p>
        </header>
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
        <div {...panelProps(1, 'panel-plain')}>
          {areaFilterQuery && (
            <div className={styles['apt-banner']} role="status">
              <div className={styles['apt-banner-text']}>
                <p className={styles['apt-banner-name']}>‘{areaFilterQuery}’ 지역 단지 목록</p>
                <p className={styles['apt-banner-meta']}>메인페이지에서 선택한 {areaFilterQuery} 소재 아파트만 표시하고 있어요.</p>
              </div>
              <button type="button" className={`${styles['ghost-button']} ${styles['ghost-small']}`} onClick={clearAreaFilter}>
                전체 단지 보기
              </button>
            </div>
          )}
          <ApartmentLookup key={catalogKey} predictionMode search={searchApartmentsWithAreaFilter} onContextChange={clearPrediction} onSelectionChange={selectApartment} />
          <div className={styles['action-bar']}>
            <div className={styles['action-bar-inner']}>
              <div className={styles['action-summary']}>
                <p className={styles['action-label']}>선택한 단지</p>
                <p className={styles['action-value']}>{selectedApartment
                  ? `${selectedApartment.display_name} · ${selectedApartment.district_name} ${selectedApartment.dong_name} · ${selectedApartment.built_year}년 건축`
                  : '아직 고르지 않았어요'}</p>
                {unavailable && <p className={styles['action-warning']} role="status">최근 1년 거래가 3건 미만이라 예측하지 않는 단지예요. 다른 단지를 골라주세요.</p>}
              </div>
              <button type="button" className={styles['primary-button']} disabled={!selectedApartment || unavailable} onClick={() => goToStep(2)}>
                다음: 조건 입력 →
              </button>
            </div>
          </div>
        </div>

        {/* 2단계: 전용면적·층수 입력 */}
        <div {...panelProps(2, 'panel-plain')}>
          <h2 className={styles['visually-hidden']}>조건 입력</h2>
          {selectedApartment && <div className={styles['apt-banner']}>
            <span className={styles['apt-banner-icon']}><BuildingIcon size={26} /></span>
            <div className={styles['apt-banner-text']}>
              <p className={styles['apt-banner-name']}>{selectedApartment.display_name}</p>
              <p className={styles['apt-banner-meta']}>청주시 {selectedApartment.district_name} {selectedApartment.dong_name} · {selectedApartment.built_year}년 건축</p>
              {fieldErrors.built_year && <p className={styles['field-error']}>{fieldErrors.built_year}</p>}
            </div>
            <button type="button" className={`${styles['ghost-button']} ${styles['ghost-small']}`} onClick={() => goToStep(1)} disabled={isLoading}>단지 변경</button>
          </div>}

          {configurations.status === 'loading' && <p className={styles['request-status']} role="status">선택 가능한 면적과 층수를 불러오는 중입니다.</p>}
          {configurations.status === 'error' && <div className={styles['request-error']} role="alert">
            <p>{configurations.error}</p>
            <button type="button" className={styles['secondary-button']} onClick={() => setConfigurationAttempt((n) => n + 1)}>면적·층수 다시 불러오기</button>
          </div>}
          {currentConfigurations && areas.length === 0 && <p className={styles['request-status']} role="status">거래 자료에서 확인된 면적·층이 없어 조회할 수 없습니다. 다른 단지를 선택해주세요.</p>}

          <form className={styles['condition-form']} onSubmit={handleSubmit} noValidate aria-busy={isLoading}>
            <div className={styles['condition-layout']}>
            <div className={styles['condition-choices']}>
            <fieldset className={styles['choice-group']} disabled={!areas.length || isLoading} aria-describedby="area-error">
              <legend className={styles['group-head']}>
                <span className={styles['group-title']}>전용면적</span>
                {areas.length > 0 && <span className={styles['group-note']}>거래 자료에서 확인된 {areas.length}개 면적</span>}
              </legend>
              <div className={styles['area-grid']}>
                {areas.map(({ area }) => {
                  const value = String(area)
                  const on = form.area === value
                  return (
                    <label key={value} className={`${styles['area-card']} ${on ? styles['area-card-on'] : ''}`}>
                      <input type="radio" name="area" value={value} checked={on} onChange={handleChange} className={styles['choice-input']} />
                      <span className={styles['area-value']}>{formatArea(area)}<small>㎡</small></span>
                      <span className={styles['area-pyeong']}>약 {(area / SQM_PER_PYEONG).toFixed(1)}평</span>
                      <span className={styles['choice-mark']} aria-hidden="true" />
                    </label>
                  )
                })}
              </div>
              <p className={styles['field-error']} id="area-error">{fieldErrors.area}</p>
            </fieldset>

            <fieldset className={styles['choice-group']} disabled={!floors.length || isLoading} aria-describedby="floor-error">
              <legend className={styles['group-head']}>
                <span className={styles['group-title']}>층수</span>
                {floors.length > 0 && <span className={styles['group-note']}>{formatArea(form.area)}㎡에서 확인된 {floors.length}개 층{form.floor ? ` · 선택: ${form.floor}층 (${floorBand(Number(form.floor))})` : ''}</span>}
              </legend>
              {floors.length > 0
                ? <div className={styles['floor-grid']}>
                  {floors.map((floor) => {
                    const value = String(floor)
                    const on = form.floor === value
                    return (
                      <label key={value} className={`${styles['floor-chip']} ${on ? styles['floor-chip-on'] : ''}`}>
                        <input type="radio" name="floor" value={value} checked={on} onChange={handleChange} className={styles['choice-input']} />
                        <span>{floor}층</span>
                      </label>
                    )
                  })}
                </div>
                : <p className={styles['group-empty']}>{areas.length ? '면적을 고르면 거래가 확인된 층이 나타나요.' : '단지의 면적 정보를 불러오면 층을 고를 수 있어요.'}</p>}
              <p className={styles['field-error']} id="floor-error">{fieldErrors.floor}</p>
            </fieldset>

            <details className={styles['help']}>
              <summary>면적·층은 실제 거래 자료 기준이에요 · 자세히</summary>
              <p>거래 자료에서 확인된 면적·층만 표시하며, 단지 전체 구성과 다를 수 있습니다.</p>
              {demo && <p>같은 단지·평형의 과거 거래와 단지 정보(세대수·최고층 등)를 쓰는 두 모델의 평균입니다. 거래 자료 {demo.data_end_date}까지 · 조회일 30일 전 거래까지 참고합니다.</p>}
              {form.built_year && <p>건축년도는 선택한 단지의 신고 건축연도({form.built_year}년)를 사용합니다.</p>}
            </details>
            </div>
            <aside className={styles['plan-panel']} aria-label="평면도">
              <div className={styles['plan-head']}>
                <span className={styles['plan-title']}>평면도</span>
                {form.area && <span className={styles['plan-chip']}>{formatArea(form.area)}㎡ · 약 {(Number(form.area) / SQM_PER_PYEONG).toFixed(1)}평</span>}
              </div>
              {/* TODO(데이터): 3D 평면도 이미지 → 없으면 2D 평면도 → 둘 다 없으면 아래 안내 */}
              <div className={styles['plan-slot']}>
                <svg width="64" height="64" viewBox="0 0 48 48" fill="none" aria-hidden="true" focusable="false">
                  <path d="M24 6 42 15v18L24 42 6 33V15L24 6Z" stroke="currentColor" strokeWidth="2.2" strokeLinejoin="round" />
                  <path d="M6 15l18 9 18-9M24 24v18" stroke="currentColor" strokeWidth="2" strokeLinejoin="round" />
                  <path d="M15 19.5v13.5M33 19.5v13.5M15 26.25l9 4.5 9-4.5" stroke="currentColor" strokeWidth="1.6" strokeDasharray="3 3" />
                </svg>
                <span className={styles['plan-slot-title']}>{form.area ? '3D 평면도 준비 중' : '면적을 고르면 평면도가 표시돼요'}</span>
                <span className={styles['plan-slot-desc']}>데이터가 연결되면 선택한 면적의 평면도가 이곳에 나와요</span>
              </div>
              <p className={styles['plan-note']}>면적을 바꾸면 평면도도 바뀌어요. 3D가 없으면 2D 평면도를, 둘 다 없으면 이 안내를 보여줘요.</p>
            </aside>
            </div>

            {isLoading && <p className={styles['request-status']} role="status">가격을 계산 중입니다.</p>}
            {error && <div className={styles['request-error']} role="alert">{error}</div>}

            <div className={styles['action-bar']}>
              <div className={styles['action-bar-inner']}>
                <div className={styles['action-summary']}>
                  <p className={styles['action-label']}>선택한 조건</p>
                  <p className={styles['action-value']}>
                    {selectedApartment?.display_name} · {form.area ? `${formatArea(form.area)}㎡` : '면적 미선택'} · {form.floor ? `${form.floor}층` : '층 미선택'}
                  </p>
                </div>
                <div className={styles['action-buttons']}>
                  <button type="button" className={styles['ghost-button']} onClick={() => goToStep(1)} disabled={isLoading}>이전</button>
                  <button type="submit" className={styles['primary-button']} disabled={isLoading || !demo || !hasSelection || unavailable}>
                    {isLoading ? '계산 중…' : !demo ? (demoError ? '모델 연결 필요' : '모델 연결 중') : !form.area ? '면적을 골라주세요' : !form.floor ? '층을 골라주세요' : '예상 가격 확인 →'}
                  </button>
                </div>
              </div>
            </div>
          </form>
        </div>

        {/* 3단계: 결과 */}
        <div {...panelProps(3, 'result-panel')}>
          <h2 className={styles['visually-hidden']}>예상 가격</h2>
          {result && (() => {
            const { amount, unit } = splitPrice(result.price)
            const band = floorBand(result.inputs.floor)
            const compare = compareRecent(result.price, result.recent)
            return (<>
              <section className={styles['hero']} aria-label="예측 결과" role="status">
                <span className={styles['hero-badge']}>최근 1년 같은 단지 거래 {result.referenceRows}건 참고</span>
                <p className={styles['hero-name']}>{result.apartmentName} {formatArea(result.inputs.area)}㎡ · {result.inputs.floor}층</p>
                <div className={styles['hero-compare']}>
                  <div className={styles['hero-recent']}>
                    <span className={styles['hero-label']}>최근 실거래가</span>
                    {result.recent
                      ? <span className={styles['hero-recent-price']}>{formatPriceManwon(result.recent.median)}</span>
                      : <span className={styles['hero-recent-empty']}>연결 준비 중</span>}
                    <span className={styles['hero-caption']}>{result.recent
                      ? `${result.recent.start}~${result.recent.end} 실거래 중앙값 · ${result.recent.scope ?? `같은 면적·${band}`} ${result.recent.count}건`
                      : `최근 6개월 · 같은 면적·${band} 실거래 중앙값`}</span>
                  </div>
                  <div className={styles['hero-divider']} aria-hidden="true" />
                  <div className={styles['hero-predicted']}>
                    <span className={styles['hero-label']}>오늘 기준 예상가 <span className={styles['hero-date']}>({result.asOfDate})</span></span>
                    <p className={styles['hero-price']}>
                      <span className={styles['hero-amount']}>{amount}</span>
                      {unit && <span className={styles['hero-unit']}>{unit}</span>}
                    </p>
                    {compare && <span className={`${styles['hero-change']} ${styles[`hero-change-${compare.trend}`]}`}>{compare.text}</span>}
                  </div>
                </div>
                <p className={styles['hero-sub']}>
                  평당 약 {formatManwon(result.price / (result.inputs.area / SQM_PER_PYEONG))} · ㎡당 약 {formatManwon(result.price / result.inputs.area)}
                </p>
                {result.range && <p className={styles['hero-range']}>
                  과거 오차 기준 범위 <strong>{formatPriceManwon(result.range.low)} ~ {formatPriceManwon(result.range.high)}</strong>
                </p>}
                <ul className={styles['hero-chips']} aria-label="조회 조건">
                  {(result.districtName || result.dongName) && <li>{[result.districtName, result.dongName].filter(Boolean).join(' ')}</li>}
                  <li>{formatArea(result.inputs.area)}㎡</li>
                  <li>{result.inputs.floor}층 ({band})</li>
                  <li>{result.inputs.built_year}년 건축</li>
                </ul>
              </section>
              <PriceTrendChart apartmentId={result.apartmentId} area={result.inputs.area} prediction={result} />
              <div className={styles['info-cards']}>
                <div className={styles['info-card']}>
                  <p className={styles['info-label']}>조회일</p>
                  <p className={styles['info-value']}>{result.asOfDate}</p>
                  <p className={styles['info-desc']}>예상가는 이 날짜에 거래된다고 보고 계산했어요</p>
                </div>
                <div className={styles['info-card']}>
                  <p className={styles['info-label']}>최근 실거래가 기준</p>
                  <p className={styles['info-value']}>최근 6개월 중앙값</p>
                  <p className={styles['info-desc']}>같은 면적·같은 층대({band} {FLOOR_BAND_RANGE[band]}) 거래예요. 없으면 같은 면적 전체 층으로 넓혀요.</p>
                </div>
                <div className={styles['info-card']}>
                  <p className={styles['info-label']}>거래 자료 기준</p>
                  <p className={styles['info-value']}>{result.dataEndDate}까지</p>
                  <p className={styles['info-desc']}>금액은 반올림해 표시돼요</p>
                </div>
                <div className={styles['info-card']}>
                  <p className={styles['info-label']}>가격 범위 기준</p>
                  <p className={styles['info-value']}>{result.range ? `과거 거래 ${result.range.level}%` : '범위 정보 없음'}</p>
                  <p className={styles['info-desc']}>{result.range
                    ? `개발 기간 거래의 80%가 이 오차 안에 들었어요 (2026년 9월 실제 거래는 ${Math.round(result.range.september_coverage * 100)}%). 보장 범위는 아니에요.`
                    : '이 조건은 가격 범위를 계산하지 않았어요.'}</p>
                </div>
              </div>
            </>)
          })()}
          <div className={styles['hero-actions']}>
            <button type="button" className={styles['primary-button']} onClick={() => goToStep(2)}>조건 바꿔서 다시 보기</button>
            <button type="button" className={styles['ghost-button']} onClick={() => goToStep(1)}>다른 단지 보기</button>
            <button type="button" className={styles['ghost-button']} onClick={resetAll}>처음부터 다시</button>
          </div>
        </div>

        {currentStep === 3 && <p className={styles['model-note']}>참고용 예상 금액이며 실제 거래와 차이가 있을 수 있습니다.</p>}
      </section>
    </main>
  )
}