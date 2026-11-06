import { API_BASE_URL } from './base.js'
import { PredictionError } from './predict.js'

const MODEL = 'school-bus-residual-20261106-v1'
const VERSION = 'spatial-trial-web-20261106-v1'
const fields = ['region_code', 'apartment_id', 'area', 'floor', 'built_year']
const invalid = () => new PredictionError('계산 결과를 확인하지 못했습니다. 다시 시도해주세요.', 'invalid_response')
const validDate = (s) => typeof s === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(s)
  && Number.isFinite(Date.parse(`${s}T00:00:00Z`)) && new Date(`${s}T00:00:00Z`).toISOString().slice(0, 10) === s
const shift = (s, days) => new Date(Date.parse(`${s}T00:00:00Z`) + days * 86400000).toISOString().slice(0, 10)

function checkContext(data) {
  if (!validDate(data?.as_of_date) || data.service_version !== VERSION || data.model_version !== MODEL
      || data.mode !== 'trial_estimate' || data.data_end_date !== '2026-09-30' || data.price_unit !== '만원'
      || data.live_price !== false || data.final_evaluation_complete !== false
      || data.accessibility_features_applied !== true || data.accessibility_feature_count !== 12
      || data.facility_snapshot_date !== '2026-11-06' || data.distance_measure !== 'straight_line'
      || data.as_of_date < data.facility_snapshot_date
      || data.forecast_start_inclusive !== shift(data.as_of_date, 1)
      || data.forecast_end_inclusive !== shift(data.as_of_date, 30)
      || data.reference_start_inclusive !== shift(data.as_of_date, -365)
      || data.reference_end_exclusive !== '2026-10-01') throw invalid()
  return data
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
      const messages = {
        insufficient_own_history: '이 단지는 비교할 거래 기록이 부족합니다. 다른 단지를 선택하세요.',
        reported_year_mismatch: '건축연도를 선택한 단지의 연도와 맞춰주세요.',
        outside_supported_range: '입력값이 지원 범위를 벗어났습니다.',
        identity_review_required: '단지 정보를 확인할 수 없습니다. 다른 단지를 선택하세요.',
        date_changed: '조회일이 변경됐습니다. 다시 조회해주세요.',
        data_not_available: '현재 날짜에 사용할 수 있는 예측 자료가 없습니다.',
        apartment_not_found: '등록된 단지를 찾을 수 없습니다. 다시 선택해주세요.',
        unobserved_configuration: '거래 자료에서 확인된 전용면적과 층수를 다시 선택해주세요.',
        spatial_features_unavailable: '이 단지의 학교·버스 접근성 자료가 확인되지 않아 예측할 수 없습니다. 다른 단지를 선택해주세요.',
      }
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

export async function getTrialStatus(options = {}) {
  const data = checkContext(await request('/api/v1/model', null, options))
  if (data.available !== true || data.region_code !== '43113' || data.minimum_reference_rows !== 3
      || !['area', 'floor', 'built_year'].every((key) => {
        const bounds = data.feature_bounds?.[key]
        return Number.isFinite(bounds?.min) && Number.isFinite(bounds?.max) && bounds.min <= bounds.max
      })) throw invalid()
  return data
}

export async function predictTrial(input, { context, ...options } = {}) {
  const body = Object.fromEntries(fields.map((key) => [key, input[key]]))
  const data = checkContext(await request('/api/v1/predictions', body, options))
  if (context && data.as_of_date !== context.as_of_date)
    throw new PredictionError('조회일이 변경됐습니다. 다시 조회해주세요.', 'stale_context')
  if (!Number.isFinite(data.predicted_price) || data.predicted_price <= 0
      || !Number.isSafeInteger(Math.round(data.predicted_price * 10000))
      || data.apartment_id !== input.apartment_id || !Number.isSafeInteger(data.reference_rows) || data.reference_rows < 3
      || !['area', 'floor', 'built_year'].every((key) => data.inputs?.[key] === input[key])) throw invalid()
  return data
}

export async function searchTrialApartments(query = '', { offset = 0, ...options } = {}) {
  if (typeof query !== 'string' || query.trim().length > 80 || !Number.isSafeInteger(offset) || offset < 0) throw invalid()
  const data = await request(`/api/v1/apartments?${new URLSearchParams({ q: query.trim(), limit: '20', offset: String(offset) })}`, null, options)
  if (data?.region_code !== '43113' || data.catalog_version !== '20261102-reviewed'
      || !Number.isSafeInteger(data.total) || data.total < 0 || data.limit !== 20 || data.offset !== offset
      || !Array.isArray(data.items) || data.items.length !== Math.min(20, Math.max(0, data.total - offset))) throw invalid()
  const ids = new Set()
  for (const item of data.items) {
    if (!/^43113-\d+$/.test(item?.apartment_id) || ids.has(item.apartment_id)
        || !['name', 'display_name', 'dong_name'].every((key) => typeof item[key] === 'string' && item[key].trim())
        || !Number.isInteger(item.built_year) || item.built_year < 1900 || item.built_year > 2026
        || !['not_individually_reviewed', 'selection_group_reviewed', 'selection_group_reviewed_year_unavailable'].includes(item.identity_review_status)) throw invalid()
    ids.add(item.apartment_id)
  }
  return data
}

export async function getTrialConfigurations(apartment, { context, ...options } = {}) {
  if (!/^43113-\d+$/.test(apartment?.apartment_id) || !Number.isInteger(apartment.built_year)) throw invalid()
  const data = await request(`/api/v1/apartments/${encodeURIComponent(apartment.apartment_id)}/configurations`, null, options)
  if (data?.configuration_version !== 'observed-configurations-v1' || data.region_code !== '43113'
      || data.apartment_id !== apartment.apartment_id || data.built_year !== apartment.built_year
      || data.source !== 'selected_reference_trades' || data.complete_inventory !== false
      || !validDate(data.as_of_date) || data.reference_start_inclusive !== shift(data.as_of_date, -365)
      || data.reference_end_exclusive !== '2026-10-01' || !Array.isArray(data.areas)) throw invalid()
  if (context && (data.as_of_date !== context.as_of_date
      || data.reference_start_inclusive !== context.reference_start_inclusive
      || data.reference_end_exclusive !== context.reference_end_exclusive))
    throw new PredictionError('조회일이 변경됐습니다. 다시 연결해주세요.', 'stale_context')
  let previousArea = 0
  for (const item of data.areas) {
    if (!Number.isFinite(item?.area) || item.area <= previousArea || item.area > 1000
        || !Array.isArray(item.floors) || item.floors.length === 0
        || (context && (item.area < context.feature_bounds.area.min || item.area > context.feature_bounds.area.max))) throw invalid()
    let previousFloor = 0
    for (const floor of item.floors) {
      if (!Number.isInteger(floor) || floor <= previousFloor || floor > 100
          || (context && (floor < context.feature_bounds.floor.min || floor > context.feature_bounds.floor.max))) throw invalid()
      previousFloor = floor
    }
    previousArea = item.area
  }
  return data
}

export async function getApartmentAreas(apartmentId, options = {}) {
  if (typeof apartmentId !== 'string' || !/^43113-\d+$/.test(apartmentId) || apartmentId.length > 40)
    throw new PredictionError('단지를 먼저 선택해주세요.', 'invalid_input')
  const data = await request(`/api/v1/apartments/${encodeURIComponent(apartmentId)}/areas`, null, options)
  if (data?.apartment_id !== apartmentId || data.region_code !== '43113'
      || data.source !== 'reviewed_trade_observations' || data.complete_type_inventory !== false
      || data.source_start_inclusive !== '2024-01-01' || data.source_end_exclusive !== '2026-10-01'
      || !Array.isArray(data.areas) || data.areas.some((v, i) => typeof v !== 'number'
        || !Number.isFinite(v) || v < 14.98 || v > 239.3692 || i > 0 && v <= data.areas[i - 1])) throw invalid()
  return data
}
