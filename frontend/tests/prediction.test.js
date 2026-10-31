import test from 'node:test'
import assert from 'node:assert/strict'
import { formatPriceManwon, validatePredictionInput } from '../src/utils/prediction.js'
const valid = { area: '84.5', floor: '10', built_year: '2015' }

test('form values become API numbers without truncating decimals', () => {
  assert.deepEqual(validatePredictionInput(valid, 2026), {
    values: { area: 84.5, floor: 10, built_year: 2015 }, errors: {},
  })
})
test('blank values and invalid area, floor and year block submission', () => {
  assert.equal(Object.keys(validatePredictionInput({ area: '', floor: ' ', built_year: '' }, 2026).errors).length, 3)
  for (const area of ['0', '-1', '1001', 'Infinity', 'invalid']) {
    assert.ok(validatePredictionInput({ ...valid, area }, 2026).errors.area)
  }
  for (const floor of ['0', '101', '2.5']) {
    assert.ok(validatePredictionInput({ ...valid, floor }, 2026).errors.floor)
  }
  for (const built_year of ['1899', '2027', '2015.5']) {
    assert.ok(validatePredictionInput({ ...valid, built_year }, 2026).errors.built_year)
  }
})
test('boundary inputs agree with the API contract', () => {
  assert.deepEqual(validatePredictionInput({ area: '0.001', floor: '1', built_year: '1900' }, 2026).errors, {})
  assert.deepEqual(validatePredictionInput({ area: '1000', floor: '100', built_year: '2026' }, 2026).errors, {})
})
test('만원 converts into Korean price display with rounding and no unit multiplication error', () => {
  assert.equal(formatPriceManwon(49871.77757030839), '4억 9,872만 원')
  assert.equal(formatPriceManwon(10000), '1억 원')
  assert.equal(formatPriceManwon(9999.9), '1억 원')
  assert.equal(formatPriceManwon(2500), '2,500만 원')
  assert.equal(formatPriceManwon(.1), '1,000원')
  assert.equal(formatPriceManwon(.000001), '1원 미만')
  for (const value of [0, -1, NaN, Infinity, '100', Number.MAX_VALUE]) {
    assert.throws(() => formatPriceManwon(value), RangeError)
  }
})
