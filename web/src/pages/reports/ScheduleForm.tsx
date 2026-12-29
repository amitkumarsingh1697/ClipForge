import { useMutation, useQuery } from '@tanstack/react-query'
import { Plus, X } from 'lucide-react'
import { useState } from 'react'
import { api, get, type Schemas } from '@/api/client'
import { campaignsQuery } from '@/lib/campaigns'
import { brandsQuery } from '@/lib/content'
import { clientsQuery } from '@/lib/data'
import { queryClient } from '@/lib/query'
import { useWorkspace } from '@/lib/session'
import { PLATFORM } from '@/lib/social'
import { Button, IconButton } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { Checkbox, fieldError, FormError, Select, TextArea, TextField } from '@/ui/Field'

type Schedule = Schemas['ScheduleOut']
const TITLE = { week: 'Weekly report', month: 'Monthly report' }
const MOST = 10

export function ScheduleForm({ schedule: old, clientId, onClose }: { schedule?: Schedule; clientId?: string; onClose: () => void }) {
  const { id } = useWorkspace()
  const clients = useQuery(clientsQuery(id)).data ?? []
  const [chosen, setChosen] = useState(old?.client_id ?? clientId ?? '')
  const client = chosen || clients[0]?.id || ''
  const [every, setEvery] = useState<Schedule['every']>(old?.every ?? 'week')
  const [title, setTitle] = useState<string | null>(old?.title ?? null)
  const [send, setSend] = useState(old?.send ?? false)
  const [people, setPeople] = useState(() => (old?.recipients.length ? old.recipients : [{ name: '', email: '' }]).map((p, key) => ({ ...p, key })))
  const change = (key: number, value: Partial<Schemas['Recipient']>) => setPeople((all) => all.map((p) => (p.key === key ? { ...p, ...value } : p)))
  const brands = useQuery({ ...brandsQuery(id, client), enabled: !!client })
  const campaigns = useQuery({ ...campaignsQuery(id, { client_id: client, limit: 100 }), enabled: !!client })
  const save = useMutation({
    mutationFn: (form: FormData) => {
      const text = (name: string) => String(form.get(name) ?? '').trim() || null
      const body = {
        every, send, title: text('title')!, note: text('note'), campaign_id: text('campaign'), platform: text('platform') as Schedule['platform'],
        brand_id: form.has('brand') ? text('brand') : (old?.brand_id ?? null),
        recipients: send ? people.map(({ name, email }) => ({ name, email })) : (old?.recipients ?? []),
      }
      return get(old
        ? api.PATCH('/api/v1/orgs/{org_id}/report-schedules/{report_schedule_id}', { params: { path: { org_id: id, report_schedule_id: old.id } }, body })
        : api.POST('/api/v1/orgs/{org_id}/report-schedules', { params: { path: { org_id: id } }, body: { ...body, client_id: client } }))
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['org', id, 'report-schedules'] })
      onClose()
    },
  })
  const loading = !!client && (brands.isPending || campaigns.isPending) // a choice that is not in its list yet would be lost
  return (
    <Dialog wide title={old ? 'Change the regular report' : 'New regular report'} onClose={onClose}>
      <form
        className="grid gap-5"
        onSubmit={(e) => {
          e.preventDefault()
          if (!save.isPending && !loading) save.mutate(new FormData(e.currentTarget))
        }}
      >
        <div className="grid gap-5 sm:grid-cols-2">
          <Select label="Client" value={client} disabled={!!old} onChange={(e) => setChosen(e.target.value)}>
            {clients.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </Select>
          <Select label="How often" value={every} onChange={(e) => setEvery(e.target.value as Schedule['every'])} hint="It is made at 8:00 on the client's clock.">
            <option value="week">Every Monday, about the last week</option>
            <option value="month">On the 1st, about the last month</option>
          </Select>
          <Select key={`c${client}${campaigns.isPending}`} label="Campaign" name="campaign" defaultValue={old?.campaign_id ?? ''}>
            <option value="">All posts</option>
            {campaigns.data?.items.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </Select>
          <Select label="Platform" name="platform" defaultValue={old?.platform ?? ''}>
            <option value="">All platforms</option>
            {Object.entries(PLATFORM).map(([value, name]) => <option key={value} value={value}>{name}</option>)}
          </Select>
          <TextField label="Title" name="title" required maxLength={80} value={title ?? TITLE[every]} onChange={(e) => setTitle(e.target.value)} error={fieldError(save.error, 'title')} />
          {(brands.data?.length ?? 0) > 1 && (
            <Select key={`b${client}`} label="Look" name="brand" defaultValue={old?.brand_id ?? ''} hint="Whose logo and colour the report has.">
              <option value="">The campaign's brand, or the first one</option>
              {brands.data!.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
            </Select>
          )}
        </div>
        <TextArea label="Your words to the client" name="note" optional maxLength={2000} defaultValue={old?.note ?? ''} hint="They stand at the top of every one of these reports." />
        <Checkbox
          label="Email it to the client by itself"
          checked={send}
          onChange={(e) => setSend(e.target.checked)}
          hint="Only when it is complete. If a number is missing or nothing was posted, it waits for you. Instagram's numbers can be two days late."
        />
        {send && (
          <fieldset className="grid gap-3">
            <legend className="mb-2 font-medium">Who gets it</legend>
            {people.map((p, i) => (
              <div key={p.key} className="flex items-end gap-2">
                <div className="grid grow gap-3 sm:grid-cols-2">
                  <TextField label={`Name ${i + 1}`} required maxLength={80} value={p.name} onChange={(e) => change(p.key, { name: e.target.value })} />
                  <TextField label={`Email ${i + 1}`} type="email" required maxLength={200} value={p.email} onChange={(e) => change(p.key, { email: e.target.value })} />
                </div>
                {people.length > 1 && <IconButton icon={X} label={`Remove person ${i + 1}`} className="h-10!" onClick={() => setPeople(people.filter((x) => x !== p))} />}
              </div>
            ))}
            {people.length < MOST && (
              <Button icon={Plus} className="justify-self-start" onClick={() => setPeople([...people, { name: '', email: '', key: Math.max(...people.map((p) => p.key)) + 1 }])}>
                Add a person
              </Button>
            )}
          </fieldset>
        )}
        <FormError error={save.error} shown={['title']} />
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" look="primary" busy={save.isPending} disabled={loading}>Save</Button>
        </div>
      </form>
    </Dialog>
  )
}
