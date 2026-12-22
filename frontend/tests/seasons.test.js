import test from 'node:test'
import assert from 'node:assert/strict'
import { currentSeason, parsePastSeason, seasonKey, shiftSeason } from '../src/utils/seasons.js'

const NOW = new Date(2026, 11, 22)

test('current season uses the first month of the quarter', () => {
  assert.deepEqual(currentSeason(NOW), { year: 2026, month: 10 })
  assert.deepEqual(currentSeason(new Date(2027, 2, 31)), { year: 2027, month: 1 })
})

test('only real past seasons are accepted from the address', () => {
  assert.deepEqual(parsePastSeason('2026-07', NOW), { year: 2026, month: 7 })
  for (const bad of ['2026-10', '2027-01', '2024-05', '1900-01', 'abc', undefined, ['2024-07']]) {
    assert.equal(parsePastSeason(bad, NOW), null)
  }
})

test('shifting crosses year boundaries', () => {
  assert.equal(seasonKey(shiftSeason({ year: 2026, month: 1 }, -1)), '2025-10')
  assert.equal(seasonKey(shiftSeason({ year: 2025, month: 10 }, 1)), '2026-01')
})
