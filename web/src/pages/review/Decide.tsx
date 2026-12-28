import { useQuery } from '@tanstack/react-query'
import { Check, Pencil, Send, ThumbsDown, Undo2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { Clip } from '@/lib/content'
import { clientQuery } from '@/lib/data'
import { ago, dateTime } from '@/lib/format'
import { DECIDED, requestsQuery, type Request } from '@/lib/review'
import { useWorkspace } from '@/lib/session'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { FormError, TextArea } from '@/ui/Field'
import { toast } from '@/ui/toast'
import { useReview } from './actions'
import { ToClient } from './SendToClient'

type No = 'changes_requested' | 'rejected'
const NO: Record<No, { title: string; label: string; action: string; done: string }> = {
  changes_requested: { title: 'Request changes', label: 'What should change?', action: 'Request changes', done: 'Changes requested.' },
  rejected: { title: 'Reject this clip?', label: 'Why?', action: 'Reject', done: 'The clip was rejected.' },
}

/** Keys work as long as nobody is typing, and nothing is open on top. */
export function useKeys(keys: Record<string, (() => void) | undefined>) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey || e.repeat || document.querySelector('dialog[open], [role=menu]')) return
      if (e.target instanceof HTMLElement && e.target.closest('input:not([type=checkbox]), textarea, select, [contenteditable]')) return
      const act = keys[e.key.toLowerCase()]
      if (!act) return
      e.preventDefault()
      act()
    }
    addEventListener('keydown', onKey)
    return () => removeEventListener('keydown', onKey)
  })
}

/** The next step of this clip, for those who may take it. */
export function Decide({ clip, next }: { clip: Clip; next: () => void }) {
  const { id, can } = useWorkspace()
  const requests = useQuery(requestsQuery(id, clip.id)).data
  const open = requests?.find((r) => r.status === 'pending')
  const { ask, withdraw, decide } = useReview(clip)
  const [saying, setSaying] = useState<No | 'ask' | null>(null)
  const policy = useQuery(clientQuery(id, clip.client_id)).data?.approval_policy
  const deciding = can('review.internal') && open?.stage === 'internal'
  const approve = () =>
    open && !decide.isPending && decide.mutate({ request: open, decision: 'approved' }, {
      onSuccess: () => {
        toast.ok('Approved.')
        next()
      },
      onError: toast.bad,
    })
  useKeys(deciding ? { a: approve, c: () => setSaying('changes_requested') } : {})
  if (!requests || !policy) return null

  const may = policy.internal && clip.version > 0 && clip.render_status === 'ready' && ['draft', 'changes_requested', 'rejected'].includes(clip.review_status)
  const close = () => {
    setSaying(null)
    decide.reset()
    ask.reset()
  }
  const busy = ask.isPending || decide.isPending
  const said = (form: HTMLFormElement) => {
    const text = String(new FormData(form).get('text')).trim()
    if (saying === 'ask') {
      ask.mutate(text, {
        onSuccess: () => {
          close()
          toast.ok('Sent for review.')
        },
      })
    } else if (saying && open) {
      decide.mutate({ request: open, decision: saying, reason: text }, {
        onSuccess: () => {
          close()
          toast.ok(NO[saying].done)
          next()
        },
      })
    }
  }
  return (
    <div className="grid gap-4">
      {open && (
        <p className="text-text-2">
          <span className="font-medium text-text">{open.requested_by}</span> {open.stage === 'client' ? 'sent it to the client' : 'asked for a review'} {ago(open.created_at)}.
          {open.note && <span className="mt-1 block break-words whitespace-pre-wrap text-text">{open.note}</span>}
        </p>
      )}
      <div className="flex flex-wrap gap-2 empty:hidden">
        {deciding && (
          <>
            <Button look="primary" icon={Check} busy={decide.isPending && !saying} onClick={approve} aria-keyshortcuts="a">Approve</Button>
            <Button icon={Pencil} onClick={() => setSaying('changes_requested')} aria-keyshortcuts="c">Request changes</Button>
            <Button look="danger" icon={ThumbsDown} onClick={() => setSaying('rejected')}>Reject</Button>
          </>
        )}
        {open?.stage === 'internal' && can('clips.edit') && <Button look="ghost" icon={Undo2} busy={withdraw.isPending} onClick={() => withdraw.mutate(open.id, { onSuccess: () => toast.ok('The request was taken back.') })}>Take back</Button>}
        {may && can('clips.edit') && <Button look="primary" icon={Send} onClick={() => setSaying('ask')}>Send for review</Button>}
      </div>
      {open?.stage === 'internal' && !deciding && <p className="text-text-2">Someone who reviews clips decides next.</p>}
      <ToClient clip={clip} />
      {saying && (
        <Dialog title={saying === 'ask' ? 'Send for review' : NO[saying].title} onClose={close}>
          <form
            className="grid gap-5"
            onSubmit={(e) => {
              e.preventDefault()
              if (!busy) said(e.currentTarget)
            }}
          >
            {saying === 'ask' ? (
              <TextArea name="text" label="Note for the reviewer" optional maxLength={2000} hint={`They decide about version ${clip.version}. If you edit the clip again, you have to send it again.`} />
            ) : (
              <TextArea name="text" label={NO[saying].label} required maxLength={2000} rows={4} />
            )}
            <FormError error={ask.error ?? decide.error} />
            <div className="flex justify-end gap-2">
              <Button onClick={close}>Cancel</Button>
              <Button type="submit" look={saying === 'rejected' ? 'danger' : 'primary'} busy={busy}>{saying === 'ask' ? 'Send' : NO[saying].action}</Button>
            </div>
          </form>
        </Dialog>
      )}
    </div>
  )
}

const stageName = (r: Request) => (r.stage === 'client' ? 'client approval' : 'review')

/** Who asked and decided what, about which version. */
export function Record({ clip }: { clip: Clip }) {
  const { id, org } = useWorkspace()
  const requests = useQuery(requestsQuery(id, clip.id)).data ?? []
  if (!requests.length) return <p className="text-text-2">Nobody has asked for a review yet.</p>
  return (
    <ol className="grid gap-4">
      {requests.map((r) => (
        <li key={r.id} className="grid gap-0.5">
          <p className="font-medium">
            Version {r.version}: {r.decision ? `${r.decision.on_behalf_of ?? r.decision.by} ${DECIDED[r.decision.decision]}${r.stage === 'client' ? ' for the client' : ''}` : `${stageName(r)} ${DECIDED[r.status]}`}
          </p>
          {r.decision?.reason && <p className="break-words whitespace-pre-wrap">{r.decision.reason}</p>}
          {r.decision?.on_behalf_of && <p className="text-sm text-text-2">Written down by {r.decision.by}</p>}
          <p className="text-sm text-text-3">{r.decision ? dateTime(r.decision.at, org.timezone) : `${r.requested_by} asked, ${dateTime(r.created_at, org.timezone)}`}</p>
        </li>
      ))}
    </ol>
  )
}
