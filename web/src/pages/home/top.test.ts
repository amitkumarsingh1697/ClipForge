import { expect, test } from 'vitest'
import { top } from './ClipsByDay'

test('the axis ends at a round number that halves to a whole one', () => {
  expect([0, 1, 2, 3, 5, 10, 11, 33, 41, 230].map(top)).toEqual([2, 2, 2, 4, 10, 10, 20, 40, 100, 400])
})
