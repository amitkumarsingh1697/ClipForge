import { useSyncExternalStore } from 'react'
import { api, ApiFailure, get } from '@/api/client'
import { contentChanged, type Options } from './content'

/**
 * Uploads run outside the pages, so that people can keep working while a large video goes up. A file goes in parts,
 * straight to the storage. After a broken connection or a closed page only the missing parts are sent again.
 */
export type Upload = {
  key: string // the same file for the same project
  org: string
  slug: string
  clientId: string
  projectId: string
  project: string
  file: File
  options?: Options
  sent: number // bytes that have arrived
  state: 'waiting' | 'sending' | 'finishing' | 'done' | 'failed'
  offline?: boolean
  error?: string
}
type New = Pick<Upload, 'org' | 'slug' | 'clientId' | 'projectId' | 'project' | 'file' | 'options'>

const PARTS_AT_ONCE = 3
const TRIES = 6
const MEMORY = 'clipforge.uploads' // key -> the upload's id, to go on after the page was closed

let list: Upload[] = []
const listeners = new Set<() => void>()
const stops = new Map<string, AbortController>()

const publish = (next: Upload[]) => {
  list = next
  for (const tell of listeners) tell()
}
const change = (key: string, values: Partial<Upload>) => publish(list.map((u) => (u.key === key ? { ...u, ...values } : u)))

export const useUploads = () =>
  useSyncExternalStore((fn) => {
    listeners.add(fn)
    return () => listeners.delete(fn)
  }, () => list)

function known(): Record<string, string> {
  try {
    return JSON.parse(localStorage.getItem(MEMORY) ?? '{}') as Record<string, string>
  } catch {
    return {}
  }
}
function remember(key: string, id: string | null) {
  const all = known()
  if (id) all[key] = id
  else delete all[key]
  localStorage.setItem(MEMORY, JSON.stringify(all))
}

const keyOf = (n: New) => [n.org, n.projectId, n.file.name, n.file.size, n.file.lastModified].join('/')

export function addUploads(items: New[]) {
  const fresh = items.map((n): Upload => ({ ...n, key: keyOf(n), sent: 0, state: 'waiting' }))
    .filter((n) => !list.some((u) => u.key === n.key && u.state !== 'done' && u.state !== 'failed'))
  publish([...list.filter((u) => !fresh.some((f) => f.key === u.key)), ...fresh])
  void work()
}

export function retryUpload(key: string) {
  change(key, { state: 'waiting', error: undefined })
  void work()
}

/** Stops it and deletes the parts that already arrived. */
export async function removeUpload(key: string) {
  const u = list.find((x) => x.key === key)
  stops.get(key)?.abort()
  publish(list.filter((x) => x.key !== key))
  const id = known()[key]
  if (!u || !id) return
  remember(key, null)
  await get(api.DELETE('/api/v1/orgs/{org_id}/uploads/{upload_id}', { params: { path: { org_id: u.org, upload_id: id } } })).catch(() => {})
}

/** After signing out nothing of the last person goes on. */
export function stopUploads() {
  for (const stop of stops.values()) stop.abort()
  publish([])
}

let busy = false
/** One file after another: two at once would only make both slower. */
async function work() {
  if (busy) return
  busy = true
  addEventListener('beforeunload', warn)
  try {
    for (let u = waiting(); u; u = waiting()) {
      const stop = new AbortController()
      stops.set(u.key, stop)
      try {
        change(u.key, { state: 'sending' })
        await send(u, stop.signal)
        remember(u.key, null)
        change(u.key, { state: 'done', sent: u.file.size })
        void contentChanged(u.org)
      } catch (e) {
        if (!stop.signal.aborted) change(u.key, { state: 'failed', error: e instanceof Error ? e.message : String(e) })
        stop.abort() // the other parts on their way
      } finally {
        stops.delete(u.key)
      }
    }
  } finally {
    busy = false
    removeEventListener('beforeunload', warn)
  }
}
const waiting = () => list.find((u) => u.state === 'waiting')
const warn = (e: BeforeUnloadEvent) => e.preventDefault()

