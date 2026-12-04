import test, { afterEach, mock } from 'node:test'
import assert from 'node:assert/strict'
import { getEnsembleConfigurations, predictEnsemble, searchEnsembleApartments } from '../src/api/ensemble.js'

afterEach(() => mock.restoreAll())
const context = { service_version: 'ensemble-web-20261112-v1', model_version: 'cheongju-public-20261112-v1',
  as_of_date: '2026-11-12', reference_end_exclusive: '2026-10-01', data_end_date: '2026-09-30',
  price_unit: '만원', adoption_status: 'pending_provisional_evaluation', final_evaluation_complete: false }
const input = { apartment_id: '43111-1', area: 84.5, floor: 7 }
const result = { ...context, ...input, region_code: '43111', built_year: 2010, predicted_price: 30000,
  calculation_path: 'ensemble_mean', reference_rows_365d: 12,
  components: { rf_ratio_newf: 29900, gb_log_typeanchor: 30100 },
  comparison: { baseline_rf: 29800, naive_complex_median: 29000 },
  price_ranges: [{ level: '80', low: 27700, high: 32600, september_coverage: 0.75 }] }

test('sends only apartment, area and floor', async () => {
  mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url, '/api/v1/ensemble/predictions')
    assert.deepEqual(JSON.parse(options.body), input)
    return Response.json(result)
  })
  assert.equal((await predictEnsemble({ ...input, built_year: 2010, price: 1 })).predicted_price, 30000)
})

test('wrong model, mismatched inputs or inconsistent ranges never become prices', async () => {
  for (const changes of [{ model_version: 'old' }, { final_evaluation_complete: true }, { floor: 8 },
    { predicted_price: 0 }, { reference_rows_365d: 2 },
    { price_ranges: [{ level: '80', low: 31000, high: 32000, september_coverage: 0.75 }] }]) {
    mock.restoreAll(); mock.method(globalThis, 'fetch', async () => Response.json({ ...result, ...changes }))
    await assert.rejects(predictEnsemble(input), (error) => error.code === 'invalid_response')
  }
})

test('future ranges default to empty and must contain today\'s price', async () => {
  mock.method(globalThis, 'fetch', async () => Response.json(result))
  assert.deepEqual((await predictEnsemble(input)).future_ranges, [])
  const good = { horizon_months: 12, point: 30000, point_mape: 0.1145, point_within10: 0.554, low: 23000, high: 38000, backtest_coverage: 0.83, worst_year_coverage: 0.48, worst_year: 2010 }
  mock.restoreAll(); mock.method(globalThis, 'fetch', async () => Response.json({ ...result, future_ranges: [good] }))
  assert.deepEqual((await predictEnsemble(input)).future_ranges, [good])
  const signal = { direction: 'up', change: 0.08, drivers: [{ label: '충북 착공', detail: '41%', effect: 0.04 }],
    flat_mape: 0.16, years_better: 3, years: 6 }
  mock.restoreAll(); mock.method(globalThis, 'fetch', async () => Response.json({ ...result, future_ranges: [{ ...good, signal }] }))
  assert.equal((await predictEnsemble(input)).future_ranges[0].signal.direction, 'up')
  for (const bad of [{ signal: { ...signal, direction: 'sideways' } }, { signal: { ...signal, change: 3 } }, { low: 31000 }, { point: 40000 }, { point_mape: 11.45 }, { horizon_months: 24 }, { backtest_coverage: 83 }, { worst_year: undefined }]) {
    mock.restoreAll(); mock.method(globalThis, 'fetch', async () => Response.json({ ...result, future_ranges: [{ ...good, ...bad }] }))
    await assert.rejects(predictEnsemble(input), (error) => error.code === 'invalid_response')
  }
})

test('history shortage maps to a clear message', async () => {
  mock.method(globalThis, 'fetch', async () => Response.json({ detail: { code: 'insufficient_own_history' } }, { status: 409 }))
  await assert.rejects(predictEnsemble(input), (error) => error.code === 'unsupported' && /3건 미만/.test(error.message))
})

test('search accepts all four districts and rejects other regions', async () => {
  const item = { apartment_id: '43114-2', region_code: '43114', district_name: '청원구', name: '나래', display_name: '나래',
    dong_name: '율량동', built_year: 2010, recent_trades: 4, prediction_available: true }
  mock.method(globalThis, 'fetch', async () => Response.json({ catalog_version: 'c', total: 1, limit: 20, offset: 0, items: [item] }))
  assert.equal((await searchEnsembleApartments('청원')).items[0].district_name, '청원구')
  mock.restoreAll()
  mock.method(globalThis, 'fetch', async () => Response.json({ catalog_version: 'c', total: 1, limit: 20, offset: 0,
    items: [{ ...item, apartment_id: '11110-2' }] }))
  await assert.rejects(searchEnsembleApartments(''), (error) => error.code === 'invalid_response')
})

test('configurations must be sorted with floors', async () => {
  mock.method(globalThis, 'fetch', async () => Response.json({ apartment_id: '43111-1', as_of_date: '2026-11-12',
    complete_inventory: false, areas: [{ area: 59.9, floors: [1, 3] }, { area: 84.5, floors: [7] }] }))
  assert.equal((await getEnsembleConfigurations('43111-1')).areas.length, 2)
  mock.restoreAll()
  mock.method(globalThis, 'fetch', async () => Response.json({ apartment_id: '43111-1', as_of_date: '2026-11-12',
    complete_inventory: false, areas: [{ area: 84.5, floors: [7] }, { area: 59.9, floors: [1] }] }))
  await assert.rejects(getEnsembleConfigurations('43111-1'), (error) => error.code === 'invalid_response')
})
