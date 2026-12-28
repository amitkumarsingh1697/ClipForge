import { readdirSync, readFileSync } from 'node:fs'
import { expect, test } from 'vitest'
import { ACTIONS } from './activity'

test('every action that the API records has words', () => {
  const modules = new URL('../../../app/modules/', import.meta.url)
  const code = readdirSync(modules, { recursive: true })
    .filter((f) => String(f).endsWith('.py'))
    .map((f) => readFileSync(new URL(String(f), modules), 'utf8'))
    .join('\n')
  const recorded = [...code.matchAll(/record\(\s*s, ctx, "([^"]+)"/g)].map((m) => m[1]!)
  expect(recorded.length).toBeGreaterThan(20)
  expect(recorded.filter((a) => !(a in ACTIONS))).toEqual([])
})
