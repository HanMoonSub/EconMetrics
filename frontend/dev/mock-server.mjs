// Explicit opt-in fixtures for the redesign developer; never used by run_demo.sh.
import { createServer } from 'node:http'
import { readFileSync } from 'node:fs'

const fixtures = JSON.parse(readFileSync(new URL('../../docs/redesign_handoff/examples.json', import.meta.url), 'utf8'))
const port = Number(process.env.MOCK_API_PORT || 8000)
if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error('MOCK_API_PORT 범위를 확인하세요.')
const send = (res, status, value) => {
  res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8' })
  res.end(JSON.stringify(value))
}
const error = (res, status, code, message) => send(res, status, { detail: { code, message } })
const server = createServer(async (req, res) => {
  const url = new URL(req.url, 'http://127.0.0.1:8000')
  if (req.method === 'GET' && url.pathname === '/api/v1/model') return send(res, 200, fixtures.model)
  if (req.method === 'GET' && url.pathname === '/api/v1/apartments') {
    const q = (url.searchParams.get('q') || '').trim()
    const limit = Number(url.searchParams.get('limit') || 20), offset = Number(url.searchParams.get('offset') || 0)
    if (!Number.isInteger(limit) || limit < 1 || limit > 100 || !Number.isInteger(offset) || offset < 0)
      return error(res, 422, 'invalid_input', '검색 조건을 확인해주세요.')
    const items = fixtures.apartments.items.filter((v) => `${v.name} ${v.display_name} ${v.dong_name}`.includes(q))
    return send(res, 200, { ...fixtures.apartments, items: items.slice(offset, offset + limit), total: items.length, limit, offset })
  }
  const areaPath = url.pathname.match(/^\/api\/v1\/apartments\/(43113-\d+)\/areas$/)
  if (req.method === 'GET' && areaPath) {
    if (areaPath[1] !== fixtures.area_options.apartment_id)
      return error(res, 404, 'apartment_not_found', '등록된 단지를 찾을 수 없습니다.')
    return send(res, 200, fixtures.area_options)
  }
  const configurationPath = url.pathname.match(/^\/api\/v1\/apartments\/(43113-\d+)\/configurations$/)
  if (req.method === 'GET' && configurationPath) {
    if (configurationPath[1] !== fixtures.configurations.apartment_id)
      return error(res, 409, 'identity_review_required', '예제에 포함된 단지를 선택하세요.')
    return send(res, 200, fixtures.configurations)
  }
  if (req.method === 'POST' && url.pathname === '/api/v1/predictions') {
    let raw = ''
    for await (const chunk of req) {
      raw += chunk
      if (raw.length > 4096) return error(res, 413, 'too_large', '요청이 너무 큽니다.')
    }
    let body
    try { body = JSON.parse(raw) } catch { return error(res, 422, 'invalid_input', 'JSON을 확인해주세요.') }
    const fields = ['region_code', 'apartment_id', 'area', 'floor', 'built_year']
    if (!body || typeof body !== 'object' || Object.keys(body).length !== 5 || !fields.every((k) => Object.hasOwn(body, k))
        || body.region_code !== '43113' || !Number.isFinite(body.area) || !Number.isInteger(body.floor) || !Number.isInteger(body.built_year))
      return error(res, 422, 'invalid_input', '입력 형식을 확인해주세요.')
    if (body.apartment_id !== fixtures.request.apartment_id)
      return error(res, 409, 'identity_review_required', '예제에 포함된 단지를 선택하세요.')
    if (body.built_year !== fixtures.request.built_year)
      return error(res, 409, 'reported_year_mismatch', '건축연도를 확인해주세요.')
    if (['area', 'floor', 'built_year'].some((k) => body[k] < fixtures.model.feature_bounds[k].min || body[k] > fixtures.model.feature_bounds[k].max))
      return error(res, 409, 'outside_supported_range', '입력 범위를 확인해주세요.')
    if (!fixtures.configurations.areas.some((item) => item.area === body.area && item.floors.includes(body.floor)))
      return error(res, 409, 'unobserved_configuration', '확인된 전용면적과 층수를 선택하세요.')
    // Fixed response for layout work. This is NOT a locally loaded model.
    return send(res, 200, { ...fixtures.response, inputs: { area: body.area, floor: body.floor, built_year: body.built_year } })
  }
  return error(res, 404, 'not_found', '지원하지 않는 예제 경로입니다.')
})
server.listen(port, '127.0.0.1', () => process.stdout.write(`리디자인용 고정 예제 API: http://127.0.0.1:${port} (실제 모델 계산 아님)\n`))
