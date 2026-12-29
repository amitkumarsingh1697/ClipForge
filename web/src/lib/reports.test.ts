import { expect, test } from 'vitest'
import { lastPeriod } from './reports'

test('the last whole week and month, on the client\'s clock', () => {
  const now = '2026-12-31T20:00:00Z' // Friday 1 January in India
  expect(lastPeriod('week', 'Asia/Kolkata', now)).toMatchObject({ first: '2026-12-21', last: '2026-12-27' })
  expect(lastPeriod('month', 'Asia/Kolkata', now)).toEqual({ first: '2026-12-01', last: '2026-12-31', title: 'Report for December 2026' })
  expect(lastPeriod('month', 'UTC', now)).toMatchObject({ first: '2026-11-01', last: '2026-11-30' })
  expect(lastPeriod('week', 'UTC', '2026-12-27T12:00:00Z')).toMatchObject({ first: '2026-12-14', last: '2026-12-20' }) // a Sunday
})
