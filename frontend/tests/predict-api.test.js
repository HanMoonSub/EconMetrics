import test, { afterEach, mock } from 'node:test'
import assert from 'node:assert/strict'
import { predictPrice, PredictionError } from '../src/api/predict.js'
afterEach(() => mock.restoreAll())
const input = { area: 84.5, floor: 10, built_year: 2015 }

test('request uses POST JSON with exactly the three model inputs', async () => {
  mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url, 'http://localhost:8000/predict')
    assert.equal(options.method, 'POST')
    assert.equal(options.headers['Content-Type'], 'application/json')
    assert.deepEqual(JSON.parse(options.body), input)
    assert.ok(options.signal instanceof AbortSignal)
    return Response.json({ predicted_price: 49871.77757030839 })
  })
  assert.deepEqual(await predictPrice(input), { predicted_price: 49871.77757030839 })
})
test('HTTP errors have curated messages and never repeat server details', async () => {
  for (const [status, code] of [[422, 'invalid_input'], [503, 'unavailable'], [500, 'server_error']]) {
    mock.restoreAll()
    mock.method(globalThis, 'fetch', async () => Response.json({ detail: 'synthetic-private-marker' }, { status }))
    await assert.rejects(predictPrice(input), (error) => {
      assert.ok(error instanceof PredictionError)
      assert.equal(error.code, code)
      assert.ok(!error.message.includes('synthetic-private-marker'))
      return true
    })
  }
})
test('malformed or non-positive success responses do not become displayed prices', async () => {
  for (const result of [null, [], {}, { predicted_price: '100' }, { predicted_price: 0 },
    { predicted_price: -1 }, { predicted_price: Number.MAX_VALUE }]) {
    mock.restoreAll()
    mock.method(globalThis, 'fetch', async () => Response.json(result))
    await assert.rejects(predictPrice(input), (error) => error.code === 'invalid_response')
  }
  mock.restoreAll()
  mock.method(globalThis, 'fetch', async () => new Response('not-json'))
  await assert.rejects(predictPrice(input), (error) => error.code === 'invalid_response')
})
test('network failures do not create fallback predictions or expose exception text', async () => {
  mock.method(globalThis, 'fetch', async () => { throw new TypeError('synthetic-private-marker') })
  await assert.rejects(predictPrice(input), (error) =>
    error.code === 'network_error' && !error.message.includes('synthetic-private-marker'))
})
test('request timeout aborts the fetch and permits a later retry', async () => {
  mock.method(globalThis, 'fetch', (url, { signal }) => new Promise((resolve, reject) => {
    signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')), { once: true })
  }))
  await assert.rejects(predictPrice(input, { timeoutMs: 5 }), (error) => error.code === 'timeout')
  mock.restoreAll()
  mock.method(globalThis, 'fetch', async () => Response.json({ predicted_price: 2500 }))
  assert.equal((await predictPrice(input)).predicted_price, 2500)
})
test('input edits or unmount cancellation abort the current request', async () => {
  mock.method(globalThis, 'fetch', (url, { signal }) => new Promise((resolve, reject) => {
    signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')), { once: true })
  }))
  const controller = new AbortController()
  const request = predictPrice(input, { signal: controller.signal })
  controller.abort()
  await assert.rejects(request, (error) => error.name === 'AbortError')
})
test('already cancelled calls do not contact the server', async () => {
  const fetch = mock.method(globalThis, 'fetch')
  const controller = new AbortController()
  controller.abort()
  await assert.rejects(predictPrice(input, { signal: controller.signal }), (error) => error.name === 'AbortError')
  assert.equal(fetch.mock.callCount(), 0)
})
