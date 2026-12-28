import { Link } from '@tanstack/react-router'
import { ChevronDown, X } from 'lucide-react'
import { useState } from 'react'
import { plural, size } from '@/lib/format'
import { removeUpload, retryUpload, useUploads, type Upload } from '@/lib/uploads'
import { Button, IconButton } from '@/ui/Button'
import { cx } from '@/ui/cx'
import { Progress } from '@/ui/Progress'

function says(u: Upload) {
  if (u.state === 'failed') return u.error ?? 'Failed'
  if (u.state === 'waiting') return 'Waiting for the upload before it'
  if (u.state === 'finishing') return 'Checking the file'
  if (u.state === 'done') return 'Uploaded. The search for the best moments has started'
  return u.offline ? 'No connection. It goes on by itself' : `${size(u.sent)} of ${size(u.file.size)}`
}

/** Uploads go on while people move through the app, so they are shown on every page. */
export function UploadTray() {
  const all = useUploads()
  const [open, setOpen] = useState(true)
  if (!all.length) return null
  const going = all.filter((u) => u.state !== 'done' && u.state !== 'failed')
  const failed = all.filter((u) => u.state === 'failed').length
  const title = going.length ? `Uploading ${plural(going.length, 'video')}` : failed ? `${plural(failed, 'upload')} failed` : 'Uploads finished'
  return (
    <section aria-label="Uploads" className="animate-dialog fixed right-4 bottom-4 z-40 w-88 max-w-[calc(100vw-2rem)] rounded-panel border border-line bg-surface-2 shadow-float max-md:bottom-18">
      <header className="flex items-center gap-1 py-1.5 pr-1.5 pl-4">
        <h2 role="status" className="grow font-sans text-base font-medium tracking-normal">{title}</h2>
        <button type="button" aria-expanded={open} aria-label="Details of the uploads" onClick={() => setOpen(!open)} className="flex size-9 items-center justify-center rounded-control text-text-2 hover:bg-surface-3 hover:text-text">
          <ChevronDown size={18} className={cx('transition-transform', !open && 'rotate-180')} aria-hidden />
        </button>
        {!going.length && <IconButton icon={X} label="Close uploads" onClick={() => all.forEach((u) => void removeUpload(u.key))} />}
      </header>
      {open && (
        <ul className="max-h-72 divide-y divide-line overflow-y-auto border-t border-line">
          {all.map((u) => (
            <li key={u.key} className="grid gap-1.5 px-4 py-3">
              <div className="flex items-center gap-2">
                <Link to="/w/$slug/projects/$projectId" params={{ slug: u.slug, projectId: u.projectId }} title={u.project} className="min-w-0 grow truncate font-medium hover:underline">
                  {u.file.name}
                </Link>
                {u.state === 'failed' && <Button look="ghost" className="h-7!" onClick={() => retryUpload(u.key)}>Try again</Button>}
                {u.state !== 'done' && u.state !== 'finishing' && <IconButton icon={X} label={`Cancel ${u.file.name}`} className="size-7!" onClick={() => void removeUpload(u.key)} />}
              </div>
              {(u.state === 'sending' || u.state === 'finishing') && <Progress label={`Upload of ${u.file.name}`} share={u.sent / u.file.size} />}
              <p className={cx('tabular text-sm', u.state === 'failed' ? 'text-danger' : 'text-text-3')}>{says(u)}</p>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
