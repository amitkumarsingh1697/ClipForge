import { useMutation, useQuery } from '@tanstack/react-query'
import { useNavigate } from '@tanstack/react-router'
import { useState } from 'react'
import { api, get, type Schemas } from '@/api/client'
import { campaignsQuery } from '@/lib/campaigns'
import { brandsQuery } from '@/lib/content'
import { clientsQuery } from '@/lib/data'
import { queryClient } from '@/lib/query'
import { lastPeriod, type Period } from '@/lib/reports'
import { useWorkspace } from '@/lib/session'
import { PLATFORM } from '@/lib/social'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { fieldError, FormError, Select, TextArea, TextField } from '@/ui/Field'

type Platform = NonNullable<Schemas['NewReport']['platform']>

export function ReportForm({ clientId, onClose }: { clientId?: string; onClose: () => void }) {
  const { id, org, slug } = useWorkspace()
  const navigate = useNavigate()
  const clients = useQuery(clientsQuery(id)).data ?? []
  const [chosen, setChosen] = useState(clientId ?? '')
  const client = chosen || clients[0]?.id || ''
  const zone = (client_id: string) => clients.find((c) => c.id === client_id)?.timezone ?? org.timezone
  const [period, setPeriod] = useState<Period>('week')
  const [when, setWhen] = useState(() => lastPeriod('week', zone(client)))
  const [ownTitle, setOwnTitle] = useState<string | null>(null)
  const choose = (p: Period, client_id = client) => {
    setPeriod(p)
    if (p !== 'other') setWhen(lastPeriod(p, zone(client_id)))
    else setWhen((w) => ({ ...w, title: 'Report' }))
  }
  const brands = useQuery({ ...brandsQuery(id, client), enabled: !!client }).data ?? []
  const campaigns = useQuery({ ...campaignsQuery(id, { client_id: client, limit: 100 }), enabled: !!client }).data?.items ?? []
  const save = useMutation({
    mutationFn: (form: FormData) => {
      const text = (name: string) => String(form.get(name) ?? '').trim() || null
      return get(api.POST('/api/v1/orgs/{org_id}/reports', {
        params: { path: { org_id: id } },
        body: {
          client_id: client, first_day: when.first, last_day: when.last, title: text('title')!, note: text('note'),
          brand_id: text('brand'), campaign_id: text('campaign'), platform: text('platform') as Platform | null,
        },
      }))
    },
    onSuccess: async (report) => {
      void queryClient.invalidateQueries({ queryKey: ['org', id, 'reports'] })
      await navigate({ to: '/w/$slug/reports/$reportId', params: { slug, reportId: report.id } })
      onClose()
    },
  })
  return (
    <Dialog wide title="New report" onClose={onClose}>
      <form
        className="grid gap-5"
        onSubmit={(e) => {
          e.preventDefault()
          if (!save.isPending) save.mutate(new FormData(e.currentTarget))
        }}
      >
        <div className="grid gap-5 sm:grid-cols-2">
          <Select
            label="Client"
            value={client}
            onChange={(e) => {
              setChosen(e.target.value)
              choose(period, e.target.value)
            }}
          >
            {clients.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </Select>
          <Select label="Time" value={period} onChange={(e) => choose(e.target.value as Period)}>
            <option value="week">Last week</option>
            <option value="month">Last month</option>
            <option value="other">Other days</option>
          </Select>
          <TextField label="From" type="date" required value={when.first} disabled={period !== 'other'} onChange={(e) => setWhen({ ...when, first: e.target.value })} />
          <TextField label="To" type="date" required min={when.first} value={when.last} disabled={period !== 'other'} onChange={(e) => setWhen({ ...when, last: e.target.value })} error={fieldError(save.error, 'last_day')} />
          <Select key={`c${client}`} label="Campaign" name="campaign" defaultValue="">
            <option value="">All posts</option>
            {campaigns.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </Select>
          <Select label="Platform" name="platform" defaultValue="">
            <option value="">All platforms</option>
            {Object.entries(PLATFORM).map(([value, name]) => <option key={value} value={value}>{name}</option>)}
          </Select>
          <TextField label="Title" name="title" required maxLength={80} value={ownTitle ?? when.title} onChange={(e) => setOwnTitle(e.target.value)} error={fieldError(save.error, 'title')} />
          {brands.length > 1 && (
            <Select key={`b${client}`} label="Look" name="brand" defaultValue="" hint="Whose logo and colour the report has.">
              <option value="">The campaign's brand, or the first one</option>
              {brands.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
            </Select>
          )}
        </div>
        <TextArea label="Your words to the client" name="note" optional maxLength={2000} hint="What went well, and what comes next. It stands at the top." />
        <FormError error={save.error} shown={['last_day', 'title']} />
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" look="primary" busy={save.isPending}>Make the report</Button>
        </div>
      </form>
    </Dialog>
  )
}
