import type { Schemas } from '@/api/client'
import type { Format, Switch } from './content'

export type Editing = Schemas['Editing']
export type Line = Schemas['Line']
type Effects = Record<Switch, boolean> & { caption_style: NonNullable<Editing['effects']['caption_style']> }

/** Everything the editor can change. Times are seconds of the original video. */
export type Draft = {
  title: string
  caption: string
  hook: string
  cover_text: string
  cover_at: number | null // null: the engine picks the best frame
  start: number
  end: number
  crop: number | null // null: the engine follows what matters
  lines: Line[]
  effects: Effects
}

export const SHORTEST = 5
export const LONGEST = 300
const SHAPES: Record<Format, number> = { vertical: 9 / 16, portrait: 4 / 5, square: 1, landscape: 16 / 9 }

export function draftOf(e: Editing): Draft {
  const { caption_style, ...on } = e.effects
  return {
    title: e.title ?? '', caption: e.caption ?? '', hook: e.hook ?? '', cover_text: e.cover_text ?? '',
    cover_at: e.cover_time == null ? null : e.start_s + e.cover_time, start: e.start_s, end: e.end_s, crop: e.crop, lines: e.lines,
    effects: { ...(on as Record<Switch, boolean>), caption_style: caption_style ?? 'pop' },
  }
}

/** How much of the original's width the clip shows, or null when it shows all of it. */
export function cropWidth(e: Editing): number | null {
  const { width, height } = e.source
  if (!width || !height) return null
  const share = SHAPES[e.format] / (width / height)
  return share < 0.99 ? share : null
}

/** Moves one end of the clip, and keeps its length possible. */
export function trimmed(d: Draft, side: 'start' | 'end', at: number, first: number, last: number): Draft {
  const t = Math.round(at * 10) / 10
  const [low, high] = side === 'start' ? [Math.max(first, d.end - LONGEST), d.end - SHORTEST] : [d.start + SHORTEST, Math.min(last, d.start + LONGEST)]
  return { ...d, [side]: Math.min(high, Math.max(low, t)) }
}

/** The free time for a new line at this moment, or null when a line is there already. */
export function room(lines: Line[], at: number, last: number): { start_s: number; end_s: number } | null {
  if (lines.some((l) => l.start_s <= at + 0.05 && at < l.end_s)) return null
  const next = lines.find((l) => l.start_s > at)
  const end = Math.min(at + 2, next?.start_s ?? last, last)
  return end - at >= 0.3 ? { start_s: at, end_s: end } : null
}

type Changes = Omit<Schemas['NewVersion'], 'base_version' | 'rewrite'>

/** What is different now, in the API's words. Nothing else is sent, so nothing else can change. */
export function changes(base: Draft, now: Draft): Changes {
  const out: Changes = {}
  if (now.title.trim() && now.title.trim() !== base.title) out.title = now.title.trim()
  for (const key of ['caption', 'hook', 'cover_text'] as const) if (now[key].trim() !== base[key]) out[key] = now[key].trim()
  if (now.start !== base.start) out.start_s = now.start
  if (now.end !== base.end) out.end_s = now.end
  if (now.crop !== base.crop) out.crop = now.crop
  // Counted from the start of the clip. The API itself moves a frame that stays the same
  if (now.cover_at !== base.cover_at) out.cover_time = now.cover_at === null ? null : Math.max(0, now.cover_at - now.start)
  if (now.lines !== base.lines) {
    const lines = now.lines.filter((l) => l.text.trim())
    if (JSON.stringify(lines) !== JSON.stringify(base.lines)) out.lines = lines
  }
  const { caption_style, ...on } = now.effects
  if (caption_style !== base.effects.caption_style) out.caption_style = caption_style
  // "hook" is the text here: without one there is none
  for (const key of Object.keys(on) as Switch[]) if (key !== 'hook' && on[key] !== base.effects[key]) out[key] = on[key]
  return out
}

/** These are ready at once. Anything else makes the video again. */
export const onlyTexts = (c: Changes) => Object.keys(c).every((k) => k === 'title' || k === 'caption')
