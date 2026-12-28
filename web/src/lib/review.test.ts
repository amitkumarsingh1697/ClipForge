import { expect, test } from 'vitest'
import { differences, mentioned, threads, type Comment, type Version } from './review'

const version = (spec: object, copy: object = {}, more: object = {}) =>
  ({ version: 1, edit_spec: { title: 'A', start_s: 10, end_s: 40, captions: true, hook: true, hook_text: 'Watch', ...spec }, copy, duration_s: 30, ...more }) as unknown as Version

test('the differences between two versions, in words', () => {
  expect(differences(version({}), version({}))).toEqual([])
  expect(differences(version({ crop: null }), version({}))).toEqual([])
  expect(differences(version({ zoom: true }, { instagram: 'Old' }), version({ title: 'B', end_s: 30, hook: false, crop: 0.25 }, { instagram: 'New' }, { duration_s: 20 }))).toEqual([
    { what: 'Title', before: 'A', after: 'B' },
    { what: 'Hook', before: 'Watch', after: 'None' },
    { what: 'Text for posts', before: 'Old', after: 'New' },
    { what: 'Part of the video', before: '0:10 to 0:40', after: '0:10 to 0:30' },
    { what: 'Length', before: '0:30', after: '0:20' },
    { what: 'Part of the picture', before: 'Chosen automatically', after: '25% from the left' },
    { what: 'Zoom in on strong moments', before: 'On', after: 'Off' },
  ])
})

test('people are mentioned as long as their name is in the text', () => {
  const people = [{ id: '1', name: 'Ann' }, { id: '2', name: 'Anna B. (x)' }]
  expect(mentioned('@Ann look', people)).toEqual(['1'])
  expect(mentioned('@Anna B. (x), look', people)).toEqual(['2'])
  expect(mentioned('Ann, look', people)).toEqual([])
})

test('answers are kept with what they answer', () => {
  const c = (id: string, parent_id: string | null) => ({ id, parent_id }) as Comment
  expect(threads([c('a', null), c('b', null), c('c', 'a')])).toEqual([{ first: c('a', null), answers: [c('c', 'a')] }, { first: c('b', null), answers: [] }])
})
