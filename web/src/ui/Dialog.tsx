import { X } from 'lucide-react'
import { useEffect, useId, useRef, type ReactNode } from 'react'
import { Button, IconButton } from './Button'
import { cx } from './cx'
import { FormError } from './Field'

type Props = { title: string; onClose: () => void; children: ReactNode; side?: boolean; wide?: boolean | 'xl' }

/**
 * The browser's own modal dialog: focus stays inside, Escape closes it, and focus goes back to where it was.
 * Render it only while it is open. `side` makes it a drawer.
 */
export function Dialog({ title, onClose, children, side, wide }: Props) {
  const ref = useRef<HTMLDialogElement>(null)
  const pressedOutside = useRef(false)
  const id = useId()
  useEffect(() => {
    const dialog = ref.current!
    const before = document.activeElement
    dialog.showModal()
    return () => {
      dialog.close()
      if (before instanceof HTMLElement) before.focus()
    }
  }, [])
  return (
    // Clicking next to the dialog closes it. The keyboard's way is Escape, which arrives as onCancel
    // oxlint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-noninteractive-element-interactions
    <dialog
      ref={ref}
      aria-labelledby={id}
      onCancel={(e) => {
        if (e.target !== ref.current) return // a file picker inside also sends "cancel"
        e.preventDefault()
        onClose()
      }}
      onPointerDown={(e) => void (pressedOutside.current = e.target === ref.current)}
      onClick={(e) => e.target === ref.current && pressedOutside.current && onClose()}
      className={cx(
        'overflow-hidden border border-line bg-surface-1 text-text shadow-float',
        side
          ? 'animate-drawer m-0 ml-auto h-dvh max-h-none w-full max-w-xl border-y-0 border-r-0'
          : cx('animate-dialog m-auto w-[calc(100%-2rem)] rounded-panel', wide === 'xl' ? 'max-w-5xl' : wide ? 'max-w-2xl' : 'max-w-md'),
      )}
    >
      <div className={cx('flex flex-col', side ? 'h-full' : 'max-h-[85dvh]')}>
        <header className="flex items-center justify-between gap-4 border-b border-line py-3 pr-3 pl-5">
          <h2 id={id} className="text-lg">
            {title}
          </h2>
          <IconButton icon={X} label="Close" onClick={onClose} />
        </header>
        <div className="overflow-y-auto p-5">{children}</div>
      </div>
    </dialog>
  )
}

/** Asks before something that can't be undone, and names what will happen. */
export function Confirm({ title, children, action, busy, error, onConfirm, onClose }: {
  title: string
  children: ReactNode
  action: string
  busy?: boolean
  error?: unknown
  onConfirm: () => void
  onClose: () => void
}) {
  return (
    <Dialog title={title} onClose={onClose}>
      <div className="grid gap-5">
        <div className="text-text-2">{children}</div>
        <FormError error={error} />
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Keep</Button>
          <Button look="danger" busy={busy} onClick={onConfirm}>
            {action}
          </Button>
        </div>
      </div>
    </Dialog>
  )
}
