import { readFileSync } from 'node:fs'
import { expect, test } from 'vitest'

const css = readFileSync(new URL('./styles.css', import.meta.url), 'utf8')
const light = css.slice(css.indexOf("[data-theme='light']"))
const token = (name: string, from = css) => from.match(new RegExp(`--color-${name}: (#[0-9a-f]{6})`))![1]!

function luminance(hex: string) {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  }) as [number, number, number]
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}
function contrast(a: string, b: string) {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number]
  return (hi + 0.05) / (lo + 0.05)
}

const surfaces = ['canvas', 'surface-1', 'surface-2', 'surface-3']
test.each(['text', 'text-2', 'text-3', 'accent-text', 'success', 'warning', 'danger', 'info'])(
  '%s is readable on every surface',
  (name) => {
    for (const s of surfaces) {
      expect(contrast(token(name), token(s)), s).toBeGreaterThanOrEqual(4.5)
      expect(contrast(token(name, light), token(s, light)), `light ${s}`).toBeGreaterThanOrEqual(4.5)
    }
  },
)
test('white is readable on the accent, and input edges can be seen', () => {
  expect(contrast('#ffffff', token('accent'))).toBeGreaterThanOrEqual(4.5)
  expect(contrast('#ffffff', token('accent-hover'))).toBeGreaterThanOrEqual(4.5)
  expect(contrast(token('line-strong'), token('surface-1'))).toBeGreaterThanOrEqual(3)
  expect(contrast(token('line-strong', light), token('surface-1', light))).toBeGreaterThanOrEqual(3)
  expect(contrast(token('chart'), token('surface-1'))).toBeGreaterThanOrEqual(3)
})
