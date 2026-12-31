import type { Schemas } from '@/api/client'
import type { Format, Switch } from './content'

export type Editing = Schemas['Editing']
export type Line = Schemas['Line']
export type Move = Schemas['CropMove']
type Effects = Record<Switch, boolean> & { caption_style: NonNullable<Editing['effects']['caption_style']>; captions_language: NonNullable<Editing['effects']['captions_language']> }

/** Everything the editor can change. Times are seconds of the original video. */
export type Draft = {
  title: string
  caption: string
  hook: string
  cover_text: string
  cover_at: number | null // null: the engine picks the best frame
  cover_picture: Schemas['Picture'] | null // an own one, instead of a moment
  start: number
  end: number
  crop: number | null // null: the engine follows whoever speaks
  moves: Move[] // other places from a moment on
  lines: Line[]
  effects: Effects
}

export const SHORTEST = 5
export const LONGEST = 300
const SHAPES: Record<Format, number> = { vertical: 9 / 16, portrait: 4 / 5, square: 1, landscape: 16 / 9 }

export function draftOf(e: Editing): Draft {
  const { caption_style, captions_language, ...on } = e.effects
  return {
    title: e.title ?? '', caption: e.caption ?? '', hook: e.hook ?? '', cover_text: e.cover_text ?? '',
    cover_at: e.cover_time == null ? null : e.start_s + e.cover_time, cover_picture: e.cover_picture, start: e.start_s, end: e.end_s, crop: e.crop, moves: e.crop_moves, lines: e.lines,
    effects: { ...(on as Record<Switch, boolean>), caption_style: caption_style ?? 'pop', captions_language: captions_language ?? 'spoken' },
  }
}

/** How much of the original's width the clip shows, or null when it shows all of it. */
export function cropWidth(e: Editing): number | null {
  const { width, height } = e.source
  if (!width || !height) return null
  const share = SHAPES[e.format] / (width / height)
  return share < 0.99 ? share : null
}

/** The place chosen for a part of the clip, if this moment is in one. */
export const moveAt = (d: Draft, t: number) => d.moves.findLast((m) => m.at_s <= t + 0.001)

/** Where the picture is at a moment of the original. The same sum as in the engine (reframe.place). */
export function placeAt(e: Editing, d: Draft, t: number): number {
  const chosen = moveAt(d, t)?.crop ?? d.crop
  if (chosen !== null) return chosen
  const path = e.crop !== null ? [] : (e.crop_path as [number, number][]) // otherwise it is only the place that a person chose
  const at = t - e.start_s
  const next = path.findIndex(([s]) => s > at)
  if (!path.length) return e.crop_at ?? 0.5
  if (next === 0) return path[0]![1]
  if (next < 0) return path.at(-1)![1]
  const [[t0, a], [t1, b]] = [path[next - 1]!, path[next]!]
  const s = (at - t0) / (t1 - t0)
  return a + (b - a) * s * s * (3 - 2 * s)
}

/** Puts the picture somewhere else: in this part of the clip, or in all of it when there are no parts. */
export function placed(d: Draft, t: number, crop: number): Draft {
  const part = moveAt(d, t)
  return part ? { ...d, moves: d.moves.map((m) => (m === part ? { ...m, crop } : m)) } : { ...d, crop }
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
  if (JSON.stringify(now.moves) !== JSON.stringify(base.moves)) out.crop_moves = now.moves
  // Counted from the start of the clip. The API itself moves a frame that stays the same
  if (now.cover_at !== base.cover_at) out.cover_time = now.cover_at === null ? null : Math.max(0, now.cover_at - now.start)
  if (now.cover_picture?.id !== base.cover_picture?.id) out.cover_picture = now.cover_picture?.id ?? null
  if (now.lines !== base.lines) {
    const lines = now.lines.filter((l) => l.text.trim())
    if (JSON.stringify(lines) !== JSON.stringify(base.lines)) out.lines = lines
  }
  const { caption_style, captions_language, ...on } = now.effects
  if (caption_style !== base.effects.caption_style) out.caption_style = caption_style
  if (captions_language !== base.effects.captions_language) {
    out.captions_language = captions_language
    delete out.lines // they are in the other language
  }
  // "hook" is the text here: without one there is none
  for (const key of Object.keys(on) as Switch[]) if (key !== 'hook' && on[key] !== base.effects[key]) out[key] = on[key]
  return out
}

/** These are ready at once. Anything else makes the video again. */
export const onlyTexts = (c: Changes) => Object.keys(c).every((k) => k === 'title' || k === 'caption')
