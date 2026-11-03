const API_BASE_URL = (import.meta.env?.VITE_API_BASE_URL || 'http://localhost:8000').replace(/\/+$/, '')
const FIELDS = ['region_code', 'apartment_id', 'as_of_date', 'area', 'floor', 'built_year']
const OUTPUT = ['contract_id', 'mode', 'dataset_id', 'available_from_date', 'input_checks_passed',
  'blocking_reasons', 'warnings', 'missing_reference_months', 'reference_start_inclusive',
  'reference_end_exclusive', 'own_trade_rows', 'minimum_own_rows', 'candidate_price_available',
  'serving_approved', 'serving_block_reasons', 'historical_publication_times_proven']

export class ModelInputError extends Error {
  constructor(message, code) {
    super(message)
    this.name = 'ModelInputError'
    this.code = code
  }
}

export function todaySeoul(now = new Date()) {
  const parts = Object.fromEntries(new Intl.DateTimeFormat('en', { timeZone: 'Asia/Seoul',
    year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(now).map(({ type, value }) => [type, value]))
  return `${parts.year}-${parts.month}-${parts.day}`
}

export function validDay(value) {
  return typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value)
    && Number.isFinite(Date.parse(`${value}T00:00:00Z`))
    && new Date(`${value}T00:00:00Z`).toISOString().slice(0, 10) === value
}

const codes = (value) => Array.isArray(value) && value.every((item) => typeof item === 'string'
  && /^[a-z_]{1,80}$/.test(item)) && new Set(value).size === value.length
const shifted = (day, days) => new Date(Date.parse(`${day}T00:00:00Z`) - days * 86400000).toISOString().slice(0, 10)
const invalid = () => new ModelInputError('입력 검토 결과의 형식을 확인하지 못했습니다. 다시 시도해주세요.', 'invalid_response')

export function validateReviewResponse(result, day) {
  if (!result || Array.isArray(result) || Object.keys(result).length !== OUTPUT.length
      || !OUTPUT.every((key) => Object.hasOwn(result, key))
      || result.contract_id !== 'prepared-model-input-review-v1' || result.mode !== 'input_review_only'
      || !/^[0-9a-f]{32}$/.test(result.dataset_id) || !validDay(result.available_from_date)
      || typeof result.input_checks_passed !== 'boolean' || !codes(result.blocking_reasons)
      || !codes(result.warnings) || !codes(result.serving_block_reasons)
      || !result.serving_block_reasons.includes('new_period_evaluation_pending')
      || !result.serving_block_reasons.includes('candidate_not_integrated')
      || result.candidate_price_available !== false || result.serving_approved !== false
      || result.historical_publication_times_proven !== false || result.minimum_own_rows !== 3
      || result.reference_start_inclusive !== shifted(day, 365) || result.reference_end_exclusive !== shifted(day, 30)
      || !Array.isArray(result.missing_reference_months)
      || result.missing_reference_months.some((month) => typeof month !== 'string' || !/^\d{4}(0[1-9]|1[0-2])$/.test(month))
      || new Set(result.missing_reference_months).size !== result.missing_reference_months.length) throw invalid()
  const reasons = result.blocking_reasons
  const count = result.own_trade_rows
  if (result.input_checks_passed !== (reasons.length === 0)
      || reasons.includes('snapshot_unavailable_on_requested_date') !== (day < result.available_from_date)
      || reasons.includes('reference_months_missing') !== (result.missing_reference_months.length > 0)
      || count !== null && (!Number.isSafeInteger(count) || count < 0)
      || count === null && result.input_checks_passed
      || count === null && reasons.includes('insufficient_own_history')
      || count !== null && (count < 3
        ? reasons.length !== 1 || reasons[0] !== 'insufficient_own_history'
        : !result.input_checks_passed)) throw invalid()
  return result
}

export async function checkModelInputs(input, { signal, timeoutMs = 15000 } = {}) {
  if (signal?.aborted) throw new DOMException('요청이 취소됐습니다.', 'AbortError')
  const today = todaySeoul()
  if (!input || Object.keys(input).length !== FIELDS.length || !FIELDS.every((key) => Object.hasOwn(input, key))
      || input.region_code !== '43113' || typeof input.apartment_id !== 'string' || !/^43113-\d+$/.test(input.apartment_id)
      || input.apartment_id.length > 40 || !validDay(input.as_of_date) || input.as_of_date > today
      || typeof input.area !== 'number' || !Number.isFinite(input.area) || input.area <= 0 || input.area > 1000
      || !Number.isInteger(input.floor) || input.floor < 1 || input.floor > 100
      || !Number.isInteger(input.built_year) || input.built_year < 1900 || input.built_year > Number(today.slice(0, 4))) {
    throw new ModelInputError('단지·조회일·면적·층·건축년도를 확인해주세요.', 'invalid_input')
  }
  const controller = new AbortController()
  const cancel = () => controller.abort()
  signal?.addEventListener('abort', cancel, { once: true })
  let timedOut = false
  const timer = setTimeout(() => { timedOut = true; controller.abort() }, timeoutMs)
  try {
    const response = await fetch(`${API_BASE_URL}/model-inputs/check`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(Object.fromEntries(FIELDS.map((key) => [key, input[key]]))), signal: controller.signal,
    })
    if (!response.ok) {
      const known = {
        422: ['입력 조건과 조회일을 확인해주세요.', 'invalid_input'],
        503: ['현재 입력 검토 자료를 확인할 수 없습니다. 잠시 후 다시 시도해주세요.', 'unavailable'],
      }
      const [message, code] = known[response.status] || ['입력 검토 요청을 처리하지 못했습니다. 다시 시도해주세요.', 'server_error']
      throw new ModelInputError(message, code)
    }
    return validateReviewResponse(await response.json(), input.as_of_date)
  } catch (error) {
    if (signal?.aborted) throw new DOMException('요청이 취소됐습니다.', 'AbortError')
    if (timedOut) throw new ModelInputError('응답 시간이 길어지고 있습니다. 잠시 후 다시 시도해주세요.', 'timeout')
    if (error instanceof ModelInputError) throw error
    if (error instanceof SyntaxError) throw invalid()
    throw new ModelInputError('입력 검토 서버에 연결할 수 없습니다. 다시 시도해주세요.', 'network_error')
  } finally {
    clearTimeout(timer)
    signal?.removeEventListener('abort', cancel)
  }
}
