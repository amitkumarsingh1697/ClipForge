import { useMutation, useQuery } from '@tanstack/react-query'
import { Link, useNavigate } from '@tanstack/react-router'
import { useState } from 'react'
import { api, get, type Schemas } from '@/api/client'
import { CAMPAIGN_STATUS, campaignQuery, MARKETPLACES, PLATFORMS, words, type Campaign, type Platform } from '@/lib/campaigns'
import { brandsQuery, contentChanged } from '@/lib/content'
import { clientsQuery, peopleQuery } from '@/lib/data'
import { queryClient } from '@/lib/query'
import { useWorkspace } from '@/lib/session'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { Checkbox, fieldError, FormError, Select, TextArea, TextField } from '@/ui/Field'
import { toast } from '@/ui/toast'

const CURRENCIES = ['INR', 'USD', 'EUR', 'GBP', 'AED', 'AUD', 'CAD', 'SGD']

/** Creates a campaign, or changes `campaign`. */
export function CampaignForm({ campaign, clientId, onClose }: { campaign?: Campaign; clientId?: string; onClose: () => void }) {
  const { id, slug } = useWorkspace()
  const navigate = useNavigate()
  const clients = useQuery(clientsQuery(id)).data ?? []
  const [chosen, setChosen] = useState(clientId ?? campaign?.client_id ?? '')
  const client = chosen || clients[0]?.id || ''
  const brands = useQuery({ ...brandsQuery(id, client), enabled: !!client && !campaign })
  const people = useQuery({ ...peopleQuery(id, client), enabled: !!client }).data
  const [paid, setPaid] = useState(!!campaign?.pay)
  const save = useMutation({
    mutationFn: (form: FormData) => {
      const text = (name: string) => String(form.get(name) ?? '').trim()
      const whole = (name: string) => (text(name) ? Number(text(name)) : null)
      const budget = text('budget')
      const same = {
        name: text('name'),
        status: text('status') as Campaign['status'],
        platforms: form.getAll('platform') as Platform[],
        starts_on: text('starts_on') || null,
        ends_on: text('ends_on') || null,
        budget_minor: budget ? Math.round(Number(budget) * 100) : null,
        currency: budget ? text('currency') : null,
        owner_id: text('owner') || null,
        brief: {
          goal: text('goal') || null, audience: text('audience') || null, notes: text('notes') || null,
          pillars: text('pillars').split(',').map((p) => p.trim()).filter(Boolean),
          target_clips: whole('target_clips'), target_views: whole('target_views'),
        },
        pay: paid ? {
          marketplace: text('marketplace') as keyof typeof MARKETPLACES, page: text('page') || null, videos: text('videos') || null,
          rate_minor: text('rate') ? Math.round(Number(text('rate')) * 100) : null, currency: text('pay_currency'),
          hashtags: words(text('hashtags').replace(/[.-]/g, '')), mentions: words(text('mentions')),
        } : null,
      } satisfies Partial<Schemas['CampaignPatch']>
      if (campaign)
        return get(api.PATCH('/api/v1/orgs/{org_id}/campaigns/{campaign_id}', {
          params: { path: { org_id: id, campaign_id: campaign.id } }, body: { ...same, base_version: campaign.version },
        }))
      return get(api.POST('/api/v1/orgs/{org_id}/campaigns', { params: { path: { org_id: id } }, body: { ...same, brand_id: text('brand') } }))
    },
    onSuccess: async (saved) => {
      queryClient.setQueryData(campaignQuery(id, saved.id).queryKey, saved)
      void contentChanged(id)
      if (campaign) toast.ok('Campaign saved.')
      else await navigate({ to: '/w/$slug/campaigns/$campaignId', params: { slug, campaignId: saved.id } })
      onClose()
    },
  })
  const brief = campaign?.brief
  const pay = campaign?.pay
  const noBrand = !campaign && !!client && brands.data?.length === 0
  return (
    <Dialog wide title={campaign ? 'Edit campaign' : 'New campaign'} onClose={onClose}>
      <form
        className="grid gap-5"
        onSubmit={(e) => {
          e.preventDefault()
          save.mutate(new FormData(e.currentTarget))
        }}
      >
        {!campaign && (
          <div className="grid gap-5 sm:grid-cols-2">
            <Select label="Client" value={client} onChange={(e) => setChosen(e.target.value)} required>
              {clients.map((c) => (
                <option key={c.id} value={c.id}>{c.name}</option>
              ))}
            </Select>
            <Select label="Brand" name="brand" key={client} required disabled={!brands.data?.length}>
              {brands.data?.map((b) => (
                <option key={b.id} value={b.id}>{b.name}</option>
              ))}
            </Select>
          </div>
        )}
        {noBrand && (
          <p className="rounded-control border border-warning/40 bg-warning/6 px-4 py-3">
            This client has no brand yet.{' '}
            <Link to="/w/$slug/clients/$clientId/brands" params={{ slug, clientId: client }} onClick={onClose} className="font-medium text-accent-text underline">
              Create one first
            </Link>
          </p>
        )}
        <TextField label="Campaign name" name="name" defaultValue={campaign?.name} required maxLength={80} error={fieldError(save.error, 'name')} />
        <div className="grid gap-5 sm:grid-cols-2">
          <TextField label="Starts" name="starts_on" type="date" defaultValue={campaign?.starts_on ?? ''} optional />
          <TextField label="Ends" name="ends_on" type="date" defaultValue={campaign?.ends_on ?? ''} optional error={fieldError(save.error, 'ends_on')} />
          <Select label="Status" name="status" defaultValue={campaign?.status ?? 'active'}>
            {Object.entries(CAMPAIGN_STATUS).map(([value, { text }]) => (
              <option key={value} value={value}>{text}</option>
            ))}
          </Select>
          <Select key={`${client} ${!!people}`} label="Led by" name="owner" defaultValue={campaign?.owner?.id ?? ''}>
            <option value="">Nobody yet</option>
            {people?.map((p) => (
              <option key={p.id} value={p.id}>{p.name}</option>
            ))}
          </Select>
        </div>
        <fieldset>
          <legend className="mb-2.5 font-medium">Platforms</legend>
          <div className="flex flex-wrap gap-x-6 gap-y-2.5">
            {Object.entries(PLATFORMS).map(([value, label]) => (
              <Checkbox key={value} name="platform" value={value} label={label} defaultChecked={campaign?.platforms.includes(value as Platform)} />
            ))}
          </div>
        </fieldset>
        <TextArea label="Goal" name="goal" defaultValue={brief?.goal ?? ''} rows={2} maxLength={2000} optional />
        <TextArea label="Who it is for" name="audience" defaultValue={brief?.audience ?? ''} rows={2} maxLength={2000} optional />
        <TextField label="Topics" name="pillars" defaultValue={brief?.pillars?.join(', ')} hint="Separated by commas" optional />
        <div className="grid gap-5 sm:grid-cols-2">
          <TextField label="Clips to deliver" name="target_clips" type="number" min={1} max={10000} defaultValue={brief?.target_clips ?? ''} optional />
          <TextField label="Views to reach" name="target_views" type="number" min={1} defaultValue={brief?.target_views ?? ''} optional />
          <TextField label="Budget" name="budget" type="number" min={0} step="0.01" defaultValue={campaign?.budget_minor != null ? campaign.budget_minor / 100 : ''} hint="Only your team sees it" optional />
          <Select label="Currency" name="currency" defaultValue={campaign?.currency ?? 'INR'}>
            {[...new Set([...CURRENCIES, ...(campaign?.currency ? [campaign.currency] : [])])].map((c) => (
              <option key={c} value={c}>{c}</option>
            ))}
          </Select>
        </div>
        <Checkbox label="Somebody pays for the views of these clips" hint="For example a campaign on Whop or Vyro, or a deal with a creator" checked={paid} onChange={(e) => setPaid(e.target.checked)} />
        {paid && (
          <fieldset className="grid gap-5 rounded-panel border border-line p-4">
            <legend className="px-1.5 font-medium">Paid per view</legend>
            <div className="grid gap-5 sm:grid-cols-2">
              <Select label="Where" name="marketplace" defaultValue={pay?.marketplace ?? 'whop'}>
                {Object.entries(MARKETPLACES).map(([value, { name }]) => <option key={value} value={value}>{name}</option>)}
              </Select>
              <TextField label="Page of the campaign" name="page" type="url" placeholder="https://" defaultValue={pay?.page ?? ''} error={fieldError(save.error, 'pay.page')} optional />
              <TextField label="Pay for 1,000 views" name="rate" type="number" min={0.01} step="0.01" defaultValue={pay?.rate_minor != null ? pay.rate_minor / 100 : ''} optional />
              <Select label="Currency of the pay" name="pay_currency" defaultValue={pay?.currency ?? 'USD'}>
                {[...new Set([...CURRENCIES, ...(pay ? [pay.currency] : [])])].map((c) => <option key={c} value={c}>{c}</option>)}
              </Select>
              <TextField label="Hashtags it asks for" name="hashtags" defaultValue={pay?.hashtags?.map((t) => `#${t}`).join(' ')} placeholder="#ad" optional />
              <TextField label="Accounts to mention" name="mentions" defaultValue={pay?.mentions?.map((m) => `@${m}`).join(' ')} placeholder="@creator" optional />
            </div>
            <TextField label="Videos to cut from" name="videos" type="url" placeholder="https://" defaultValue={pay?.videos ?? ''} error={fieldError(save.error, 'pay.videos')} optional />
            <p className="text-sm text-text-3">The hashtags and mentions go into the texts of every clip that is made from now on. Older clips get a note when they are missing.</p>
          </fieldset>
        )}
        <TextArea label="Notes" name="notes" defaultValue={brief?.notes ?? ''} maxLength={2000} optional />
        <FormError error={save.error} shown={['name', 'ends_on', 'pay.page', 'pay.videos']} />
        <Button type="submit" look="primary" busy={save.isPending} disabled={!campaign && !brands.data?.length}>
          {campaign ? 'Save campaign' : 'Create campaign'}
        </Button>
      </form>
    </Dialog>
  )
}
