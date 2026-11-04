import test, { afterEach, mock } from 'node:test'
import assert from 'node:assert/strict'
import { getDemoStatus, predictDemo } from '../src/api/demo.js'

afterEach(() => mock.restoreAll())
const input = { region_code: '43113', apartment_id: '43113-1', area: 80, floor: 10, built_year: 2000 }
const response = { predicted_price: 12345, price_unit: '만원', apartment_id: '43113-1',
  basis_date: '2026-09-30', mode: 'retrospective_demo', model_version: 'reviewed-split-residual-20261103-input-v1',
  demo_version: 'september-web-demo-20261104-v1', reference_rows: 3, live_price: false, final_evaluation_complete: false }

test('demo sends only five physical inputs to the same-origin new model endpoint', async () => {
  mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url, '/demo/predict'); assert.deepEqual(JSON.parse(options.body), input)
    return Response.json(response)
  })
  assert.equal((await predictDemo({ ...input, actual_price: 999 })).predicted_price, 12345)
})
test('old model, live claims, wrong dates and missing support cannot become displayed demo results', async () => {
  for (const changed of [{ model_version: 'old-model' }, { live_price: true }, { basis_date: '2026-11-04' },
    { reference_rows: 2 }, { predicted_price: 0 }, { apartment_id: '43113-2' }]) {
    mock.restoreAll(); mock.method(globalThis, 'fetch', async () => Response.json({ ...response, ...changed }))
    await assert.rejects(predictDemo(input), (error) => error.code === 'invalid_response')
  }
})
test('status requires the saved candidate and valid physical input bounds', async () => {
  const status = { ...response, available: true, feature_bounds: { area: { min: 1, max: 200 },
    floor: { min: 1, max: 49 }, built_year: { min: 1981, max: 2025 } } }
  mock.method(globalThis, 'fetch', async () => Response.json(status))
  assert.equal((await getDemoStatus()).basis_date, '2026-09-30')
})
test('unsupported requests fail without fallback prices or reflected server text', async () => {
  mock.method(globalThis, 'fetch', async () => Response.json({ detail: {
    code: 'insufficient_own_history', message: 'private-marker' } }, { status: 409 }))
  await assert.rejects(predictDemo(input), (error) => error.code === 'unsupported' && !error.message.includes('private-marker'))
})
test('cancelled requests cannot supply stale prices', async () => {
  const controller = new AbortController(); controller.abort()
  const fetch = mock.method(globalThis, 'fetch')
  await assert.rejects(predictDemo(input, { signal: controller.signal }), (error) => error.name === 'AbortError')
  assert.equal(fetch.mock.callCount(), 0)
})
