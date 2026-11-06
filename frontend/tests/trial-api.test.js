import test, { afterEach, mock } from 'node:test'
import assert from 'node:assert/strict'
import { getApartmentAreas, getTrialConfigurations, getTrialStatus, predictTrial, searchTrialApartments } from '../src/api/trial.js'

afterEach(() => mock.restoreAll())
const input = { region_code: '43113', apartment_id: '43113-540', area: 84.5, floor: 10, built_year: 2020 }
const context = { service_version: 'spatial-trial-web-20261106-v1', model_version: 'school-bus-residual-20261106-v1',
  mode: 'trial_estimate', as_of_date: '2026-11-06', forecast_start_inclusive: '2026-11-07', forecast_end_inclusive: '2026-12-06',
  data_end_date: '2026-09-30', reference_start_inclusive: '2025-11-06', reference_end_exclusive: '2026-10-01',
  price_unit: '만원', live_price: false, final_evaluation_complete: false,
  accessibility_features_applied: true, accessibility_feature_count: 12,
  facility_snapshot_date: '2026-11-06', distance_measure: 'straight_line' }
const result = { ...context, apartment_id: input.apartment_id, inputs: { area: 84.5, floor: 10, built_year: 2020 },
  predicted_price: 65000, reference_rows: 77 }

test('trial sends only five fields to the versioned model endpoint', async () => {
  mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url, '/api/v1/predictions'); assert.deepEqual(JSON.parse(options.body), input)
    return Response.json(result)
  })
  assert.equal((await predictTrial({ ...input, actual_price: 1, as_of_date: '1900-01-01' }, { context })).predicted_price, 65000)
})
test('old model, inconsistent dates, claims or physical inputs never become prices', async () => {
  for (const changes of [{ mode: 'retrospective_demo' }, { model_version: 'old' }, { live_price: true },
    { final_evaluation_complete: true }, { accessibility_features_applied: false },
    { accessibility_feature_count: 0 }, { facility_snapshot_date: '2026-11-07' },
    { distance_measure: 'walking' }, { model_version: 'reviewed-split-residual-20261103-input-v1' }, { forecast_end_inclusive: '2026-11-07' }, { predicted_price: 0 },
    { reference_rows: 2 }, { inputs: { ...result.inputs, floor: 11 } }, { apartment_id: '43113-1' }]) {
    mock.restoreAll(); mock.method(globalThis, 'fetch', async () => Response.json({ ...result, ...changes }))
    await assert.rejects(predictTrial(input, { context }), (error) => error.code === 'invalid_response')
  }
})
test('model status exposes current context and actual bounds without a hardcoded screen date', async () => {
  mock.method(globalThis, 'fetch', async () => Response.json({ ...context, available: true, region_code: '43113',
    minimum_reference_rows: 3, feature_bounds: { area: { min: 14.98, max: 239.3692 }, floor: { min: 1, max: 49 },
      built_year: { min: 1981, max: 2025 } } }))
  assert.equal((await getTrialStatus()).as_of_date, '2026-11-06')
})
test('a response from a different current day requires refreshing context', async () => {
  mock.method(globalThis, 'fetch', async () => Response.json({ ...result, as_of_date: '2026-11-07',
    forecast_start_inclusive: '2026-11-08', forecast_end_inclusive: '2026-12-07', reference_start_inclusive: '2025-11-07' }))
  await assert.rejects(predictTrial(input, { context }), (error) => error.code === 'stale_context')
})
test('curated rejection messages never reflect raw server text or fallback amounts', async () => {
  mock.method(globalThis, 'fetch', async () => Response.json({ detail: { code: 'insufficient_own_history', message: 'private-marker' } }, { status: 409 }))
  await assert.rejects(predictTrial(input), (error) => error.code === 'unsupported' && !error.message.includes('private-marker'))
})
test('missing school and bus coverage explains that another apartment is needed without a fallback price', async () => {
  mock.method(globalThis, 'fetch', async () => Response.json({ detail: {
    code: 'spatial_features_unavailable', message: 'private-marker' } }, { status: 409 }))
  await assert.rejects(predictTrial(input), (error) => error.code === 'unsupported'
    && error.message.includes('학교·버스 접근성') && !error.message.includes('private-marker'))
})
test('search uses v1 pagination and validates the selected identity', async () => {
  mock.method(globalThis, 'fetch', async (url) => {
    assert.equal(new URL(url, 'http://localhost').pathname, '/api/v1/apartments')
    return Response.json({ region_code: '43113', catalog_version: '20261102-reviewed', total: 1, limit: 20, offset: 0,
      items: [{ apartment_id: '43113-540', name: '가경자이', display_name: '가경자이', dong_name: '가경동',
        built_year: 2020, identity_review_status: 'not_individually_reviewed' }] })
  })
  assert.equal((await searchTrialApartments('가경자이')).items[0].built_year, 2020)
})
test('pre-cancelled calls do not fetch stale data', async () => {
  const controller = new AbortController(); controller.abort()
  const fetch = mock.method(globalThis, 'fetch')
  await assert.rejects(predictTrial(input, { signal: controller.signal }), (error) => error.name === 'AbortError')
  assert.equal(fetch.mock.callCount(), 0)
})

