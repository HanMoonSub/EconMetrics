import test, { afterEach, mock } from 'node:test'
import assert from 'node:assert/strict'
import { checkModelInputs, ModelInputError, todaySeoul, validateReviewResponse } from '../src/api/modelInputs.js'
import { blockingLabel, warningLabel } from '../src/utils/modelInputLabels.js'

afterEach(() => mock.restoreAll())
const day = todaySeoul()
const shift = (days) => new Date(Date.parse(`${day}T00:00:00Z`) - days * 86400000).toISOString().slice(0, 10)
const input = { region_code: '43113', apartment_id: '43113-1', as_of_date: day, area: 84.5, floor: 10, built_year: 2000 }
const pending = { contract_id: 'prepared-model-input-review-v1', mode: 'input_review_only', dataset_id: 'a'.repeat(32),
  available_from_date: shift(-1), input_checks_passed: false,
  blocking_reasons: ['snapshot_unavailable_on_requested_date', 'dataset_selection_pending'], warnings: [],
  missing_reference_months: [], reference_start_inclusive: shift(365), reference_end_exclusive: shift(30),
  own_trade_rows: null, minimum_own_rows: 3, candidate_price_available: false, serving_approved: false,
  serving_block_reasons: ['new_period_evaluation_pending', 'candidate_not_integrated'], historical_publication_times_proven: false }

test('request sends only six input fields and pending data stays unknown rather than zero', async () => {
  mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url, 'http://localhost:8000/model-inputs/check')
    assert.equal(options.method, 'POST')
    assert.equal(options.headers['Content-Type'], 'application/json')
    assert.deepEqual(JSON.parse(options.body), input)
    assert.ok(options.signal instanceof AbortSignal)
    return Response.json(pending)
  })
  assert.equal((await checkModelInputs(input)).own_trade_rows, null)
})

test('known zero and insufficient counts stay distinct from supported input checks', () => {
  for (const count of [0, 1, 2, 3, 10]) {
    const response = { ...pending, available_from_date: day, own_trade_rows: count,
      input_checks_passed: count >= 3, blocking_reasons: count >= 3 ? [] : ['insufficient_own_history'] }
    assert.equal(validateReviewResponse(response, day).own_trade_rows, count)
    assert.equal(response.candidate_price_available, false)
  }
})

test('unexpected prices approvals stale dates and inconsistent counts are rejected', () => {
  for (const result of [null, [], { ...pending, predicted_price: 100 }, { ...pending, candidate_price_available: true },
    { ...pending, serving_approved: true }, { ...pending, own_trade_rows: 0 }, { ...pending, own_trade_rows: '0' },
    { ...pending, input_checks_passed: true }, { ...pending, reference_end_exclusive: shift(29) },
    { ...pending, available_from_date: day, blocking_reasons: ['insufficient_own_history'] },
    { ...pending, historical_publication_times_proven: true }, { ...pending, dataset_id: 'unknown' },
    { ...pending, missing_reference_months: ['202613'] }, { ...pending, missing_reference_months: ['202610'] },
    { ...pending, blocking_reasons: ['dataset_selection_pending'] },
    { ...pending, serving_block_reasons: [] }, { ...pending, warnings: ['private-marker'] }]) {
    assert.throws(() => validateReviewResponse(result, day), (error) => error.code === 'invalid_response')
  }
})

test('extra labels invalid dates boolean values and unknown regions stop before fetch', async () => {
  const fetch = mock.method(globalThis, 'fetch')
  for (const request of [{ ...input, actual_price: 1 }, { ...input, own_trade_rows: 99 },
    { ...input, area: true }, { ...input, area: '84.5' }, { ...input, area: Infinity },
    { ...input, floor: 1.5 }, { ...input, built_year: '2000' }, { ...input, region_code: '43114' },
    { ...input, apartment_id: '../private-marker' }, { ...input, as_of_date: '2026-02-30' },
    { ...input, as_of_date: shift(-1) }]) {
    await assert.rejects(checkModelInputs(request), (error) => error.code === 'invalid_input')
  }
  assert.equal(fetch.mock.callCount(), 0)
})

test('server failures have curated messages without reflecting raw details', async () => {
  for (const [status, code] of [[422, 'invalid_input'], [503, 'unavailable'], [500, 'server_error']]) {
    mock.restoreAll()
    mock.method(globalThis, 'fetch', async () => Response.json({ detail: 'private-marker' }, { status }))
    await assert.rejects(checkModelInputs(input), (error) => error instanceof ModelInputError
      && error.code === code && !error.message.includes('private-marker'))
  }
})

test('timeout and malformed JSON fail without converting missing information to a result', async () => {
  mock.method(globalThis, 'fetch', async () => new Response('not-json'))
  await assert.rejects(checkModelInputs(input), (error) => error.code === 'invalid_response')
  mock.restoreAll()
  mock.method(globalThis, 'fetch', (url, { signal }) => new Promise((resolve, reject) => {
    signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')), { once: true })
  }))
  await assert.rejects(checkModelInputs(input, { timeoutMs: 5 }), (error) => error.code === 'timeout')
})

test('context cancellation and already aborted calls cannot return an old response', async () => {
  mock.method(globalThis, 'fetch', (url, { signal }) => new Promise((resolve, reject) => {
    signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')), { once: true })
  }))
  const controller = new AbortController()
  const request = checkModelInputs(input, { signal: controller.signal })
  controller.abort()
  await assert.rejects(request, (error) => error.name === 'AbortError')
  mock.restoreAll()
  const fetch = mock.method(globalThis, 'fetch')
  await assert.rejects(checkModelInputs(input, { signal: controller.signal }), (error) => error.name === 'AbortError')
  assert.equal(fetch.mock.callCount(), 0)
})

test('network failures can retry and never echo network exception messages', async () => {
  mock.method(globalThis, 'fetch', async () => { throw Error('private-marker') })
  await assert.rejects(checkModelInputs(input), (error) => error.code === 'network_error' && !error.message.includes('private-marker'))
  mock.restoreAll()
  mock.method(globalThis, 'fetch', async () => Response.json(pending))
  assert.equal((await checkModelInputs(input)).input_checks_passed, false)
})

test('Korean labels are curated and unknown reason text is never echoed', () => {
  assert.match(blockingLabel('dataset_selection_pending'), /자료 버전/)
  assert.match(warningLabel('approval_year_unverified_keep_reported_year'), /건축/)
  assert.equal(blockingLabel('private-marker'), '추가 입력 조건 확인이 필요합니다.')
  assert.equal(warningLabel('private-marker'), '추가 자료 검토 사항이 있습니다.')
})

test('today uses the Seoul calendar even around a UTC year boundary', () => {
  assert.equal(todaySeoul(new Date('2025-12-31T15:01:00Z')), '2026-01-01')
  assert.equal(todaySeoul(new Date('2025-12-31T14:59:00Z')), '2025-12-31')
})
