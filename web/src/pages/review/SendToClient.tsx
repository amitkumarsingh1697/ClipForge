import { useMutation, useQuery } from '@tanstack/react-query'
import { Copy, Link2Off, Phone, Send } from 'lucide-react'
import { useState } from 'react'
import { api, get } from '@/api/client'
import { clipQuery, contentChanged, type Clip } from '@/lib/content'
import { clientQuery } from '@/lib/data'
import { ago, date, plural } from '@/lib/format'
import { queryClient } from '@/lib/query'
import { linksQuery, type ApprovalLink } from '@/lib/review'
import { useWorkspace } from '@/lib/session'
import { Button, IconButton } from '@/ui/Button'
import { Confirm, Dialog } from '@/ui/Dialog'
import { fieldError, FormError, Select, TextArea, TextField, values } from '@/ui/Field'
import { Status } from '@/ui/Status'
import { toast } from '@/ui/toast'

const LINK: Record<ApprovalLink['status'], Parameters<typeof Status>[0]> = {
  open: { tone: 'wait', children: 'Waiting for an answer' },
  done: { tone: 'good', children: 'Answered' },
  expired: { tone: 'off', children: 'Expired' },
  revoked: { tone: 'off', children: 'Withdrawn' },
}

const linksChanged = (id: string) => queryClient.invalidateQueries({ queryKey: ['org', id, 'links'] })
const copy = (url: string) => void navigator.clipboard.writeText(url).then(() => toast.ok('Copied.'), () => toast.bad('The browser did not allow copying.'))

/** An email with a link to these clips, for one person. */
export function SendDialog({ clientId, clips, onClose, onSent }: { clientId: string; clips: Pick<Clip, 'id' | 'version'>[]; onClose: () => void; onSent?: () => void }) {
  const { id, org } = useWorkspace()
  const last = useQuery(linksQuery(id, { client_id: clientId })).data
  const send = useMutation({
    mutationFn: (v: Record<string, string>) =>
      get(api.POST('/api/v1/orgs/{org_id}/clients/{client_id}/approval-links', {
        params: { path: { org_id: id, client_id: clientId } },
        body: { clips: clips.map((c) => ({ clip_id: c.id, version: c.version })), reviewer_name: v.name!, reviewer_email: v.email!, note: v.note?.trim() || null, days: Number(v.days) },
      })),
    onSuccess: () => {
      onSent?.()
      void linksChanged(id)
    },
    onSettled: () => contentChanged(id),
  })
  if (!last) return null
  if (send.data) {
    const { link, url } = send.data
    return (
      <Dialog title="Sent to the client" onClose={onClose}>
        <div className="grid gap-5">
          <p>{link.reviewer_name} gets an email at {link.reviewer_email}. The link works until {date(link.expires_at, org.timezone)}.</p>
          <div className="flex items-end gap-2">
            <div className="grow"><TextField label="The link" readOnly value={url} onFocus={(e) => e.target.select()} hint="You can also send it yourself, for example in a chat. It is shown only now." /></div>
            <IconButton icon={Copy} label="Copy the link" className="mb-6.5 h-10!" onClick={() => copy(url)} />
          </div>
          <Button look="primary" className="justify-self-end" onClick={onClose}>Done</Button>
        </div>
      </Dialog>
    )
  }
  return (
    <Dialog title={clips.length === 1 ? 'Send to the client' : `Send ${plural(clips.length, 'clip')} to the client`} onClose={onClose}>
      <form
        className="grid gap-5"
        onSubmit={(e) => {
          e.preventDefault()
          if (!send.isPending) send.mutate(values(e.currentTarget))
        }}
      >
        <TextField label="Name" name="name" required maxLength={80} defaultValue={last[0]?.reviewer_name} error={fieldError(send.error, 'reviewer_name')} />
        <TextField label="Email" name="email" type="email" required maxLength={200} defaultValue={last[0]?.reviewer_email} error={fieldError(send.error, 'reviewer_email')} hint="They need no account. Before the first answer they enter a code from this mailbox." />
        <TextArea label="Message" name="note" optional maxLength={2000} hint="Shown above the clips." />
        <Select label="The link works for" name="days" defaultValue="7">
          {[3, 7, 14, 30].map((d) => (
            <option key={d} value={d}>{d} days</option>
          ))}
        </Select>
        <FormError error={send.error} shown={['reviewer_name', 'reviewer_email']} />
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" look="primary" busy={send.isPending}>Send</Button>
        </div>
      </form>
    </Dialog>
  )
}

