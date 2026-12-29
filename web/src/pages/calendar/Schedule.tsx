import { useMutation, useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { useState } from 'react'
import { api, get, type Schemas } from '@/api/client'
import { contentChanged, type Clip } from '@/lib/content'
import { clientQuery } from '@/lib/data'
import { dateTime } from '@/lib/format'
import { VISIBILITY } from '@/lib/posts'
import { useWorkspace } from '@/lib/session'
import { accountsQuery, PLATFORM, postingQuery, type Account } from '@/lib/social'
import { titleOf } from '@/pages/content/Clips'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { Checkbox, fieldError, FormError, Select } from '@/ui/Field'
import { Choice } from '@/ui/Filter'
import { Failure, Skeleton } from '@/ui/Page'
import { TestMode } from '@/ui/TestMode'
import { toast } from '@/ui/toast'
import { useWhen, When } from './When'

type To = Omit<Schemas['PostTo'], 'account_id'>
type Set = (values: Partial<To>) => void

function YouTube({ to, set }: { to: To; set: Set }) {
  return (
    <div className="grid gap-3">
      <Select label="Who can see it on YouTube" value={to.visibility ?? 'public'} onChange={(e) => set({ visibility: e.target.value as To['visibility'] })}>
        {['public', 'unlisted', 'private'].map((v) => <option key={v} value={v}>{VISIBILITY[v]}</option>)}
      </Select>
      <Checkbox label="Made for kids" checked={to.made_for_kids} onChange={(e) => set({ made_for_kids: e.target.checked })} />
    </div>
  )
}

/** TikTok's own rules for this form: nothing is chosen in advance, and only what the account allows can be chosen. */
function TikTok({ account, clip, to, set }: { account: Account; clip: Clip; to: To; set: Set }) {
  const { id } = useWorkspace()
  const allowed = useQuery(postingQuery(id, account.id))
  if (allowed.error) return <Failure error={allowed.error} retry={() => void allowed.refetch()} />
  if (!allowed.data) return <Skeleton rows={2} />
  const { visibility, longest_s, ...can } = allowed.data
  const ads = to.own_brand || to.paid_partnership
  return (
    <div className="grid gap-3">
      {longest_s !== null && clip.duration_s > longest_s && <p className="text-danger">This account may post at most {longest_s} seconds.</p>}
      <Select label="Who can see it on TikTok" required value={to.visibility ?? ''} onChange={(e) => set({ visibility: (e.target.value || null) as To['visibility'] })}>
        <option value="">Choose</option>
        {visibility.map((v) => <option key={v} value={v} disabled={v === 'SELF_ONLY' && to.paid_partnership}>{VISIBILITY[v]}</option>)}
      </Select>
      <fieldset className="grid gap-2">
        <legend className="mb-1.5 font-medium">Others may</legend>
        <Checkbox label="Comment" disabled={!can.comments} checked={to.comments} onChange={(e) => set({ comments: e.target.checked })} />
        <Checkbox label="Make a duet" disabled={!can.duet} checked={to.duet} onChange={(e) => set({ duet: e.target.checked })} />
        <Checkbox label="Stitch it" disabled={!can.stitch} checked={to.stitch} onChange={(e) => set({ stitch: e.target.checked })} />
      </fieldset>
      <fieldset className="grid gap-2">
        <legend className="mb-1.5 font-medium">It advertises</legend>
        <Checkbox label="The account's own brand" hint="TikTok labels it “Promotional content”." checked={to.own_brand} onChange={(e) => set({ own_brand: e.target.checked })} />
        <Checkbox label="Another brand, which pays for it" hint="TikTok labels it “Paid partnership”." disabled={to.visibility === 'SELF_ONLY'} checked={to.paid_partnership} onChange={(e) => set({ paid_partnership: e.target.checked })} />
      </fieldset>
      <p className="text-sm text-text-3">
        By posting, you agree to TikTok's {to.paid_partnership && <><a className="underline" href="https://www.tiktok.com/legal/page/global/bc-policy/en" target="_blank" rel="noreferrer">Branded Content Policy</a> and </>}
        <a className="underline" href="https://www.tiktok.com/legal/page/global/music-usage-confirmation/en" target="_blank" rel="noreferrer">Music Usage Confirmation</a>.{ads ? '' : ' It can take a few minutes until the video appears.'}
      </p>
    </div>
  )
}

export function ScheduleDialog({ clip, day, onClose }: { clip: Clip; day?: string; onClose: () => void }) {
  const { id } = useWorkspace()
  const client = useQuery(clientQuery(id, clip.client_id)).data
  const accounts = useQuery(accountsQuery(id, clip.client_id))
  return (
    <Dialog wide title={`Schedule “${titleOf(clip)}”`} onClose={onClose}>
      {accounts.error ? <Failure error={accounts.error} retry={() => void accounts.refetch()} /> : !client || !accounts.data ? <Skeleton rows={4} /> : (
        <Form clip={clip} day={day} zone={client.timezone} accounts={accounts.data.items} testing={accounts.data.test_mode} onClose={onClose} />
      )}
    </Dialog>
  )
}

function Form({ clip, day, zone: own, accounts, testing, onClose }: { clip: Clip; day?: string; zone: string | null; accounts: Account[]; testing: boolean; onClose: () => void }) {
  const { id, slug, org, can } = useWorkspace()
  const zone = own ?? org.timezone
  const when = useWhen(zone, undefined, day)
  const [now, setNow] = useState(false)
  const [chosen, setChosen] = useState<Record<string, To>>({})
  const save = useMutation({
    mutationFn: (at: string | null) =>
      get(api.POST('/api/v1/orgs/{org_id}/posts', {
        params: { path: { org_id: id } },
        body: { clip_id: clip.id, version: clip.version, publish_at: at, accounts: Object.entries(chosen).map(([account_id, to]) => ({ account_id, ...to })) },
      })),
    onSuccess: (_, at) => {
      toast.ok(at ? `Scheduled for ${dateTime(at, zone)}.` : 'It is being posted.')
      onClose()
    },
    onSettled: () => contentChanged(id),
  })
  const set = (a: Account) => (values: Partial<To>) => setChosen((c) => ({ ...c, [a.id]: { ...c[a.id]!, ...values } }))
  const toggle = (a: Account, on: boolean) =>
    setChosen((c) => (on ? { ...c, [a.id]: { visibility: a.platform === 'youtube' ? 'public' : null, made_for_kids: false, comments: false, duet: false, stitch: false, own_brand: false, paid_partnership: false } } : Object.fromEntries(Object.entries(c).filter(([k]) => k !== a.id))))
  if (!accounts.length) {
    return (
      <p className="text-text-2">
        This client has no connected account yet.{' '}
        {can('accounts.connect') ? <Link to="/w/$slug/clients/$clientId/accounts" params={{ slug, clientId: clip.client_id }} className="text-accent-text underline">Connect one</Link> : 'An account manager can connect one.'}
      </p>
    )
  }
  return (
    <form
      className="grid gap-6"
      onSubmit={(e) => {
        e.preventDefault()
        if (!save.isPending) save.mutate(now ? null : when.iso())
      }}
    >
      {testing && <div className="-mb-5"><TestMode /></div>}
      <fieldset className="grid gap-4">
        <legend className="mb-3 font-medium">Where</legend>
        {accounts.map((a) => {
          const to = chosen[a.id]
          const error = fieldError(save.error, a.id)
          return (
            <div key={a.id} className="grid gap-3">
              <Checkbox label={a.display_name} hint={a.status === 'connected' ? PLATFORM[a.platform] : `${PLATFORM[a.platform]}, has to be connected again`} disabled={a.status !== 'connected'} checked={!!to} onChange={(e) => toggle(a, e.target.checked)} />
              {error && <p role="alert" className="pl-7.5 text-danger">{error}</p>}
              {to && a.platform === 'youtube' && <div className="ml-7.5 rounded-control border border-line p-4"><YouTube to={to} set={set(a)} /></div>}
              {to && a.platform === 'tiktok' && <div className="ml-7.5 rounded-control border border-line p-4"><TikTok account={a} clip={clip} to={to} set={set(a)} /></div>}
            </div>
          )
        })}
      </fieldset>
      <div className="grid gap-3">
        {can('posts.publish') && (
          <div className="justify-self-start">
            <Choice label="When" value={now ? 'now' : 'later'} options={[{ value: 'later', label: 'At a time' }, { value: 'now', label: 'Now' }]} onChange={(v) => setNow(v === 'now')} />
          </div>
        )}
        {!now && <When when={when} error={fieldError(save.error, 'publish_at')} />}
      </div>
      <p className="text-text-2">The texts are the ones that were approved. To change them, edit the clip, and it goes through approval again.</p>
      <FormError error={save.error} shown={['publish_at', ...accounts.map((a) => a.id)]} />
      <div className="flex justify-end gap-2">
        <Button onClick={onClose}>Cancel</Button>
        <Button type="submit" look="primary" disabled={!Object.keys(chosen).length} busy={save.isPending}>{now ? 'Post now' : 'Schedule'}</Button>
      </div>
    </form>
  )
}
