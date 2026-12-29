import { Plus, X } from 'lucide-react'
import { moveAt, placeAt, placed, type Draft, type Editing } from '@/lib/editing'
import { Button, IconButton } from '@/ui/Button'
import { cx } from '@/ui/cx'
import { clock } from './Timeline'

const FOLLOWS = ['Chosen automatically. No face is large enough to follow, so the picture stays where the most happens.', 'Chosen automatically. The picture follows the person in it.', 'Chosen automatically. The picture goes to whoever is speaking.']

/** Which part of the width shows, for the whole clip or from a moment on. */
export function Place({ editing, draft, now, seek, change }: { editing: Editing; draft: Draft; now: number; seek: (t: number) => void; change: (d: Draft) => void }) {
  const place = placeAt(editing, draft, now)
  const part = moveAt(draft, now)
  const auto = part ? part.crop === null && draft.crop === null : draft.crop === null
  const at = Math.round(now * 10) / 10
  const free = at > draft.start + 0.2 && at < draft.end - 0.2 && draft.moves.every((m) => Math.abs(m.at_s - at) >= 0.3)
  const shown = draft.moves.filter((m) => m.at_s < draft.end)
  return (
    <div className="grid gap-2">
      <label htmlFor="crop" className="font-medium">Part of the picture{part ? ` from ${clock(part.at_s)}` : ''}</label>
      <input id="crop" type="range" min={0} max={1} step={0.01} value={place} aria-describedby="crop-hint" aria-valuetext={`${Math.round(place * 100)}% from the left`}
        onChange={(e) => change(placed(draft, now, Number(e.target.value)))} className="w-full accent-accent" />
      <p id="crop-hint" className="text-sm text-text-3">
        {auto ? `${FOLLOWS[Math.min(2, editing.crop_people)]} Move the slider or the frame in the picture to choose it yourself.` : 'Chosen by hand.'}
      </p>
      {shown.length > 0 && (
        <ol aria-label="Places from a moment on" className="grid gap-1.5">
          {shown.map((m) => (
            <li key={m.at_s} className={cx('flex items-center gap-1.5 rounded-control pl-2', m === part && 'bg-surface-3')}>
              <button type="button" onClick={() => seek(m.at_s)} className="grow py-2 text-left">
                <span className="tabular text-text-3">From {clock(m.at_s)}</span> {m.crop === null ? 'as before' : `${Math.round(m.crop * 100)}% from the left`}
              </button>
              <IconButton icon={X} label={`Remove the place from ${clock(m.at_s)}`} onClick={() => change({ ...draft, moves: draft.moves.filter((o) => o !== m) })} />
            </li>
          ))}
        </ol>
      )}
      <div className="flex flex-wrap gap-2">
        <Button icon={Plus} disabled={!free} onClick={() => change({ ...draft, moves: [...draft.moves, { at_s: at, crop: Math.round(place * 1000) / 1000 }].sort((a, b) => a.at_s - b.at_s) })}>
          Another place from {clock(at)}
        </Button>
        {!auto && <Button onClick={() => change(part ? { ...draft, moves: draft.moves.map((m) => (m === part ? { ...m, crop: null } : m)) } : { ...draft, crop: null })}>{part && draft.crop !== null ? 'Go back to the place before' : 'Choose automatically'}</Button>}
      </div>
    </div>
  )
}
