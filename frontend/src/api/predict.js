const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000'
).replace(/\/+$/, '')

// 예측 API 구현 후 화면의 이벤트에서 호출하세요. 빈 화면에서는 요청하지 않습니다.
// 입력: area(㎡), floor(층), built_year(건축년도)
// 응답: { predicted_price: number } — 만원 단위
export async function predictPrice({ area, floor, built_year }, { signal } = {}) {
  const response = await fetch(`${API_BASE_URL}/predict`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ area, floor, built_year }),
    signal,
  })

  if (!response.ok) {
    throw new Error(`가격 예측 요청에 실패했습니다. (${response.status})`)
  }

  const result = await response.json()
  if (!Number.isFinite(result.predicted_price)) {
    throw new Error('예측 가격 응답 형식을 확인해주세요.')
  }

  return result
}
