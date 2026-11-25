import { API_BASE_URL } from './base.js'

// 홈·랭킹 페이지용 시세 API. 모든 금액은 실거래가 중앙값(만원)이며 모델 예측값이 아닙니다.

export class MarketError extends Error {
  constructor(message, code) {
    super(message)
    this.name = 'MarketError'
    this.code = code
  }
}

const MESSAGES = {
  invalid_input: '조회 조건을 확인해주세요.',
  apartment_not_found: '단지를 찾을 수 없습니다.',
  market_unavailable: '거래 자료를 불러오지 못했습니다. 잠시 후 다시 시도해주세요.',
}

async function getJson(path, params, { signal, timeoutMs = 15000 } = {}) {
  if (signal?.aborted) throw new DOMException('취소', 'AbortError')
  const controller = new AbortController()
  const abort = () => controller.abort()
  signal?.addEventListener('abort', abort, { once: true })
  let timedOut = false
  const timer = setTimeout(() => { timedOut = true; controller.abort() }, timeoutMs)
  const query = params
    ? new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null).map(([k, v]) => [k, String(v)]))
    : null
  try {
    const response = await fetch(`${API_BASE_URL}${path}${query && query.size ? `?${query}` : ''}`, { signal: controller.signal })
    if (!response.ok) {
      let code
      try { code = (await response.json())?.detail?.code } catch { /* 알려진 코드만 사용 */ }
      throw new MarketError(MESSAGES[code] || MESSAGES.market_unavailable, code || 'unavailable')
    }
    return await response.json()
  } catch (error) {
    if (signal?.aborted) throw new DOMException('취소', 'AbortError')
    if (timedOut) throw new MarketError('응답이 늦어지고 있습니다. 다시 시도해주세요.', 'timeout')
    if (error instanceof MarketError) throw error
    throw new MarketError('서버에 연결하지 못했습니다. 잠시 후 다시 시도해주세요.', 'network_error')
  } finally {
    clearTimeout(timer); signal?.removeEventListener('abort', abort)
  }
}

/** 홈: 거래 건수·단지 수·최근 월 중앙값·월별 추이·모델 검증 오차 */
export function getSummary(options) {
  return getJson('/api/v1/summary', null, options)
}

/** 랭킹: 구(상당·서원·흥덕·청원)·동·면적 구간·기간 선택지 */
export function getRankingFilters(options) {
  return getJson('/api/v1/rankings/filters', null, options)
}

/**
 * 랭킹 목록.
 * sort: 'price' | 'price_per_m2' | 'change_rate' | 'trade_count'
 * area_band: 'all' | 'up_to_60' | '60_85' | 'over_85', period: '3m' | '6m' | '12m'
 */
export function getRankings({ sort = 'price', district = '', dong = '', area_band = 'all', period = '3m', min_trades, limit = 20, offset = 0 } = {}, options) {
  return getJson('/api/v1/rankings', { sort, district, dong, area_band, period, min_trades, limit, offset }, options)
}

/** 청주 전체·구별(district: '43111'~'43114')·동별 월별 중앙값 추이 */
export function getMarketTrend({ district = '', dong = '', area_band = 'all', months = 12 } = {}, options) {
  return getJson('/api/v1/market/trend', { district, dong, area_band, months }, options)
}

/** 단지별 월별 중앙값 추이. area를 주면 그 면적(±0.5㎡) 거래만 집계한다. */
export function getApartmentTrend(apartmentId, { area_band = 'all', months = 12, area } = {}, options) {
  return getJson(`/api/v1/apartments/${encodeURIComponent(apartmentId)}/trend`, { area_band, months, area }, options)
}
