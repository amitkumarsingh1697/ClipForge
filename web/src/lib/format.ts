const relative = new Intl.RelativeTimeFormat('en', { numeric: 'auto' })
const STEPS: [Intl.RelativeTimeFormatUnit, number][] = [
  ['year', 31_536_000], ['month', 2_592_000], ['week', 604_800], ['day', 86_400], ['hour', 3600], ['minute', 60],
]

export function ago(iso: string, now = Date.now()): string {
  const s = (new Date(iso).getTime() - now) / 1000
  for (const [unit, size] of STEPS) if (Math.abs(s) >= size) return relative.format(Math.trunc(s / size), unit)
  return 'just now'
}

export const isPast = (iso: string) => new Date(iso).getTime() < Date.now()

export function dateTime(iso: string, timeZone?: string): string {
  return new Intl.DateTimeFormat('en-GB', { dateStyle: 'medium', timeStyle: 'short', timeZone }).format(new Date(iso))
}

export function date(iso: string, timeZone?: string): string {
  return new Intl.DateTimeFormat('en-GB', { dateStyle: 'medium', timeZone }).format(new Date(iso))
}

/** 75 -> 1:15, 3700 -> 1:01:40 */
export function duration(seconds: number): string {
  const s = Math.round(seconds)
  const [h, m, rest] = [Math.floor(s / 3600), Math.floor((s % 3600) / 60), s % 60]
  const two = (n: number) => String(n).padStart(2, '0')
  return h ? `${h}:${two(m)}:${two(rest)}` : `${m}:${two(rest)}`
}

export function size(bytes: number): string {
  if (bytes < 1000) return `${bytes} B`
  const units = ['KB', 'MB', 'GB', 'TB']
  let n = bytes / 1024
  let i = 0
  while (n >= 999.5 && i < units.length - 1) [n, i] = [n / 1024, i + 1]
  return `${n < 10 ? n.toFixed(1) : Math.round(n)} ${units[i]}`
}

export const number = (n: number) => new Intl.NumberFormat('en', { maximumFractionDigits: 1 }).format(n)
export const plural = (n: number, one: string, many = `${one}s`) => `${number(n)} ${n === 1 ? one : many}`
export const initials = (name: string) =>
  name.trim().split(/\s+/).slice(0, 2).map((w) => [...w][0]?.toUpperCase() ?? '').join('') || '?'
