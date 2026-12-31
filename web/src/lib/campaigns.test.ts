import { expect, test } from 'vitest'
import { words } from './campaigns'

test('hashtags and logins are found however they were typed', () => {
  expect(words('#ad, streamerx  #ad @some.one')).toEqual(['ad', 'streamerx', 'some.one'])
  expect(words('#हिन्दी <b>')).toEqual(['हिन्दी', 'b'])
  expect(words(' ')).toEqual([])
})