/** The client answered on the phone or in a chat. */
function WriteDown({ clip, onClose }: { clip: Clip; onClose: () => void }) {
  const { id } = useWorkspace()
  const save = useMutation({
    mutationFn: (v: Record<string, string>) =>
      get(api.POST('/api/v1/orgs/{org_id}/clips/{clip_id}/client-decision', {
        params: { path: { org_id: id, clip_id: clip.id } },
        body: { version: clip.version, decision: v.decision as 'approved' | 'changes_requested' | 'rejected', on_behalf_of: v.who!, reason: v.reason! },
      })),
    onSuccess: (now) => {
      queryClient.setQueryData(clipQuery(id, clip.id).queryKey, now)
      toast.ok('Saved.')
      onClose()
    },
    onSettled: () => Promise.all([contentChanged(id), linksChanged(id)]),
  })
  return (
    <Dialog title="Write down their answer" onClose={onClose}>
      <form
        className="grid gap-5"
        onSubmit={(e) => {
          e.preventDefault()
          if (!save.isPending) save.mutate(values(e.currentTarget))
        }}
      >
        <p className="text-text-2">For an answer you got on the phone or in a chat. The history shows that you wrote it down.</p>
        <Select label="Answer" name="decision" defaultValue="approved">
          <option value="approved">Approved</option>
          <option value="changes_requested">Changes requested</option>
          <option value="rejected">Rejected</option>
        </Select>
        <TextField label="Who said it" name="who" required maxLength={80} error={fieldError(save.error, 'on_behalf_of')} />
        <TextArea label="What they said, when and how" name="reason" required maxLength={2000} rows={3} />
        <FormError error={save.error} shown={['on_behalf_of']} />
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" look="primary" busy={save.isPending}>Save</Button>
        </div>
      </form>
    </Dialog>
  )
}

/** The client's part of the review: sending, who was asked, and their answer. */
export function ToClient({ clip }: { clip: Clip }) {
  const { id, org, can } = useWorkspace()
  const policy = useQuery(clientQuery(id, clip.client_id)).data?.approval_policy
  const links = useQuery(linksQuery(id, { clip_id: clip.id })).data ?? []
  const [doing, setDoing] = useState<'send' | 'write' | null>(null)
  const [revoking, setRevoking] = useState<ApprovalLink | null>(null)
  const revoke = useMutation({
    mutationFn: (link_id: string) => get(api.DELETE('/api/v1/orgs/{org_id}/approval-links/{link_id}', { params: { path: { org_id: id, link_id } } })),
    onSuccess: () => setRevoking(null),
    onSettled: () => linksChanged(id),
  })
  if (!policy?.client || !clip.version || clip.render_status !== 'ready') return null
  const asked = clip.review_status === 'client_review'
  const ready = asked || clip.review_status === 'internal_approved' || (!policy.internal && ['draft', 'changes_requested', 'rejected'].includes(clip.review_status))
  const may = can('clients.manage', 'posts.schedule')
  if (!ready && !links.length) return null
  return (
    <div className="grid gap-4 border-t border-line pt-4 first:border-0 first:pt-0">
      {ready && !asked && <p className="text-text-2">{may ? 'The client decides next.' : 'An account or content manager sends it to the client next.'}</p>}
      {ready && may && (
        <div className="flex flex-wrap gap-2">
          <Button look={asked ? 'secondary' : 'primary'} icon={Send} onClick={() => setDoing('send')}>{asked ? 'Send another link' : 'Send to the client'}</Button>
          <Button look="ghost" icon={Phone} onClick={() => setDoing('write')}>Write down their answer</Button>
        </div>
      )}
      {links.length > 0 && (
        <ul aria-label="Links for the client" className="grid gap-3">
          {links.map((l) => (
            <li key={l.id} className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <p className="truncate font-medium" title={l.reviewer_email}>{l.reviewer_name}</p>
                <Status {...LINK[l.status]} />
                <p className="text-sm text-text-3">
                  Sent {ago(l.created_at)}, {l.opened_at ? `first opened ${ago(l.opened_at)}` : 'not opened yet'}{l.status === 'open' && `, works until ${date(l.expires_at, org.timezone)}`}
                </p>
              </div>
              {may && l.status === 'open' && <IconButton icon={Link2Off} label={`Withdraw the link for ${l.reviewer_name}`} onClick={() => setRevoking(l)} />}
            </li>
          ))}
        </ul>
      )}
      {doing === 'send' && <SendDialog clientId={clip.client_id} clips={[clip]} onClose={() => setDoing(null)} />}
      {doing === 'write' && <WriteDown clip={clip} onClose={() => setDoing(null)} />}
      {revoking && (
        <Confirm title="Withdraw this link?" action="Withdraw" busy={revoke.isPending} error={revoke.error} onClose={() => setRevoking(null)} onConfirm={() => revoke.mutate(revoking.id)}>
          {revoking.reviewer_name} can't open it any more. It covers {plural(revoking.clips, 'clip')}. What they already decided stays.
        </Confirm>
      )}
    </div>
  )
}
