import { Plus, X } from 'lucide-react'
import { useEffect, useRef } from 'react'
import { room, type Draft, type Editing } from '@/lib/editing'
import { Button, IconButton } from '@/ui/Button'
import { cx } from '@/ui/cx'
import { clock } from './Timeline'

/** What is said, line by line. Lines outside of the clip stay as they are, for when it gets longer again. */
export function Lines({ editing, draft, now, seek, change }: { editing: Editing; draft: Draft; now: number; seek: (t: number) => void; change: (d: Draft) => void }) {
  const list = useRef<HTMLOListElement>(null)
  const added = useRef(false)
  const copy = editing.work_copy
  const last = Math.min(copy?.end_s ?? draft.end, draft.end)
  const free = now >= draft.start - 0.05 && now < draft.end ? room(draft.lines, Math.round(now * 10) / 10, last) : null
  const shown = draft.lines.filter((l) => l.end_s > draft.start && l.start_s < draft.end)
  const set = (start: number, text: string | null) =>
    change({ ...draft, lines: text === null ? draft.lines.filter((l) => l.start_s !== start) : draft.lines.map((l) => (l.start_s === start ? { ...l, text } : l)) })

  useEffect(() => {
    if (!added.current) return
    added.current = false
    list.current?.querySelector<HTMLInputElement>('input[data-empty=true]')?.focus()
  })
  return (
    <div className="grid gap-3">
      {shown.length ? (
        <ol ref={list} className="grid max-h-[46dvh] gap-1.5 overflow-y-auto p-1">
          {shown.map((l) => (
            <li key={l.start_s} className={cx('flex items-center gap-1.5 rounded-control pl-1', now >= l.start_s && now < l.end_s && 'bg-surface-3')}>
              <button type="button" onClick={() => seek(l.start_s)} aria-label={`Go to ${clock(l.start_s)}`} className="tabular w-14 shrink-0 py-2 text-left text-sm text-text-3 hover:text-text">
                {clock(l.start_s)}
              </button>
              <input
                aria-label={`Caption at ${clock(l.start_s)}`}
                data-empty={!l.text}
                value={l.text}
                maxLength={200}
                onFocus={() => (now < l.start_s || now >= l.end_s) && seek(l.start_s)}
                onChange={(e) => set(l.start_s, e.target.value)}
                className="h-9 min-w-0 grow rounded-control border border-line-strong bg-canvas px-2.5 max-md:h-11 max-md:text-lg"
              />
              <IconButton icon={X} label={`Remove the caption at ${clock(l.start_s)}`} onClick={() => set(l.start_s, null)} />
            </li>
          ))}
        </ol>
      ) : (
        <p className="text-text-3">No speech was recognised in this part. You can add lines yourself.</p>
      )}
      <Button
        icon={Plus}
        disabled={!free}
        onClick={() => {
          added.current = true
          change({ ...draft, lines: [...draft.lines, { ...free!, text: '' }].sort((a, b) => a.start_s - b.start_s) })
        }}
        className="justify-self-start"
      >
        Add a line at {clock(now)}
      </Button>
    </div>
  )
}
