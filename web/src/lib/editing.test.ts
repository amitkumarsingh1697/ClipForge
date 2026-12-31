import { expect, test } from 'vitest'
import { changes, cropWidth, draftOf, onlyTexts, placeAt, placed, room, trimmed, type Editing } from './editing'

const editing: Editing = {
  version: 1, title: 'A', caption: null, hook: 'Watch', cover_text: null, cover_time: 2, cover_picture: null, start_s: 40, end_s: 60, format: 'vertical', crop: null, crop_at: 0.4, crop_moves: [], crop_path: [[0, 0.4], [5, 0.4], [5, 0.9], [10, 0.9], [11, 0.5]], crop_people: 2,
  lines: [{ start_s: 40, end_s: 42, text: 'Hello there' }, { start_s: 45, end_s: 47, text: 'you' }],
  effects: { captions: true, caption_style: 'pop', zoom: true, beat: false },
  source: { available: true, joined: false, duration_s: 90, width: 1280, height: 720 }, work_copy: null,
}
const base = draftOf(editing)

test('only what is different is sent', () => {
  expect(changes(base, { ...base })).toEqual({})
  expect(changes(base, { ...base, title: ' ', hook: 'Watch ' })).toEqual({})
  expect(changes(base, { ...base, title: 'B', hook: '', start: 38, crop: 0, effects: { ...base.effects, zoom: false } }))
    .toEqual({ title: 'B', hook: '', start_s: 38, crop: 0, zoom: false })
  expect(changes({ ...base, crop: 0.2 }, base)).toEqual({ crop: null })
  expect(changes(base, { ...base, start: 38, cover_at: 50 })).toEqual({ start_s: 38, cover_time: 12 })
  expect(changes(base, { ...base, cover_at: null })).toEqual({ cover_time: null })
  expect(changes(base, { ...base, cover_picture: { id: 'p', url: 'x' } })).toEqual({ cover_picture: 'p' })
  expect(onlyTexts({ title: 'x' })).toBe(true)
  expect(onlyTexts({ title: 'x', crop: 0 })).toBe(false)
})

test('an emptied caption line goes away', () => {
  const lines = [base.lines[0]!, { ...base.lines[1]!, text: '' }]
  expect(changes(base, { ...base, lines })).toEqual({ lines: [base.lines[0]] })
  expect(changes(base, { ...base, lines: [...base.lines, { start_s: 50, end_s: 52, text: ' ' }] })).toEqual({})
})

test('trimming keeps a possible length', () => {
  expect(trimmed(base, 'start', 59, 10, 90).start).toBe(55)
  expect(trimmed(base, 'start', 3, 10, 90).start).toBe(10)
  expect(trimmed(base, 'end', 95, 10, 90).end).toBe(90)
  expect(trimmed(base, 'end', 66.66, 10, 90).end).toBe(66.7)
})

test('a new line goes where nothing is said', () => {
  expect(room(base.lines, 41, 90)).toBeNull()
  expect(room(base.lines, 42, 90)).toEqual({ start_s: 42, end_s: 44 })
  expect(room(base.lines, 44, 90)).toEqual({ start_s: 44, end_s: 45 })
  expect(room(base.lines, 44.9, 90)).toBeNull()
  expect(room(base.lines, 89, 90)).toEqual({ start_s: 89, end_s: 90 })
})

test('the part of the picture', () => {
  expect(cropWidth(editing)).toBeCloseTo(0.316, 2)
  expect(cropWidth({ ...editing, format: 'landscape' })).toBeNull()
  expect(cropWidth({ ...editing, source: { ...editing.source, width: 720, height: 1280 } })).toBeNull()
})

test('the picture follows, until a person moves it', () => {
  const at = (d: typeof base, ...times: number[]) => times.map((t) => placeAt(editing, d, t))
  expect(at(base, 38, 42, 45, 50.5, 55)).toEqual([0.4, 0.4, 0.9, 0.7, 0.5])
  expect(at(placed(base, 45, 0.1), 42, 55)).toEqual([0.1, 0.1])
  const parts = { ...base, moves: [{ at_s: 45, crop: 0.2 }, { at_s: 52, crop: null }] }
  expect(at(parts, 42, 45, 51, 55)).toEqual([0.4, 0.2, 0.2, 0.5])
  expect(at(placed(parts, 46, 0.3), 42, 46, 55)).toEqual([0.4, 0.3, 0.5])
  expect(changes(base, parts)).toEqual({ crop_moves: parts.moves })
})
