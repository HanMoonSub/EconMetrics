import { API_BASE_URL } from './base.js'
import { PredictionError } from './predict.js'

const MODEL = 'cheongju-public-20261112-v1'
const SERVICE = 'ensemble-web-20261112-v1'
const ID = /^431(11|12|13|14)-\d+$/
const invalid = () => new PredictionError('계산 결과를 확인하지 못했습니다. 다시 시도해주세요.', 'invalid_response')
const validDate = (s) => typeof s === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(s)
  && new Date(`${s}T00:00:00Z`).toISOString?.().slice(0, 10) === s
const messages = {
  insufficient_own_history: '이 단지는 최근 1년 거래가 3건 미만이라 예측하지 않습니다. 다른 단지를 선택하세요.',
  outside_supported_range: '이 단지에서 거래된 적 있는 면적·층수 범위를 벗어났습니다.',
  apartment_not_found: '등록된 단지를 찾을 수 없습니다. 다시 선택해주세요.',
  date_changed: '조회일이 변경됐습니다. 다시 조회해주세요.',
  ensemble_unavailable: '예측 모델을 불러오지 못했습니다. 잠시 후 다시 시도해주세요.',
}

async function request(path, body, { signal, timeoutMs = 15000 } = {}) {
  if (signal?.aborted) throw new DOMException('취소', 'AbortError')
  const controller = new AbortController()
  const abort = () => controller.abort()
  signal?.addEventListener('abort', abort, { once: true })
  let timedOut = false
  const timer = setTimeout(() => { timedOut = true; controller.abort() }, timeoutMs)
  try {
    const response = await fetch(`${API_BASE_URL}${path}`, {
      ...(body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {}),
      signal: controller.signal,
    })
    if (!response.ok) {
      let code
      try { code = (await response.json())?.detail?.code } catch { /* Known messages only. */ }
      throw new PredictionError(messages[code] || (response.status === 422 ? '입력값과 허용 범위를 확인해주세요.'
        : '서버에 연결하지 못했습니다. 잠시 후 다시 시도해주세요.'),
      response.status === 422 ? 'invalid_input' : response.status === 409 ? 'unsupported' : 'unavailable')
    }
    return await response.json()
  } catch (error) {
    if (signal?.aborted) throw new DOMException('취소', 'AbortError')
    if (timedOut) throw new PredictionError('응답이 늦어지고 있습니다. 다시 시도해주세요.', 'timeout')
    if (error instanceof PredictionError) throw error
    throw new PredictionError('서버 응답을 확인하지 못했습니다. 다시 시도해주세요.', 'network_error')
  } finally {
    clearTimeout(timer); signal?.removeEventListener('abort', abort)
  }
}

function checkContext(data) {
  if (data?.service_version !== SERVICE || data.model_version !== MODEL || !validDate(data.as_of_date)
      || !validDate(data.reference_end_exclusive) || !validDate(data.data_end_date)
      || data.price_unit !== '만원' || data.final_evaluation_complete !== false) throw invalid()
  return data
}

export async function getEnsembleStatus(options = {}) {
  const data = checkContext(await request('/api/v1/ensemble/model', null, options))
  if (data.available !== true || !Array.isArray(data.region_codes) || !Number.isSafeInteger(data.apartments)) throw invalid()
  return data
}

export async function searchEnsembleApartments(query = '', { offset = 0, ...options } = {}) {
  if (typeof query !== 'string' || query.trim().length > 80 || !Number.isSafeInteger(offset) || offset < 0) throw invalid()
  const data = await request(`/api/v1/ensemble/apartments?${new URLSearchParams({ q: query.trim(), limit: '20', offset: String(offset) })}`, null, options)
  if (!Number.isSafeInteger(data?.total) || data.limit !== 20 || data.offset !== offset || !Array.isArray(data.items)
      || data.items.length !== Math.min(20, Math.max(0, data.total - offset))) throw invalid()
  const ids = new Set()
  for (const item of data.items) {
    if (!ID.test(item?.apartment_id) || ids.has(item.apartment_id)
        || !['name', 'display_name', 'dong_name', 'district_name'].every((key) => typeof item[key] === 'string' && item[key].trim())
        || !Number.isInteger(item.built_year) || typeof item.prediction_available !== 'boolean'
        || !Number.isSafeInteger(item.recent_trades)) throw invalid()
    ids.add(item.apartment_id)
  }
  return data
}

