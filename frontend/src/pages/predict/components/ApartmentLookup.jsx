import styles from '../PredictPage.module.css'
import { useCallback, useEffect, useRef, useState } from 'react'
import { ApartmentError, getHistorySupport, HISTORY_END, HISTORY_START, searchApartments } from '../../../api/apartments.js'

const initialList = { status: 'idle', items: [], total: 0, offset: 0, query: '', error: '' }
const initialSupport = { status: 'idle', data: null, error: '' }
const supportLabels = {
  no_recent_history: '이 기간에 참고할 거래 기록이 없습니다.',
  limited_history: '비교할 거래 기록이 부족합니다.',
  history_available: '비교할 거래 기록이 있습니다.',
}

export default function ApartmentLookup({ onContextChange, onSelectionChange, predictionMode = false, search = searchApartments }) {
  const [query, setQuery] = useState('')
  const [list, setList] = useState(initialList)
  const [selectedId, setSelectedId] = useState('')
  const [day, setDay] = useState(HISTORY_END)
  const [support, setSupport] = useState(initialSupport)
  const listRequest = useRef(null)
  const supportRequest = useRef(null)
  const selected = list.items.find((item) => item.apartment_id === selectedId)

  const clearSupport = useCallback(() => {
    supportRequest.current?.abort()
    supportRequest.current = null
    setSupport(initialSupport)
    onContextChange()
  }, [onContextChange])

  const loadPage = useCallback(async (searchText, offset) => {
    listRequest.current?.abort()
    clearSupport()
    setSelectedId('')
    onSelectionChange(null)
    const controller = new AbortController()
    listRequest.current = controller
    setList({ ...initialList, status: 'loading', query: searchText, offset })
    try {
      const result = await search(searchText, { offset, signal: controller.signal })
      if (listRequest.current !== controller) return
      setList({ status: 'success', items: result.items, total: result.total, query: searchText, offset, error: '' })
    } catch (error) {
      if (listRequest.current !== controller) return
      setList({ ...initialList, status: 'error', query: searchText, offset,
        error: error instanceof ApartmentError ? error.message : '단지 목록을 불러오지 못했습니다.' })
    } finally {
      if (listRequest.current === controller) listRequest.current = null
    }
  }, [clearSupport, onSelectionChange, search])

  useEffect(() => {
    loadPage('', 0)
    return () => {
      listRequest.current?.abort()
      listRequest.current = null
      supportRequest.current?.abort()
      supportRequest.current = null
    }
  }, [loadPage])

  async function handleSupport(event) {
    event.preventDefault()
    if (!selected || supportRequest.current) return
    clearSupport()
    const controller = new AbortController()
    supportRequest.current = controller
    setSupport({ ...initialSupport, status: 'loading' })
    try {
      const data = await getHistorySupport(selected.apartment_id, day, { signal: controller.signal })
      if (supportRequest.current !== controller) return
      setSupport({ status: 'success', data, error: '' })
    } catch (error) {
      if (supportRequest.current !== controller) return
      setSupport({ ...initialSupport, status: 'error',
        error: error instanceof ApartmentError ? error.message : '이력을 확인하지 못했습니다.' })
    } finally {
      if (supportRequest.current === controller) supportRequest.current = null
    }
  }

  return (
    <section className={styles['catalog-section']} aria-labelledby="catalog-title">
      <h2 id="catalog-title">{predictionMode ? '단지 선택' : '단지 거래 이력'}</h2>
      {!predictionMode && <p className={styles['field-help']}>조회 기간: 2026.05.01~06.30</p>}
      <form onSubmit={(event) => { event.preventDefault(); loadPage(query.trim(), 0) }}>
        <label htmlFor="apartment-query">단지명 또는 법정동</label>
        <div className={styles['search-row']}>
          <input id="apartment-query" type="search" maxLength="80" value={query} placeholder="단지명이나 동 이름"
            onChange={(event) => {
              listRequest.current?.abort(); listRequest.current = null
              clearSupport(); setSelectedId(''); onSelectionChange(null); setList(initialList); setQuery(event.target.value)
            }} />
          <button type="submit" disabled={list.status === 'loading'}>검색</button>
        </div>
      </form>
      {list.status === 'loading' && <p className={styles['request-status']} role="status">단지 목록을 불러오는 중입니다.</p>}
      {list.status === 'error' && <div className={styles['request-error']} role="alert">
        <p>{list.error}</p>
        <button className={styles['secondary-button']} type="button" onClick={() => loadPage(list.query, list.offset)}>목록 다시 불러오기</button>
      </div>}
      {list.status === 'success' && (list.total === 0
        ? <p className={styles['request-status']} role="status">조건에 맞는 단지가 없습니다. 다른 이름이나 동으로 검색해주세요.</p>
        : <>
          <label htmlFor="apartment-choice">단지 선택</label>
          <select id="apartment-choice" value={selectedId} onChange={(event) => {
            clearSupport(); setSelectedId(event.target.value)
            onSelectionChange(list.items.find((item) => item.apartment_id === event.target.value) || null)
          }}>
            <option value="">단지를 선택해주세요</option>
            {list.items.map((item) => <option key={item.apartment_id} value={item.apartment_id}>
              {item.district_name ? `${item.district_name} ` : ''}{item.dong_name} · {item.display_name} · {item.built_year}년
              {item.prediction_available === false ? ' · 최근 거래 부족' : ''}
            </option>)}
          </select>
          <div className={styles['catalog-pagination']}>
            <span>{list.total}개 중 {list.offset + 1}~{Math.min(list.offset + list.items.length, list.total)}개</span>
            <div>
              <button className={styles['secondary-button']} type="button" disabled={list.offset === 0}
                onClick={() => loadPage(list.query, Math.max(0, list.offset - 20))}>이전</button>
              <button className={styles['secondary-button']} type="button" disabled={list.offset + list.items.length >= list.total}
                onClick={() => loadPage(list.query, list.offset + 20)}>다음</button>
            </div>
          </div>
        </>)}
      {selected?.identity_review_status === 'selection_group_reviewed_year_unavailable'
        && <p className={styles['field-help']}>건축연도는 신고된 값이며 추가 확인이 필요합니다.</p>}
      {!predictionMode && <><form onSubmit={handleSupport}>
        <label htmlFor="reference-date">과거 조회일</label>
        <div className={styles['search-row']}>
          <input id="reference-date" type="date" min={HISTORY_START} max={HISTORY_END} required value={day}
            onChange={(event) => { clearSupport(); setDay(event.target.value) }} />
          <button type="submit" disabled={!selected || support.status === 'loading'}>
            {support.status === 'loading' ? '조회 중…' : support.status === 'error' ? '다시 이력 확인' : '이력 확인'}
          </button>
        </div>
      </form>
      {support.status === 'loading' && <p className={styles['request-status']} role="status">거래 이력을 조회 중입니다.</p>}
      {support.status === 'error' && <div className={styles['request-error']} role="alert">{support.error}</div>}
      {support.data && <section className={styles['history-result']} role="status" aria-label="단지 이력 조회 결과">
        <p className={styles['history-name']}>{selected?.dong_name} · {selected?.display_name}</p>
        <p className={styles['history-count']}>같은 단지 거래 기록 {support.data.own_trade_rows.toLocaleString('ko-KR')}개</p>
        <p>{supportLabels[support.data.history_status]}</p>
        <details>
          <summary>자료 기준 보기</summary>
          <p>조회일: {support.data.as_of_date}</p>
          <p>원자료 확인일: {support.data.source_snapshot_date}</p>
          <p>참조 기간: {support.data.reference_start_inclusive} 이상 ~ {support.data.reference_end_exclusive} 미만</p>
          <p>2026.04.01 이전 거래를 집계했습니다. 이후 신고·정정 내역이 포함될 수 있습니다.</p>
        </details>
      </section>}
      <p className={styles['catalog-note']}>단지 선택은 거래 이력 조회용입니다. 위 선택은 기본 가격 계산에 반영되지 않습니다.</p></>}
    </section>
  )
}
