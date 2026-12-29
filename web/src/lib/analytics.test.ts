import { expect, test } from 'vitest'
import { difference, groupName, kind, sorted, successRate, top, type PostResult } from './analytics'

const post = (id: string, views: number | null) => ({ id, views }) as PostResult

test('a post without a number is neither the best nor the worst', () => {
  const all = [post('a', null), post('b', 0), post('c', 9)]
  expect(sorted(all, 'views').map((p) => p.id)).toEqual(['c', 'b', 'a'])
  expect(sorted(all, 'fewest').map((p) => p.id)).toEqual(['b', 'c', 'a'])
  expect(sorted(all, 'newest')).toBe(all)
})

test('there is no success rate before anything was tried', () => {
  expect(successRate({ published: 0, failed: 0 })).toBeNull()
  expect(successRate({ published: 3, failed: 1 })).toBe(75)
})

test('an axis ends on a round number, and groups have names for people', () => {
  expect([0, 1, 3, 11, 5001].map(top)).toEqual([2, 2, 4, 20, 6000])
  expect(groupName('hook', 'bold_claim')).toBe('Bold claim')
  expect(groupName('campaign', 'Launch')).toBe('Launch')
})

test('findings are sentences', () => {
  expect(kind({ factor: 'hook', value: 'question' })).toBe('clips with a hook that asks a question')
  expect(kind({ factor: 'captions', value: 'pop' })).toBe('clips with captions “Word by word”')
  expect(kind({ factor: 'length', value: 'Under 20 s' })).toBe('clips under 20 seconds')
  expect([1.84, 2.42, 0.6].map(difference)).toEqual(['84% more views', '2.4 times the views', '40% fewer views'])
})
