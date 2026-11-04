import test, { afterEach, mock } from 'node:test'
import assert from 'node:assert/strict'
import { ApartmentError, getHistorySupport, searchApartments } from '../src/api/apartments.js'

afterEach(() => mock.restoreAll())
const item = { apartment_id: '43113-1', name: '합성아파트', dong_name: '합성동', dong_code: '4311312345',
  built_year: 2000, selection_status: 'selectable', display_name: '합성아파트', identity_review_status: 'not_individually_reviewed' }
const listing = { region_code: '43113', catalog_version: '20261102-reviewed', source_snapshot_date: '2026-10-31',
  inventory_end_exclusive: '2026-07-01', physical_complex_identity_verified: false,
  experimental_price_available: false, total: 1, limit: 20, offset: 0, items: [item] }
const support = { apartment_id: '43113-1', region_code: '43113', as_of_date: '2026-06-30', catalog_version: '20261102-reviewed',
  mode: 'historical_reference_only', source_snapshot_date: '2026-10-31', reference_start_inclusive: '2025-06-30',
  reference_end_exclusive: '2026-05-31', reference_pool_end_exclusive: '2026-04-01', own_trade_rows: 0,
  history_status: 'no_recent_history', same_complex_minimum_met: false,
  historical_reporting_availability_verified: false, experimental_price_available: false, serving_approved: false }

test('search safely encodes Korean input and pagination without sending a price payload', async () => {
  mock.method(globalThis, 'fetch', async (url, options) => {
    const parsed = new URL(url, 'http://localhost')
    assert.equal(parsed.pathname, '/apartments')
    assert.equal(parsed.searchParams.get('q'), '합성동 & 단지')
    assert.equal(parsed.searchParams.get('limit'), '20')
    assert.equal(parsed.searchParams.get('offset'), '20')
    assert.equal(options.body, undefined)
    return Response.json({ ...listing, offset: 20, total: 21 })
  })
  assert.equal((await searchApartments('  합성동 & 단지  ', { offset: 20 })).items.length, 1)
})

test('empty search results are valid and different from failed inventory lookup', async () => {
  mock.method(globalThis, 'fetch', async () => Response.json({ ...listing, total: 0, items: [] }))
  assert.deepEqual((await searchApartments('없는단지')).items, [])
})

test('held duplicate or malformed inventory rows are not selectable', async () => {
  for (const result of [null, [], { ...listing, items: [item, item], total: 2 },
    { ...listing, items: [{ ...item, selection_status: 'review_required' }] },
    { ...listing, region_code: 'different-region' }, { ...listing, experimental_price_available: true },
    { ...listing, items: [{ ...item, display_name: '' }] },
    { ...listing, items: [{ ...item, identity_review_status: 'invented_status' }] },
    { ...listing, total: 0 }, { ...listing, items: [] }, { ...listing, catalog_version: 'unknown' }]) {
    mock.restoreAll()
    mock.method(globalThis, 'fetch', async () => Response.json(result))
    await assert.rejects(searchApartments(), (error) => error.code === 'invalid_response')
  }
})

test('zero one two and supported counts are successful responses without prices', async () => {
  for (const count of [0, 1, 2, 3, 100]) {
    mock.restoreAll()
    mock.method(globalThis, 'fetch', async (url) => {
      assert.equal(new URL(url, 'http://localhost').searchParams.get('as_of_date'), '2026-06-30')
      return Response.json({ ...support, own_trade_rows: count, same_complex_minimum_met: count >= 3,
        history_status: count >= 3 ? 'history_available' : count === 0 ? 'no_recent_history' : 'limited_history' })
    })
    const result = await getHistorySupport('43113-1', '2026-06-30')
    assert.equal(result.own_trade_rows, count)
    assert.equal(Object.hasOwn(result, 'predicted_price'), false)
  }
})

test('mismatched dates identity counts support status and unexpected prices are rejected', async () => {
  for (const result of [{ ...support, apartment_id: '43113-2' }, { ...support, as_of_date: '2026-06-29' },
    { ...support, reference_pool_end_exclusive: '2026-07-01' }, { ...support, reference_end_exclusive: '2026-06-01' },
    { ...support, own_trade_rows: -1 }, { ...support, own_trade_rows: '0' }, { ...support, own_trade_rows: 1.2 },
    { ...support, history_status: 'history_available' }, { ...support, serving_approved: true },
    { ...support, predicted_price: 10000 }]) {
    mock.restoreAll()
    mock.method(globalThis, 'fetch', async () => Response.json(result))
    await assert.rejects(getHistorySupport('43113-1', '2026-06-30'), (error) => error.code === 'invalid_response')
  }
})

test('invalid or future dates and identifiers stop before contacting the server', async () => {
  const fetch = mock.method(globalThis, 'fetch')
  for (const day of ['', '2026-05-99', '2026-06-31', '2026-07-01', '2026-11-02', '2026-04-30']) {
    await assert.rejects(getHistorySupport('43113-1', day), (error) => error.code === 'invalid_input')
  }
  await assert.rejects(getHistorySupport('../private-marker', '2026-06-30'), (error) => error.code === 'invalid_input')
  await assert.rejects(searchApartments('x'.repeat(81)), (error) => error.code === 'invalid_input')
  assert.equal(fetch.mock.callCount(), 0)
})

test('404 409 422 503 and network failure never become zero history or expose server text', async () => {
  for (const [status, code] of [[404, 'not_found'], [409, 'review_required'], [422, 'invalid_input'], [503, 'unavailable'], [500, 'server_error']]) {
    mock.restoreAll()
    mock.method(globalThis, 'fetch', async () => Response.json({ detail: 'private-marker' }, { status }))
    await assert.rejects(getHistorySupport('43113-1', '2026-06-30'), (error) => {
      assert.ok(error instanceof ApartmentError)
      assert.equal(error.code, code)
      assert.ok(!error.message.includes('private-marker'))
      return true
    })
  }
  mock.restoreAll()
  mock.method(globalThis, 'fetch', async () => { throw Error('private-marker') })
  await assert.rejects(searchApartments(), (error) => error.code === 'network_error' && !error.message.includes('private-marker'))
})

test('malformed JSON and a timed out request fail and can retry normally', async () => {
  mock.method(globalThis, 'fetch', async () => new Response('not-json'))
  await assert.rejects(searchApartments(), (error) => error.code === 'invalid_response')
  mock.restoreAll()
  mock.method(globalThis, 'fetch', (url, { signal }) => new Promise((resolve, reject) => {
    signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')), { once: true })
  }))
  await assert.rejects(searchApartments('', { timeoutMs: 5 }), (error) => error.code === 'timeout')
  mock.restoreAll()
  mock.method(globalThis, 'fetch', async () => Response.json(listing))
  assert.equal((await searchApartments()).total, 1)
})

test('changed selection cancellation and already aborted requests cannot supply old results', async () => {
  mock.method(globalThis, 'fetch', (url, { signal }) => new Promise((resolve, reject) => {
    signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')), { once: true })
  }))
  const controller = new AbortController()
  const request = getHistorySupport('43113-1', '2026-06-30', { signal: controller.signal })
  controller.abort()
  await assert.rejects(request, (error) => error.name === 'AbortError')
  mock.restoreAll()
  const fetch = mock.method(globalThis, 'fetch')
  await assert.rejects(searchApartments('', { signal: controller.signal }), (error) => error.name === 'AbortError')
  assert.equal(fetch.mock.callCount(), 0)
})