const apartment = { apartment_id: '43113-540', built_year: 2020 }
const selectionContext = { ...context, feature_bounds: { area: { min: 14.98, max: 239.3692 },
  floor: { min: 1, max: 49 } } }
const configurations = { configuration_version: 'observed-configurations-v1', region_code: '43113',
  ...apartment, as_of_date: context.as_of_date, source: 'selected_reference_trades', complete_inventory: false,
  reference_start_inclusive: context.reference_start_inclusive, reference_end_exclusive: context.reference_end_exclusive,
  areas: [{ area: 75.7676, floors: [1, 5] }, { area: 84.839, floors: [2, 10] }] }

test('configuration lookup preserves decimal areas and per-area floor gaps, including empty inventories', async () => {
  mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url, '/api/v1/apartments/43113-540/configurations')
    assert.equal(options.body, undefined)
    return Response.json(configurations)
  })
  assert.deepEqual((await getTrialConfigurations(apartment, { context: selectionContext })).areas, configurations.areas)
  mock.restoreAll(); mock.method(globalThis, 'fetch', async () => Response.json({ ...configurations, areas: [] }))
  assert.deepEqual((await getTrialConfigurations(apartment, { context: selectionContext })).areas, [])
})

test('wrong apartment, year, provenance, dates, malformed or duplicated options cannot be selected', async () => {
  for (const changes of [{ apartment_id: '43113-1' }, { built_year: 2019 }, { complete_inventory: true },
    { source: 'invented' }, { as_of_date: '2026-02-30' }, { areas: [{ area: 0, floors: [1] }] },
    { areas: [{ area: 84.839, floors: [10, 10] }] }, { areas: [{ area: 84.839, floors: [10.5] }] },
    { areas: [{ area: 84.839, floors: [] }] }, { areas: [{ area: 84.839, floors: [50] }] },
    { areas: [{ area: 84.839, floors: [10] }, { area: 75.7676, floors: [5] }] }]) {
    mock.restoreAll(); mock.method(globalThis, 'fetch', async () => Response.json({ ...configurations, ...changes }))
    await assert.rejects(getTrialConfigurations(apartment, { context: selectionContext }), (error) => error.code === 'invalid_response')
  }
})

test('changed configuration day requires refreshing model context; cancelled lookup never fetches', async () => {
  mock.method(globalThis, 'fetch', async () => Response.json({ ...configurations,
    as_of_date: '2026-11-07', reference_start_inclusive: '2025-11-07' }))
  await assert.rejects(getTrialConfigurations(apartment, { context: selectionContext }), (error) => error.code === 'stale_context')
  mock.restoreAll()
  const controller = new AbortController(); controller.abort()
  const fetch = mock.method(globalThis, 'fetch')
  await assert.rejects(getTrialConfigurations(apartment, { signal: controller.signal }), (error) => error.name === 'AbortError')
  assert.equal(fetch.mock.callCount(), 0)
})

test('unobserved configuration error asks for a new selection without reflecting server content', async () => {
  mock.method(globalThis, 'fetch', async () => Response.json({ detail: {
    code: 'unobserved_configuration', message: 'private-marker' } }, { status: 409 }))
  await assert.rejects(predictTrial(input), (error) => error.message.includes('전용면적과 층수') && !error.message.includes('private-marker'))
})

const areaInventory = { apartment_id: '43113-540', region_code: '43113', areas: [75.7676, 84.839],
  source: 'reviewed_trade_observations', source_start_inclusive: '2024-01-01', source_end_exclusive: '2026-10-01',
  complete_type_inventory: false }
test('areas load only for the chosen apartment and preserve exact observed values', async () => {
  mock.method(globalThis, 'fetch', async (url) => {
    assert.equal(url, '/api/v1/apartments/43113-540/areas')
    return Response.json(areaInventory)
  })
  assert.deepEqual((await getApartmentAreas('43113-540')).areas, [75.7676, 84.839])
})
test('empty legacy area inventories remain empty without invented types', async () => {
  mock.method(globalThis, 'fetch', async () => Response.json({ ...areaInventory, areas: [] }))
  assert.deepEqual((await getApartmentAreas('43113-540')).areas, [])
})
test('wrong apartments rounded duplicates unordered values or unproven completeness fail validation', async () => {
  for (const change of [{ apartment_id: '43113-1' }, { areas: [80, 80] }, { areas: [85, 75] },
    { areas: [0] }, { areas: ['84.839'] }, { complete_type_inventory: true }, { source_end_exclusive: '2026-12-01' }]) {
    mock.restoreAll(); mock.method(globalThis, 'fetch', async () => Response.json({ ...areaInventory, ...change }))
    await assert.rejects(getApartmentAreas('43113-540'), (error) => error.code === 'invalid_response')
  }
})
test('invalid IDs and cancelled area requests never contact the server', async () => {
  const fetch = mock.method(globalThis, 'fetch')
  await assert.rejects(getApartmentAreas('../other'), (error) => error.code === 'invalid_input')
  const controller = new AbortController(); controller.abort()
  await assert.rejects(getApartmentAreas('43113-540', { signal: controller.signal }), (error) => error.name === 'AbortError')
  assert.equal(fetch.mock.callCount(), 0)
})
