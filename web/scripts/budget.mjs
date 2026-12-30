// Checks the sizes in docs/DESIGN_SYSTEM.md, section 9, and that 3D code stays in its own bundle.
import { readFileSync } from 'node:fs'
import { gzipSync } from 'node:zlib'

const dist = new URL('../dist/', import.meta.url)
const manifest = JSON.parse(readFileSync(new URL('.vite/manifest.json', dist), 'utf8'))
const gzip = (file) => gzipSync(readFileSync(new URL(file, dist))).length / 1024

/** Everything the browser needs before this entry can run. */
function files(key, seen = new Set()) {
  const chunk = manifest[key]
  if (seen.has(chunk.file)) return seen
  seen.add(chunk.file)
  for (const css of chunk.css ?? []) seen.add(css)
  for (const other of chunk.imports ?? []) files(other, seen)
  return seen
}

const first = files('index.html')
const total = (set) => [...set].reduce((sum, f) => sum + gzip(f), 0)
const portal = files('portal.html')
const rows = [['First load', total(first), 200], ['Client portal', total(portal), 120], ['Report by link', total(files('report.html')), 120], ['Google Drive', total(files('drive.html')), 120], ['Public pages', total(files('site.html')), 120]]
for (const [key, chunk] of Object.entries(manifest)) {
  if (!chunk.isDynamicEntry) continue
  const own = new Set([...files(key)].filter((f) => !first.has(f)))
  const scene = key.startsWith('src/scene/')
  const hasThree = [...own].some((f) => f.endsWith('.js') && readFileSync(new URL(f, dist), 'utf8').includes('WebGLRenderer'))
  if (hasThree && !scene) throw new Error(`${key} contains 3D code. Only src/scene/ may import three.`)
  rows.push([key, total(own), scene ? 300 : 60])
}

let failed = false
for (const [name, size, limit] of rows) {
  const over = size > limit
  failed ||= over
  process.stdout.write(`${over ? 'OVER' : ' ok '} ${size.toFixed(1).padStart(7)} KB of ${limit}  ${name}\n`)
}
process.exit(failed ? 1 : 0)
