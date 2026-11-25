import { useEffect, useMemo, useState } from 'react'
import {
  CartesianGrid, ComposedChart, ErrorBar, Line, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import { getApartmentTrend } from '../../../api/market.js'
import { formatPriceManwon } from '../../../utils/prediction.js'
import styles from '../PredictPage.module.css'

const MONTHS = 24
const ACTUAL = '#174b3c'
const PREDICTED = '#d99a1e'
const MUTED = '#9fb3a9'

// '2026-09' → 다음 달 '2026-10'
function nextMonth(month) {
  const [y, m] = month.split('-').map(Number)
  return m === 12 ? `${y + 1}-01` : `${y}-${String(m + 1).padStart(2, '0')}`
}

const shortMonth = (month) => `${month.slice(2, 4)}.${month.slice(5, 7)}`

// 축 눈금: 1억 이상은 '1.15억', 아래는 '9,800만'
function axisPrice(value) {
  if (value >= 10000) return `${(value / 10000).toFixed(value >= 100000 ? 1 : 2).replace(/\.?0+$/, '')}억`
  return `${new Intl.NumberFormat('ko-KR').format(Math.round(value))}만`
}

// 실거래 월별 중앙값 + (자료 끝 ~ 조회 월) 빈 달 + 조회 월 예상가 한 점
export function buildChartData(points, prediction) {
  const rows = points.map((p) => ({ month: p.month, actual: p.median_price, count: p.trade_count }))
  const lastActual = [...rows].reverse().find((r) => r.actual != null)
  const target = prediction.asOfDate.slice(0, 7)
  let month = rows.length ? rows[rows.length - 1].month : target
  while (month < target) {
    month = nextMonth(month)
    rows.push({ month, actual: null, count: 0 })
  }
  let predicted = rows.find((r) => r.month === target)
  if (!predicted) rows.push(predicted = { month: target, actual: null, count: 0 })
  predicted.predicted = prediction.price
  if (prediction.range) predicted.range = [prediction.price - prediction.range.low, prediction.range.high - prediction.price]
  // 마지막 실거래 → 예상가 점선
  if (lastActual && lastActual !== predicted) {
    lastActual.bridge = lastActual.actual
    predicted.bridge = prediction.price
  }
  return rows
}

function ChartTooltip({ active, payload }) {
  if (!active || !payload?.length) return null
  const row = payload[0].payload
  if (row.actual == null && row.predicted == null) return null
  return (
    <div className={styles['trend-tooltip']}>
      <p className={styles['trend-tooltip-month']}>{row.month.replace('-', '년 ')}월</p>
      {row.actual != null && <p>실거래 중앙값 <strong>{formatPriceManwon(row.actual)}</strong> · {row.count}건</p>}
      {row.predicted != null && <p>오늘 기준 예상가 <strong>{formatPriceManwon(row.predicted)}</strong></p>}
    </div>
  )
}

export default function PriceTrendChart({ apartmentId, area, prediction }) {
  const [state, setState] = useState({ status: 'loading', points: [], error: '' })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    setState({ status: 'loading', points: [], error: '' })
    getApartmentTrend(apartmentId, { area, months: MONTHS }, { signal: controller.signal })
      .then((data) => setState({ status: 'success', points: data.points ?? [], error: '' }))
      .catch((cause) => {
        if (!controller.signal.aborted) setState({ status: 'error', points: [], error: cause.message })
      })
    return () => controller.abort()
  }, [apartmentId, area, attempt])

  const data = useMemo(() => (state.status === 'success' ? buildChartData(state.points, prediction) : []),
    [state, prediction])
  const tradeCount = state.points.reduce((sum, p) => sum + p.trade_count, 0)
  const domain = useMemo(() => {
    const values = data.flatMap((r) => [r.actual, r.predicted,
      r.range && r.predicted - r.range[0], r.range && r.predicted + r.range[1]]).filter((v) => v != null)
    if (!values.length) return ['auto', 'auto']
    const low = Math.min(...values), high = Math.max(...values)
    const pad = Math.max((high - low) * 0.12, high * 0.03)
    // 눈금이 1.61억처럼 어색하지 않게 500만 원 단위로 맞춘다
    const step = high > 50000 ? 5000 : 500
    return [Math.max(0, Math.floor((low - pad) / step) * step), Math.ceil((high + pad) / step) * step]
  }, [data])

  return (
    <section className={styles['trend-card']} aria-labelledby="trend-title">
      <div className={styles['trend-head']}>
        <div>
          <h3 id="trend-title" className={styles['trend-title']}>이 단지 실거래가 추이</h3>
          <p className={styles['trend-sub']}>같은 면적({area}㎡) · 최근 {MONTHS}개월 월별 실거래 중앙값
            {state.status === 'success' && ` · 총 ${tradeCount}건`}</p>
        </div>
        <ul className={styles['trend-legend']} aria-hidden="true">
          <li><span className={styles['legend-actual']} />실거래 중앙값</li>
          <li><span className={styles['legend-predicted']} />오늘 기준 예상가{prediction.range && ' · 오차 범위'}</li>
        </ul>
      </div>

      {state.status === 'loading' && <div className={styles['trend-placeholder']}>거래 자료를 불러오는 중…</div>}
      {state.status === 'error' && <div className={styles['trend-placeholder']} role="alert">
        <p>{state.error}</p>
        <button type="button" className={styles['secondary-button']} onClick={() => setAttempt((n) => n + 1)}>다시 시도</button>
      </div>}
      {state.status === 'success' && tradeCount === 0 && <div className={styles['trend-placeholder']}>
        최근 {MONTHS}개월 동안 이 면적의 실거래가 없어요.
      </div>}
      {state.status === 'success' && tradeCount > 0 && <>
        <div className={styles['trend-chart']} role="img"
          aria-label={`최근 ${MONTHS}개월 같은 면적 실거래 ${tradeCount}건의 월별 중앙값과 오늘 기준 예상가 ${formatPriceManwon(prediction.price)}`}>
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={data} margin={{ top: 16, right: 16, bottom: 4, left: 4 }}>
              <CartesianGrid vertical={false} stroke="#e7eee9" />
              <XAxis dataKey="month" tickFormatter={shortMonth} tick={{ fill: '#8a9a92', fontSize: 12 }}
                tickLine={false} axisLine={{ stroke: '#d5e0d9' }} interval="preserveStartEnd" minTickGap={24} />
              <YAxis domain={domain} tickFormatter={axisPrice} tick={{ fill: '#8a9a92', fontSize: 12 }}
                tickLine={false} axisLine={false} width={56} />
              <Tooltip content={<ChartTooltip />} cursor={{ stroke: '#cfdcd4', strokeDasharray: '3 3' }} />
              {/* 거래 없는 달을 건너뛴 흐름(옅은 점선)과 실제 연속 구간(실선)을 겹쳐 그린다 */}
              <Line dataKey="actual" connectNulls stroke={MUTED} strokeWidth={1.5} strokeDasharray="4 4"
                dot={false} activeDot={false} isAnimationActive={false} />
              <Line dataKey="actual" stroke={ACTUAL} strokeWidth={2.5} connectNulls={false}
                dot={{ r: 4, fill: ACTUAL, strokeWidth: 0 }} activeDot={{ r: 6 }} isAnimationActive={false} />
              <Line dataKey="bridge" connectNulls stroke={PREDICTED} strokeWidth={2} strokeDasharray="6 5"
                dot={false} activeDot={false} isAnimationActive={false} />
              <Line dataKey="predicted" stroke="none" isAnimationActive={false}
                dot={{ r: 7, fill: PREDICTED, stroke: '#fff', strokeWidth: 2 }} activeDot={{ r: 8, fill: PREDICTED }}>
                {prediction.range && <ErrorBar dataKey="range" width={10} strokeWidth={2} stroke={PREDICTED} direction="y" />}
              </Line>
            </ComposedChart>
          </ResponsiveContainer>
        </div>
        <p className={styles['trend-note']}>
          점은 거래가 있었던 달이에요. 거래가 없는 달은 옅은 점선으로 건너뛰었고,
          실거래 자료가 끝난 뒤부터 오늘까지는 노란 점선으로 이었어요.
        </p>
      </>}
    </section>
  )
}