async function open(u: Upload) {
  const id = known()[u.key]
  if (id) {
    try {
      const found = await get(api.GET('/api/v1/orgs/{org_id}/uploads/{upload_id}', { params: { path: { org_id: u.org, upload_id: id } } }))
      if (found.status === 'complete' || (found.status === 'open' && new Date(found.expires_at) > new Date())) return found
    } catch (e) {
      if (!(e instanceof ApiFailure) || e.status !== 404) throw e
    }
  }
  const made = await get(api.POST('/api/v1/orgs/{org_id}/uploads', {
    params: { path: { org_id: u.org } }, body: { client_id: u.clientId, name: u.file.name, bytes: u.file.size },
  }))
  remember(u.key, made.id)
  return { ...made, parts_received: [] as number[] }
}

async function send(u: Upload, stop: AbortSignal) {
  const up = await open(u)
  const path = { params: { path: { org_id: u.org, upload_id: up.id } } }
  const bytesOf = (n: number) => Math.min(up.part_bytes, up.bytes - (n - 1) * up.part_bytes)
  const done = new Set(up.parts_received)
  const partial = new Map<number, number>()
  const report = () => change(u.key, { sent: [...done].reduce((sum, n) => sum + bytesOf(n), 0) + [...partial.values()].reduce((a, b) => a + b, 0) })
  report()

  if (up.status === 'open') {
    const todo = Array.from({ length: up.part_count }, (_, i) => i + 1).filter((n) => !done.has(n))
    const one = async (n: number) => {
      const blob = u.file.slice((n - 1) * up.part_bytes, (n - 1) * up.part_bytes + bytesOf(n))
      for (let attempt = 1; ; attempt++) {
        await online(u.key, stop)
        try {
          // A fresh link for every try: they work for an hour, and a slow line may need longer for all parts
          const { items } = await get(api.POST('/api/v1/orgs/{org_id}/uploads/{upload_id}/parts', { ...path, body: { numbers: [n] } }))
          await put(items[0]!.url, blob, stop, (sent) => {
            partial.set(n, sent)
            report()
          })
          partial.delete(n)
          done.add(n)
          report()
          return
        } catch (e) {
          partial.delete(n)
          report()
          const final = e instanceof ApiFailure && e.status >= 400 && e.status < 500 && e.status !== 429
          if (stop.aborted || final || attempt >= TRIES) throw e
          if (navigator.onLine) await sleep(1000 * 2 ** (attempt - 1), stop)
          else attempt = 0
        }
      }
    }
    const lane = async () => {
      for (let n = todo.shift(); n !== undefined; n = todo.shift()) await one(n)
    }
    await Promise.all(Array.from({ length: PARTS_AT_ONCE }, lane))
    change(u.key, { state: 'finishing' })
    await get(api.POST('/api/v1/orgs/{org_id}/uploads/{upload_id}/complete', path))
  }
  stop.throwIfAborted()
  await get(api.POST('/api/v1/orgs/{org_id}/sources', {
    params: { path: { org_id: u.org } }, body: { project_id: u.projectId, upload_id: up.id, options: u.options ?? {} },
  }))
}

/** fetch can't tell how much of a body has been sent, XMLHttpRequest can. */
function put(url: string, body: Blob, stop: AbortSignal, progress: (sent: number) => void) {
  return new Promise<void>((resolve, reject) => {
    const x = new XMLHttpRequest()
    const abort = () => x.abort()
    x.open('PUT', url)
    x.upload.onprogress = (e) => progress(e.loaded)
    x.onload = () => (x.status < 300 ? resolve() : reject(new Error(`The storage refused a part of the file (${x.status}).`)))
    x.onerror = () => reject(new Error('The connection to the storage broke. Check your connection and try again.'))
    x.onabort = () => reject(new Error('Stopped.'))
    x.onloadend = () => stop.removeEventListener('abort', abort)
    stop.throwIfAborted()
    stop.addEventListener('abort', abort)
    x.send(body)
  })
}

const sleep = (ms: number, stop: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    const t = setTimeout(resolve, ms)
    stop.addEventListener('abort', () => (clearTimeout(t), reject(new Error('Stopped.'))), { once: true })
  })

async function online(key: string, stop: AbortSignal) {
  if (navigator.onLine) return
  change(key, { offline: true })
  await new Promise<void>((resolve, reject) => {
    addEventListener('online', () => resolve(), { once: true })
    stop.addEventListener('abort', () => reject(new Error('Stopped.')), { once: true })
  })
  change(key, { offline: false })
}
