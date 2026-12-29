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

export const daysLeft = (iso: string) => (new Date(iso).getTime() - Date.now()) / 86_400_000

export function dateTime(iso: string, timeZone?: string): string {
  return new Intl.DateTimeFormat('en-GB', { dateStyle: 'medium', timeStyle: 'short', timeZone }).format(new Date(iso))
}

export function date(iso: string, timeZone?: string): string {
  return new Intl.DateTimeFormat('en-GB', { dateStyle: 'medium', timeZone }).format(new Date(iso))
}

/** The day of a moment in this time zone, as a date field wants it: 2027-03-01 */
export const dayOf = (iso: string | null | undefined, timeZone: string) =>
  iso ? new Intl.DateTimeFormat('en-CA', { timeZone, year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date(iso)) : ''

/** The moment when the clocks of this time zone show this day and time. */
export function moment(day: string, time: string, timeZone: string): string {
  const wanted = Date.parse(`${day}T${time}:00Z`)
  const shown = (at: number) => {
    const p = Object.fromEntries(new Intl.DateTimeFormat('en-GB', { timeZone, hourCycle: 'h23', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }).formatToParts(at).map((x) => [x.type, x.value]))
    return Date.parse(`${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}:00Z`)
  }
  const first = wanted - (shown(wanted) - wanted)
  return new Date(first - (shown(first) - wanted)).toISOString() // the second step is for the days when clocks change
}

/** 18:30, on a clock of this time zone. */
export const timeOf = (iso: string, timeZone: string) =>
  new Intl.DateTimeFormat('en-GB', { timeZone, hourCycle: 'h23', hour: '2-digit', minute: '2-digit' }).format(new Date(iso))

export function groupBy<T>(all: T[], key: (x: T) => string): Record<string, T[]> {
  const found: Record<string, T[]> = {}
  for (const x of all) (found[key(x)] ??= []).push(x)
  return found
}

/** Days as text, 2027-03-01, count without any time zone. */
export const addDays = (day: string, n: number) => new Date(Date.parse(`${day}T00:00:00Z`) + n * 86_400_000).toISOString().slice(0, 10)
export const monday = (day: string) => addDays(day, -((new Date(`${day}T00:00:00Z`).getUTCDay() + 6) % 7))
/** The weeks that show this day's month, each from Monday. */
export function month(day: string): string[] {
  const first = monday(`${day.slice(0, 7)}-01`)
  const all = Array.from({ length: 42 }, (_, i) => addDays(first, i))
  return all.slice(0, all[35]!.slice(0, 7) === day.slice(0, 7) ? 42 : 35)
}
export function addMonths(day: string, n: number): string {
  const [y, m] = day.split('-').map(Number) as [number, number]
  return new Date(Date.UTC(y, m - 1 + n, 1)).toISOString().slice(0, 10)
}

/** Work that is due on a day is due at 18:00. */
export const endOfDay = (day: string, timeZone: string) => (day ? moment(day, '18:00', timeZone) : null)

/** Whole days, which belong to no time zone. */
export function days(from: string | null, to: string | null): string | null {
  const [a, b] = [from, to].map((d) => d && date(`${d}T12:00:00Z`, 'UTC'))
  return a && b ? `${a} to ${b}` : a ? `From ${a}` : b ? `Until ${b}` : null
}

export const money = (minor: number, currency: string) =>
  new Intl.NumberFormat('en-IN', { style: 'currency', currency, maximumFractionDigits: minor % 100 ? 2 : 0 }).format(minor / 100)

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
