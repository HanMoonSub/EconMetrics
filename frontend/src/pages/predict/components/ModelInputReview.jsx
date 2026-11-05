import styles from '../PredictPage.module.css'
import { useEffect, useRef, useState } from 'react'
import { checkModelInputs, ModelInputError, todaySeoul, validDay } from '../../../api/modelInputs.js'
import { validatePredictionInput } from '../../../utils/prediction.js'
import { blockingLabel, warningLabel } from '../../../utils/modelInputLabels.js'

const initial = { status: 'idle', result: null, error: '', context: '' }

export default function ModelInputReview({ selected, form, contextVersion, onFieldErrors, onDateChange }) {
  const [day, setDay] = useState(todaySeoul)
  const [state, setState] = useState(initial)
  const active = useRef(null)
  const today = todaySeoul()
  const context = JSON.stringify([selected?.apartment_id || '', day, form.area, form.floor, form.built_year, contextVersion])
  const visible = state.context === context ? state : initial

  useEffect(() => {
    active.current?.abort()
    active.current = null
    setState(initial)
    return () => { active.current?.abort(); active.current = null }
  }, [context])

  async function check() {
    if (!selected || active.current) return
    const { values, errors } = validatePredictionInput(form, Number(today.slice(0, 4)))
    onFieldErrors(errors)
    if (Object.keys(errors).length) {
      setState({ ...initial, status: 'error', context, error: '위의 면적·층·건축년도를 확인해주세요.' })
      document.getElementById(Object.keys(errors)[0])?.focus()
      return
    }
    if (!validDay(day) || day > today) {
      setState({ ...initial, status: 'error', context, error: '오늘까지의 올바른 조회일을 선택해주세요.' })
      return
    }
    const controller = new AbortController()
    active.current = controller
    setState({ ...initial, status: 'loading', context })
    try {
      const result = await checkModelInputs({ region_code: '43113', apartment_id: selected.apartment_id,
        as_of_date: day, ...values }, { signal: controller.signal })
      if (active.current !== controller) return
      setState({ status: 'success', result, error: '', context })
    } catch (error) {
      if (active.current !== controller) return
      setState({ ...initial, status: 'error', context, error: error instanceof ModelInputError
        ? error.message : '입력 조건을 확인하지 못했습니다. 다시 시도해주세요.' })
    } finally {
      if (active.current === controller) active.current = null
    }
  }

  const result = visible.result
  return <details className={styles['input-review']}>
    <summary id="input-review-title">자료 상태</summary>
    <p className={styles['field-help']}>선택한 단지와 입력값의 자료 상태를 확인합니다.</p>
    {selected ? <p className={styles['review-selection']}>{selected.dong_name} · {selected.display_name} · 신고 건축연도 {selected.built_year}년</p>
      : <p className={styles['request-status']}>위 목록에서 단지를 먼저 선택해주세요.</p>}
    <label htmlFor="input-review-date">자료 조회일</label>
    <div className={styles['search-row']}>
      <input id="input-review-date" type="date" max={today} value={day}
        onChange={(event) => { setDay(event.target.value); onDateChange() }} aria-describedby="input-review-date-help" />
      <button type="button" onClick={check} disabled={!selected || visible.status === 'loading'}>
        {visible.status === 'loading' ? '확인 중…' : visible.status === 'error' ? '다시 확인' : '자료 확인'}
      </button>
    </div>
    <p id="input-review-date-help" className={styles['field-help']}>가격 조회와 별도로 자료 상태를 확인합니다.</p>
    {visible.status === 'loading' && <p className={styles['request-status']} role="status">자료를 확인 중입니다.</p>}
    {visible.error && <div className={styles['request-error']} role="alert">{visible.error}</div>}
    {result && <section className={styles['input-review-result']} role="status" aria-label="입력 검토 결과">
      <p className={styles['review-title']}>{result.input_checks_passed ? '자료 조건 확인 완료' : '자료 확인 필요'}</p>
      {result.blocking_reasons.length > 0 && <ul>{result.blocking_reasons.map((code) => <li key={code}>{blockingLabel(code)}</li>)}</ul>}
      <p>{result.own_trade_rows === null ? '거래 기록 수를 확인할 수 없습니다.'
        : `참고할 거래 기록 ${result.own_trade_rows.toLocaleString('ko-KR')}개`}</p>
      {result.warnings.length > 0 && <details><summary>자료 검토 사항</summary>
        <ul>{result.warnings.map((code) => <li key={code}>{warningLabel(code)}</li>)}</ul>
      </details>}
      <details><summary>조회 기준</summary>
        <p>조회일: {day}</p>
        <p>자료 사용 가능일: {result.available_from_date}</p>
        <p>참조 계약일: {result.reference_start_inclusive} 이상 ~ {result.reference_end_exclusive} 미만</p>
        {result.missing_reference_months.length > 0 && <p>필요한 월 자료 누락: {result.missing_reference_months
          .map((month) => `${month.slice(0, 4)}.${month.slice(4)}`).join(', ')}</p>}
        <p>신고·정정에 따라 기록이 달라질 수 있습니다.</p>
      </details>
    </section>}
  </details>
}
