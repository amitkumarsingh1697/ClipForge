import { CircleAlert, CircleCheck, X } from 'lucide-react'
import { useSyncExternalStore } from 'react'
import { cx } from './cx'

type Toast = { id: number; text: string; bad: boolean; undo?: () => void }
let toasts: Toast[] = []
let next = 1
const listeners = new Set<() => void>()

function set(list: Toast[]) {
  toasts = list
  for (const tell of listeners) tell()
}
const close = (id: number) => set(toasts.filter((t) => t.id !== id))

function show(text: string, bad = false, undo?: () => void) {
  const id = next++
  set([...toasts.slice(-2), { id, text, bad, undo }])
  setTimeout(() => close(id), bad || undo ? 10_000 : 5000)
}
export const toast = {
  ok: (text: string) => show(text),
  undo: (text: string, undo: () => void) => show(text, false, undo),
  bad: (e: unknown) => show(e instanceof Error ? e.message : String(e), true),
}

/** The region is always there, because screen readers only announce changes to a region they already know. */
export function Toasts() {
  const list = useSyncExternalStore((fn) => {
    listeners.add(fn)
    return () => listeners.delete(fn)
  }, () => toasts)
  return (
    <div role="status" aria-live="polite" className="pointer-events-none fixed right-4 bottom-4 z-60 grid gap-2 max-md:bottom-20 max-md:left-4">
      {list.map((t) => (
        <div key={t.id} className="animate-dialog pointer-events-auto flex max-w-sm items-start gap-2.5 rounded-panel border border-line bg-surface-3 py-2.5 pr-2 pl-3.5 shadow-float">
          {t.bad ? <CircleAlert size={18} className="mt-0.5 shrink-0 text-danger" aria-hidden /> : <CircleCheck size={18} className="mt-0.5 shrink-0 text-success" aria-hidden />}
          <p className={cx('grow', t.bad && 'text-danger')}>{t.text}</p>
          {t.undo && (
            <button
              type="button"
              onClick={() => {
                close(t.id)
                t.undo!()
              }}
              className="rounded-control px-1.5 font-medium text-accent-text underline"
            >
              Undo
            </button>
          )}
          <button type="button" aria-label="Close message" onClick={() => close(t.id)} className="rounded-control p-1 text-text-3 hover:text-text">
            <X size={14} aria-hidden />
          </button>
        </div>
      ))}
    </div>
  )
}
