const API_BASE_URL = (import.meta.env?.VITE_API_BASE_URL || 'http://localhost:8000').replace(/\/+$/, '')
export const HISTORY_START = '2026-05-01'
export const HISTORY_END = '2026-06-30'
const ID = /^43113-\d+$/

export class ApartmentError extends Error {
  constructor(message, code) {
    super(message)
    this.name = 'ApartmentError'
    this.code = code
  }
}

const invalidResponse = () => new ApartmentError('단지 자료의 형식을 확인하지 못했습니다. 다시 시도해주세요.', 'invalid_response')
const integer = (value) => Number.isSafeInteger(value) && value >= 0
const validDay = (value) => typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value)
  && Number.isFinite(Date.parse(`${value}T00:00:00Z`))
  && new Date(`${value}T00:00:00Z`).toISOString().slice(0, 10) === value

async function getJson(path, { signal, timeoutMs = 15000 } = {}) {
  if (signal?.aborted) throw new DOMException('요청이 취소됐습니다.', 'AbortError')
  const controller = new AbortController()
  const cancel = () => controller.abort()
  signal?.addEventListener('abort', cancel, { once: true })
  let timedOut = false
  const timer = setTimeout(() => { timedOut = true; controller.abort() }, timeoutMs)
  try {
    const response = await fetch(`${API_BASE_URL}${path}`, { signal: controller.signal })
    if (!response.ok) {
      const errors = {
        404: ['단지를 찾을 수 없습니다. 목록을 다시 조회해주세요.', 'not_found'],
        409: ['단지 식별 정보 확인이 필요합니다. 다른 단지를 선택해주세요.', 'review_required'],
        422: ['검색 조건과 지원하는 조회일을 확인해주세요.', 'invalid_input'],
        503: ['현재 단지 자료를 확인할 수 없습니다. 잠시 후 다시 시도해주세요.', 'unavailable'],
      }
      const [message, code] = errors[response.status] || ['단지 조회를 처리하지 못했습니다. 다시 시도해주세요.', 'server_error']
      throw new ApartmentError(message, code)
    }
    return await response.json()
  } catch (error) {
    if (signal?.aborted) throw new DOMException('요청이 취소됐습니다.', 'AbortError')
    if (timedOut) throw new ApartmentError('응답 시간이 길어지고 있습니다. 잠시 후 다시 시도해주세요.', 'timeout')
    if (error instanceof ApartmentError) throw error
    if (error instanceof SyntaxError) throw invalidResponse()
    throw new ApartmentError('단지 조회 서버에 연결할 수 없습니다. 다시 시도해주세요.', 'network_error')
  } finally {
    clearTimeout(timer)
    signal?.removeEventListener('abort', cancel)
  }
}

export async function searchApartments(query = '', { offset = 0, signal, timeoutMs } = {}) {
  const q = query.trim()
  if (q.length > 80 || !integer(offset)) throw new ApartmentError('검색 조건을 확인해주세요.', 'invalid_input')
  const params = new URLSearchParams({ q, limit: '20', offset: String(offset) })
  const result = await getJson(`/apartments?${params}`, { signal, timeoutMs })
  if (!result || result.region_code !== '43113' || result.catalog_version !== '20261102-reviewed'
      || result.source_snapshot_date !== '2026-10-31' || result.inventory_end_exclusive !== '2026-07-01'
      || result.physical_complex_identity_verified !== false || result.experimental_price_available !== false
      || !integer(result.total) || result.limit !== 20 || result.offset !== offset
      || !Array.isArray(result.items)
      || result.items.length !== Math.min(20, Math.max(result.total - offset, 0))) throw invalidResponse()
  const ids = new Set()
  for (const item of result.items) {
    if (!item || !ID.test(item.apartment_id) || ids.has(item.apartment_id)
        || typeof item.name !== 'string' || !item.name.trim()
        || typeof item.display_name !== 'string' || !item.display_name.trim()
        || !['not_individually_reviewed', 'selection_group_reviewed', 'selection_group_reviewed_year_unavailable'].includes(item.identity_review_status)
        || typeof item.dong_name !== 'string' || !item.dong_name.trim()
        || !/^43113\d{5}$/.test(item.dong_code) || item.selection_status !== 'selectable'
        || !integer(item.built_year) || item.built_year < 1900 || item.built_year > 2026) throw invalidResponse()
    ids.add(item.apartment_id)
  }
  return result
}

export async function getHistorySupport(apartmentId, day, options = {}) {
  if (!ID.test(apartmentId) || !validDay(day) || day < HISTORY_START || day > HISTORY_END) {
    throw new ApartmentError('단지와 조회일을 확인해주세요. 2026년 5~6월만 조회할 수 있습니다.', 'invalid_input')
  }
  const result = await getJson(`/apartments/${encodeURIComponent(apartmentId)}/history-support?${new URLSearchParams({ as_of_date: day })}`, options)
  const count = result?.own_trade_rows
  const status = count >= 3 ? 'history_available' : count === 0 ? 'no_recent_history' : 'limited_history'
  const shiftedDay = (days) => new Date(Date.parse(`${day}T00:00:00Z`) - days * 86400000).toISOString().slice(0, 10)
  if (!result || result.apartment_id !== apartmentId || result.as_of_date !== day || result.region_code !== '43113'
      || result.catalog_version !== '20261102-reviewed' || result.mode !== 'historical_reference_only'
      || result.source_snapshot_date !== '2026-10-31' || !integer(count)
      || result.history_status !== status || result.same_complex_minimum_met !== (count >= 3)
      || result.reference_start_inclusive !== shiftedDay(365) || result.reference_end_exclusive !== shiftedDay(30)
      || result.reference_pool_end_exclusive !== '2026-04-01'
      || result.historical_reporting_availability_verified !== false || result.experimental_price_available !== false
      || result.serving_approved !== false || Object.hasOwn(result, 'predicted_price')) throw invalidResponse()
  return result
}
