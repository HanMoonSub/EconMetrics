import { API_BASE_URL } from './base.js'
import { PredictionError } from './predict.js'

const MODEL = 'reviewed-split-residual-20261103-input-v1'
const VERSION = 'september-web-demo-20261104-v1'
const BASIS = '2026-09-30'
const invalid = () => new PredictionError('계산 결과를 확인하지 못했습니다. 다시 시도해주세요.', 'invalid_response')

async function request(path, payload, signal) {
  if (signal?.aborted) throw new DOMException('취소', 'AbortError')
  const controller = new AbortController()
  const abort = () => controller.abort()
  signal?.addEventListener('abort', abort, { once: true })
  const timer = setTimeout(abort, 15000)
  try {
    const response = await fetch(`${API_BASE_URL}${path}`, {
      ...(payload ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) } : {}),
      signal: controller.signal,
    })
    if (!response.ok) {
      if (response.status === 409) {
        const body = await response.json()
        const messages = {
          insufficient_own_history: '이 단지는 비교할 거래 기록이 부족합니다. 다른 단지를 선택하세요.',
          reported_year_mismatch: '건축연도를 선택한 단지의 연도와 맞춰주세요.',
          outside_supported_range: '입력값이 지원 범위를 벗어났습니다.',
          identity_review_required: '단지 정보를 확인할 수 없습니다. 다른 단지를 선택하세요.',
        }
        throw new PredictionError(messages[body?.detail?.code] || '입력한 단지 정보를 확인해주세요.', 'unsupported')
      }
      throw new PredictionError(response.status === 422 ? '입력값과 허용 범위를 확인해주세요.'
        : '시연 모델에 연결하지 못했습니다. 서버 상태를 확인해주세요.', response.status === 422 ? 'invalid_input' : 'unavailable')
    }
    return await response.json()
  } catch (error) {
    if (signal?.aborted) throw new DOMException('취소', 'AbortError')
    if (error instanceof PredictionError) throw error
    throw new PredictionError('서버 응답을 확인하지 못했습니다. 다시 시도해주세요.', 'network_error')
  } finally {
    clearTimeout(timer); signal?.removeEventListener('abort', abort)
  }
}

export async function getDemoStatus({ signal } = {}) {
  const data = await request('/demo/status', null, signal)
  if (data?.available !== true || data.mode !== 'retrospective_demo' || data.basis_date !== BASIS
      || data.model_version !== MODEL || data.demo_version !== VERSION || data.price_unit !== '만원'
      || data.live_price !== false || data.final_evaluation_complete !== false
      || !['area', 'floor', 'built_year'].every((key) => {
        const bounds = data.feature_bounds?.[key]
        return Number.isFinite(bounds?.min) && Number.isFinite(bounds?.max) && bounds.min <= bounds.max
      })) throw invalid()
  return data
}

export async function predictDemo(input, { signal } = {}) {
  const body = Object.fromEntries(['region_code', 'apartment_id', 'area', 'floor', 'built_year'].map((key) => [key, input[key]]))
  const data = await request('/demo/predict', body, signal)
  if (!Number.isFinite(data?.predicted_price) || data.predicted_price <= 0
      || !Number.isSafeInteger(Math.round(data.predicted_price * 10000))
      || data.apartment_id !== input.apartment_id || data.mode !== 'retrospective_demo'
      || data.basis_date !== BASIS || data.model_version !== MODEL || data.demo_version !== VERSION
      || data.price_unit !== '만원' || data.live_price !== false || data.final_evaluation_complete !== false
      || !Number.isSafeInteger(data.reference_rows) || data.reference_rows < 3) throw invalid()
  return data
}
