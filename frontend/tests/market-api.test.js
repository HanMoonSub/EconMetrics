import test, { afterEach, mock } from 'node:test'
import assert from 'node:assert/strict'
import { MarketError, getApartmentTrend, getMarketTrend, getRankings, getSummary } from '../src/api/market.js'

afterEach(() => mock.restoreAll())

test('rankings send filters as query parameters and no body', async () => {
  mock.method(globalThis, 'fetch', async (url, options) => {
    const parsed = new URL(url, 'http://localhost')
    assert.equal(parsed.pathname, '/api/v1/rankings')
    assert.equal(parsed.searchParams.get('sort'), 'change_rate')
    assert.equal(parsed.searchParams.get('district'), '43113')
    assert.equal(parsed.searchParams.get('dong'), '오송읍')
    assert.equal(parsed.searchParams.get('area_band'), '60_85')
    assert.equal(parsed.searchParams.get('period'), '3m')
    assert.equal(parsed.searchParams.has('min_trades'), false)
    assert.equal(options.body, undefined)
    return Response.json({ items: [], total: 0, limit: 20, offset: 0, criteria: {} })
  })
  assert.equal((await getRankings({ sort: 'change_rate', district: '43113', dong: '오송읍', area_band: '60_85' })).total, 0)
})

test('summary and trends hit their paths', async () => {
  const seen = []
  mock.method(globalThis, 'fetch', async (url) => { seen.push(new URL(url, 'http://localhost').pathname); return Response.json({}) })
  await getSummary(); await getMarketTrend({ months: 6 }); await getApartmentTrend('43113-1')
  assert.deepEqual(seen, ['/api/v1/summary', '/api/v1/market/trend', '/api/v1/apartments/43113-1/trend'])
})

test('server errors map to known messages only', async () => {
  mock.method(globalThis, 'fetch', async () => Response.json({ detail: { code: 'invalid_input', message: '<script>' } }, { status: 422 }))
  await assert.rejects(getRankings({ dong: '없는동' }), (error) => error instanceof MarketError
    && error.code === 'invalid_input' && error.message === '조회 조건을 확인해주세요.')
})

test('network failures become MarketError', async () => {
  mock.method(globalThis, 'fetch', async () => { throw new TypeError('offline') })
  await assert.rejects(getSummary(), (error) => error instanceof MarketError && error.code === 'network_error')
})
