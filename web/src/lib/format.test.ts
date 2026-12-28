import { expect, test } from 'vitest'
import { ago, duration, initials, size } from './format'

test('durations', () => {
  expect([0, 9.6, 75, 3700].map(duration)).toEqual(['0:00', '0:10', '1:15', '1:01:40'])
})
test('sizes', () => {
  expect([500, 1024, 1_500_000, 5 * 1024 ** 3, 1023 * 1024 ** 2].map(size)).toEqual(['500 B', '1.0 KB', '1.4 MB', '5.0 GB', '1.0 GB'])
})
test('how long ago', () => {
  const now = Date.parse('2026-12-28T12:00:00Z')
  expect(ago('2026-12-28T11:59:40Z', now)).toBe('just now')
  expect(ago('2026-12-28T10:30:00Z', now)).toBe('1 hour ago')
  expect(ago('2026-12-30T12:00:00Z', now)).toBe('in 2 days')
})
test('initials of any name', () => {
  expect(['Asha Rao', 'cher', '', 'अमित सिंह', '😀 x'].map(initials)).toEqual(['AR', 'C', '?', 'अस', '😀X'])
})
