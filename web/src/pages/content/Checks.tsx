import { useQuery } from '@tanstack/react-query'
import { CircleCheck, TriangleAlert } from 'lucide-react'
import { checksQuery, type Clip } from '@/lib/content'
import { useWorkspace } from '@/lib/session'

/** Reminders for the newest finished version. They never stop anybody: a person decides. */
export function Checks({ clip }: { clip: Clip }) {
  const { id } = useWorkspace()
  const found = useQuery({ ...checksQuery(id, clip.id, clip.version), enabled: clip.version > 0 }).data
  if (!found) return null
  const { items } = found
  return (
    <section aria-label="Before it goes out" className="grid gap-3 rounded-control border border-line bg-canvas p-4">
      <h3 className="font-medium">Before it goes out</h3>
      {items.length ? (
        <ul className="grid gap-2">
          {items.map((c) => (
            <li key={c.text} className="flex gap-2.5">
              <TriangleAlert size={16} aria-hidden className="mt-0.5 shrink-0 text-warning" />
              <span className="min-w-0 break-words">{c.text}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="flex items-center gap-2.5"><CircleCheck size={16} aria-hidden className="text-success" /> Nothing stands out.</p>
      )}
      <p className="text-sm text-text-3">Found automatically, so something can be missing. It does not tell whether music, pictures and claims may be used.</p>
    </section>
  )
}
