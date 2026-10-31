const API_BASE_URL = (
  import.meta.env?.VITE_API_BASE_URL || 'http://localhost:8000'
).replace(/\/+$/, '')

export class PredictionError extends Error {
  constructor(message, code) {
    super(message)
    this.name = 'PredictionError'
    this.code = code
  }
}

// Input: area (㎡), floor, built_year. Output: predicted_price (만원).
export async function predictPrice({ area, floor, built_year }, { signal, timeoutMs = 15000 } = {}) {
  if (signal?.aborted) throw new DOMException('요청이 취소됐습니다.', 'AbortError')
  const controller = new AbortController()
  const cancel = () => controller.abort()
  signal?.addEventListener('abort', cancel, { once: true })
  let timedOut = false
  const timer = setTimeout(() => {
    timedOut = true
    controller.abort()
  }, timeoutMs)

  try {
    const response = await fetch(`${API_BASE_URL}/predict`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ area, floor, built_year }),
      signal: controller.signal,
    })
    if (!response.ok) {
      if (response.status === 422) {
        throw new PredictionError('입력값과 허용 범위를 확인한 뒤 다시 시도해주세요.', 'invalid_input')
      }
      if (response.status === 503) {
        throw new PredictionError('현재 예측 모델을 사용할 수 없습니다. 잠시 후 다시 시도해주세요.', 'unavailable')
      }
      throw new PredictionError('예측 요청을 처리하지 못했습니다. 다시 시도해주세요.', 'server_error')
    }
    const result = await response.json()
    const price = result?.predicted_price
    if (!result || Array.isArray(result) || !Number.isFinite(price) || price <= 0
        || !Number.isSafeInteger(Math.round(price * 10000))) {
      throw new PredictionError('예측 결과의 형식을 확인하지 못했습니다. 다시 시도해주세요.', 'invalid_response')
    }
    return result
  } catch (error) {
    if (signal?.aborted) throw new DOMException('요청이 취소됐습니다.', 'AbortError')
    if (timedOut) {
      throw new PredictionError('응답 시간이 길어지고 있습니다. 잠시 후 다시 시도해주세요.', 'timeout')
    }
    if (error instanceof PredictionError) throw error
    if (error instanceof SyntaxError) {
      throw new PredictionError('예측 결과의 형식을 확인하지 못했습니다. 다시 시도해주세요.', 'invalid_response')
    }
    throw new PredictionError('예측 서버에 연결할 수 없습니다. 잠시 후 다시 시도해주세요.', 'network_error')
  } finally {
    clearTimeout(timer)
    signal?.removeEventListener('abort', cancel)
  }
}
