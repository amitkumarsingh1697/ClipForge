import { expect, test } from 'vitest'
import { addDays, addMonths, month, timeOf, ago, dayOf, days, duration, endOfDay, initials, moment, size } from './format'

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
test('a day belongs to the time zone of the workspace, not of the browser', () => {
  expect(endOfDay('2027-01-05', 'Asia/Kolkata')).toBe('2027-01-05T12:30:00.000Z')
  expect(endOfDay('', 'Asia/Kolkata')).toBeNull()
  expect(dayOf('2027-01-05T20:00:00Z', 'Asia/Kolkata')).toBe('2027-01-06')
  // Clocks go forward in New York on 14 March 2027 and back on 7 November
  expect(moment('2027-03-13', '18:00', 'America/New_York')).toBe('2027-03-13T23:00:00.000Z')
  expect(moment('2027-03-14', '18:00', 'America/New_York')).toBe('2027-03-14T22:00:00.000Z')
  expect(moment('2027-03-14', '00:30', 'America/New_York')).toBe('2027-03-14T05:30:00.000Z')
  expect(moment('2027-11-07', '18:00', 'America/New_York')).toBe('2027-11-07T23:00:00.000Z')
})
test('from one day to another', () => {
  expect([days('2027-03-01', '2027-03-31'), days('2027-03-01', null), days(null, '2027-03-31'), days(null, null)]).toEqual(['1 Mar 2027 to 31 Mar 2027', 'From 1 Mar 2027', 'Until 31 Mar 2027', null])
})
test('the weeks of a month start on Monday', () => {
  const march = month('2027-03-17')
  expect([march[0], march.at(-1), march.length]).toEqual(['2027-03-01', '2027-04-04', 35])
  expect([month('2027-05-01')[0], month('2027-05-01').length]).toEqual(['2027-04-26', 42])
  expect([addMonths('2027-01-31', 1), addMonths('2027-01-31', -1), addDays('2027-02-28', 1)]).toEqual(['2027-02-01', '2026-12-01', '2027-03-01'])
  expect(timeOf('2027-01-05T18:35:00Z', 'Asia/Kolkata')).toBe('00:05')
})
