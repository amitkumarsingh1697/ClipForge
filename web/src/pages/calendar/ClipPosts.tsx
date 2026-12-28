import { useQuery } from '@tanstack/react-query'
import { CalendarPlus } from 'lucide-react'
import { useState } from 'react'
import type { Clip } from '@/lib/content'
import { dateTime } from '@/lib/format'
import { postsQuery, type Post } from '@/lib/posts'
import { useWorkspace } from '@/lib/session'
import { PLATFORM } from '@/lib/social'
import { Button } from '@/ui/Button'
import { PostDialog, PostState, useZone } from './PostView'
import { ScheduleDialog } from './Schedule'

/** Where a clip is posted, or will be. */
export function ClipPosts({ clip }: { clip: Clip }) {
  const { id, can } = useWorkspace()
  const zone = useZone(clip.client_id)
  const posts = useQuery(postsQuery(id, { clip_id: clip.id })).data?.items ?? []
  const [planning, setPlanning] = useState(false)
  const [open, setOpen] = useState<Post | null>(null)
  const may = can('posts.schedule') && clip.review_status === 'approved' && clip.render_status === 'ready'
  if (!may && !posts.length) return null
  return (
    <section aria-label="Posts" className="grid gap-3 border-t border-line pt-4">
      {posts.length > 0 && (
        <ul className="grid gap-1">
          {posts.map((p) => (
            <li key={p.id}>
              <button type="button" onClick={() => setOpen(p)} className="grid w-full grid-cols-[minmax(0,1fr)_auto] gap-x-4 rounded-control px-2 py-1.5 text-left hover:bg-surface-2">
                <span className="truncate">{PLATFORM[p.platform]}, {p.account}</span>
                <PostState post={p} />
                <span className="text-sm text-text-3">{dateTime(p.at, zone)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {may && <Button look={posts.length ? 'secondary' : 'primary'} icon={CalendarPlus} onClick={() => setPlanning(true)} className="justify-self-start">{posts.length ? 'Schedule on more accounts' : 'Schedule'}</Button>}
      {planning && <ScheduleDialog clip={clip} onClose={() => setPlanning(false)} />}
      {open && <PostDialog post={posts.find((p) => p.id === open.id) ?? open} onClose={() => setOpen(null)} />}
    </section>
  )
}