export async function getEnsembleConfigurations(apartmentId, options = {}) {
  if (!ID.test(apartmentId)) throw new PredictionError('단지를 먼저 선택해주세요.', 'invalid_input')
  const data = await request(`/api/v1/ensemble/apartments/${encodeURIComponent(apartmentId)}/configurations`, null, options)
  if (data?.apartment_id !== apartmentId || data.complete_inventory !== false || !Array.isArray(data.areas)) throw invalid()
  let previous = 0
  for (const item of data.areas) {
    if (!Number.isFinite(item?.area) || item.area <= previous || !Array.isArray(item.floors) || item.floors.length === 0
        || item.floors.some((f, i) => !Number.isInteger(f) || f < 1 || (i > 0 && f <= item.floors[i - 1]))) throw invalid()
    previous = item.area
  }
  return data
}

export async function predictEnsemble(input, options = {}) {
  const body = { apartment_id: input.apartment_id, area: input.area, floor: input.floor }
  const data = checkContext(await request('/api/v1/ensemble/predictions', body, options))
  if (data.apartment_id !== input.apartment_id || data.area !== input.area || data.floor !== input.floor
      || !Number.isFinite(data.predicted_price) || data.predicted_price <= 0
      || !Number.isSafeInteger(data.reference_rows_365d) || data.reference_rows_365d < 3
      || !Array.isArray(data.price_ranges)
      || data.price_ranges.some((r) => !(r.low > 0 && r.low <= data.predicted_price && data.predicted_price <= r.high))
      || !validRecent(data.recent_trades_summary)
      || !validFuture(data.future_ranges, data.predicted_price)) throw invalid()
  return { ...data, future_ranges: data.future_ranges ?? [] }
}

// 3년 뒤 착공·미분양 신호(실험적)는 없을 수 있다.
function validSignal(g) {
  if (g == null) return true
  return ['up', 'down', 'flat'].includes(g.direction) && Number.isFinite(g.change) && Math.abs(g.change) < 1
    && Array.isArray(g.drivers) && g.drivers.every((d) => typeof d?.label === 'string' && typeof d.detail === 'string'
      && Number.isFinite(d.effect))
    && Number.isFinite(g.flat_mape) && Number.isInteger(g.years_better) && Number.isInteger(g.years)
}

// 1년·3년 뒤 참고 범위는 없을 수 있다(구버전 서버). 있으면 형식과 오늘 예상가 포함 여부를 확인한다.
function validFuture(list, price) {
  if (list == null) return true
  const fraction = (v) => Number.isFinite(v) && v >= 0 && v <= 1
  return Array.isArray(list) && list.every((r) => [12, 36].includes(r?.horizon_months)
    && r.low > 0 && r.low <= r.point && r.point <= r.high && r.low <= price && price <= r.high
    && fraction(r.point_mape) && fraction(r.point_within10) && validSignal(r.signal)
    && fraction(r.backtest_coverage) && fraction(r.worst_year_coverage) && Number.isInteger(r.worst_year))
}

// 최근 실거래 요약은 없을 수 있다(null). 있으면 형식을 확인한다.
function validRecent(r) {
  return r == null || (Number.isFinite(r.median) && r.median > 0 && Number.isSafeInteger(r.count) && r.count >= 1
    && validDate(r.start) && validDate(r.end) && r.start <= r.end && typeof r.scope === 'string' && r.scope.trim() !== '')
}
