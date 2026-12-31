import { useInfiniteQuery, useMutation, useQuery } from '@tanstack/react-query'
import { ExternalLink } from 'lucide-react'
import { useState } from 'react'
import { api, get, type Schemas } from '@/api/client'
import { aiUsageQuery, choiceQuery, providersQuery } from '@/lib/data'
import { ago, date, dateTime } from '@/lib/format'
import { queryClient } from '@/lib/query'
import { useWorkspace } from '@/lib/session'
import { Button } from '@/ui/Button'
import { Confirm, Dialog } from '@/ui/Dialog'
import { fieldError, FormError, Select, TextField, values } from '@/ui/Field'
import { Meter } from '@/ui/Meter'
import { Loaded, Panel } from '@/ui/Page'
import { Status } from '@/ui/Status'
import { toast } from '@/ui/toast'

type Provider = Schemas['ProviderOut']
const refresh = (id: string) => queryClient.invalidateQueries({ queryKey: providersQuery(id).queryKey })

function KeyForm({ provider, onClose }: { provider: Provider; onClose: () => void }) {
  const { id } = useWorkspace()
  const save = useMutation({
    mutationFn: (key: string) =>
      get(api.PUT('/api/v1/orgs/{org_id}/ai/providers/{provider}/key', { params: { path: { org_id: id, provider: provider.id } }, body: { key } })),
    onSuccess: () => {
      void refresh(id)
      toast.ok(`${provider.label} accepted the key.`)
      onClose()
    },
  })
  return (
    <Dialog title={`${provider.label} key`} onClose={onClose}>
      <form
        className="grid gap-5"
        onSubmit={(e) => {
          e.preventDefault()
          save.mutate(values(e.currentTarget).key!.trim())
        }}
      >
        <TextField
          label="API key"
          name="key"
          type="password"
          autoComplete="off"
          minLength={12}
          required
          hint="It is checked with the provider, stored encrypted, and never shown again."
          error={fieldError(save.error, 'key')}
        />
        <a href={provider.key_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1.5 justify-self-start text-accent-text hover:underline">
          Get a key from {provider.label} <ExternalLink size={14} aria-label="(opens a new tab)" />
        </a>
        <FormError error={save.error} shown={['key']} />
        <Button type="submit" look="primary" busy={save.isPending}>
          Check and save
        </Button>
      </form>
    </Dialog>
  )
}

type Picked = { provider: string; model: string }
const NONE: Picked = { provider: '', model: '' }

/** A provider that has a key, and one of the models that this key can use. */
function PickModel({ label, modelLabel, none, ready, value, taken, hint, onChange }: {
  label: string
  modelLabel: string
  none: string
  ready: Provider[]
  value: Picked
  taken?: Picked // can't be chosen here
  hint?: string
  onChange: (value: Picked) => void
}) {
  const { id } = useWorkspace()
  const { provider, model } = value
  const models = useQuery({
    queryKey: [...providersQuery(id).queryKey, 'models', provider],
    enabled: !!provider && ready.some((p) => p.id === provider),
    staleTime: 600_000,
    queryFn: async () =>
      (await get(api.GET('/api/v1/orgs/{org_id}/ai/providers/{provider}/models', { params: { path: { org_id: id, provider } } }))).items,
  })
  const names = (models.data ?? []).filter((m) => taken?.provider !== provider || taken.model !== m)
  return (
    <>
      <Select label={label} value={provider} onChange={(e) => onChange({ provider: e.target.value, model: '' })} hint={hint}>
        <option value="">{none}</option>
        {ready.map((p) => (
          <option key={p.id} value={p.id}>
            {p.label}
          </option>
        ))}
      </Select>
      {provider && (
        <Select label={modelLabel} value={model} disabled={models.isLoading} onChange={(e) => onChange({ provider, model: e.target.value })} hint={models.isLoading ? 'Asking the provider for its models.' : undefined}>
          <option value="">Choose a model</option>
          {model && !names.includes(model) && <option value={model}>{model}</option>}
          {names.map((m) => (
            <option key={m} value={m}>
              {m}
            </option>
          ))}
        </Select>
      )}
      <FormError error={models.error} />
    </>
  )
}

function ChooseModel({ providers, saved }: { providers: Provider[]; saved: Schemas['AiChoice'] }) {
  const { id } = useWorkspace()
  const start = {
    main: { provider: saved.provider ?? '', model: saved.model ?? '' },
    backup: saved.fallback ?? NONE,
    limit: saved.monthly_tokens?.toString() ?? '',
  }
  const [draft, setDraft] = useState<typeof start | null>(null)
  const { main, backup, limit } = draft ?? start
  const change = (part: Partial<typeof start>) => setDraft({ main, backup, limit, ...part })
  const ready = providers.filter((p) => p.key || p.local)
  const save = useMutation({
    mutationFn: () =>
      get(
        api.PUT('/api/v1/orgs/{org_id}/ai/choice', {
          params: { path: { org_id: id } },
          body: {
            ...(main.provider && { ...main, fallback: backup.provider ? backup : null }),
            monthly_tokens: limit ? Number(limit) : null,
          },
        }),
      ),
    onSuccess: (choice) => {
      queryClient.setQueryData(choiceQuery(id).queryKey, choice)
      void queryClient.invalidateQueries({ queryKey: aiUsageQuery(id).queryKey })
      setDraft(null)
      toast.ok('Saved. New videos use it.')
    },
  })
  const complete = [main, backup].every((p) => !p.provider || p.model)
  return (
    <Panel title="Who writes">
      <form
        className="grid max-w-md gap-5"
        onSubmit={(e) => {
          e.preventDefault()
          save.mutate()
        }}
      >
        <p className="text-text-2">Used for titles, hooks and descriptions, and to pick between moments. Without AI, clips are chosen by sound, and texts come from the transcript.</p>
        <PickModel label="Provider" modelLabel="Model" none="Without AI" ready={ready} value={main} onChange={(v) => change({ main: v })} hint={ready.length ? undefined : 'Add a key below first.'} />
        {main.provider && (
          <PickModel label="Backup" modelLabel="Backup model" none="No backup" ready={ready} value={backup} taken={main} onChange={(v) => change({ backup: v })} hint="Asked when the first model is down, too busy or declines." />
        )}
        <TextField
          label="Monthly limit in tokens"
          optional
          type="number"
          inputMode="numeric"
          min={0}
          step={1}
          value={limit}
          onChange={(e) => change({ limit: e.target.value })}
          error={fieldError(save.error, 'monthly_tokens')}
          hint="Providers charge per token, about four letters. When the limit is reached, new clips are made without AI until next month. Empty means no limit."
        />
        <FormError error={save.error} shown={['monthly_tokens']} />
        <Button type="submit" look="primary" className="justify-self-start" busy={save.isPending} disabled={!draft || !complete}>
          Save
        </Button>
      </form>
    </Panel>
  )
}

const count = (n: number) => new Intl.NumberFormat('en').format(n)
/** Millionths of a dollar. Small sums keep two digits that say something: $0.0042 */
const dollars = (micros: number) =>
  new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', ...(micros && micros < 10_000 ? { maximumSignificantDigits: 2 } : {}) }).format(micros / 1_000_000)

const PURPOSES: Record<string, string> = { texts: 'Titles and texts', text_posts: 'Text posts', ideas: 'Ideas for hooks', translation: 'Translating captions', ranking: 'Choosing moments', moments: 'Finding moments' }
const OUTCOMES: Record<string, string> = {
  ok: 'Answered', invalid_output: 'Unusable answer', refused: 'Declined', rate_limited: 'Too busy', timeout: 'Too slow', error: 'Failed',
}

function Spent({ providers }: { providers: Provider[] }) {
  const { id, org } = useWorkspace()
  const usage = useQuery(aiUsageQuery(id))
  const runs = useInfiniteQuery({
    queryKey: [...aiUsageQuery(id).queryKey, 'runs'],
    initialPageParam: undefined as number | undefined,
    queryFn: ({ pageParam }) => get(api.GET('/api/v1/orgs/{org_id}/ai/runs', { params: { path: { org_id: id }, query: { cursor: pageParam, limit: 20 } } })),
    getNextPageParam: (page) => page.next_cursor ?? undefined,
  })
  const name = (p: string) => providers.find((x) => x.id === p)?.label ?? p
  return (
    <Panel flush title="Use this month">
      <Loaded query={usage} rows={2}>
        {(u) => (
          <div className="grid max-w-xl gap-3 p-5">
            <Meter label="Tokens" unit="tokens" used={u.tokens} limit={u.monthly_tokens} />
            <p className="text-text-2">
              {u.requests === 0
                ? `Nothing was asked since ${date(u.month_start, org.timezone)}.`
                : `${count(u.requests)} ${u.requests === 1 ? 'request' : 'requests'} since ${date(u.month_start, org.timezone)}${u.failed ? `, ${count(u.failed)} without a usable answer` : ''}. ${
                    u.cost_micros ? `About ${dollars(u.cost_micros)} at list prices.` : ''
                  }`}
              {u.unpriced > 0 && ` ${count(u.unpriced)} ${u.unpriced === 1 ? 'request is' : 'requests are'} not in the cost, because we don't know that model's price.`}
            </p>
            <p className="text-sm text-text-3">The provider's own bill is what counts.</p>
          </div>
        )}
      </Loaded>
      <Loaded query={runs} rows={3}>
        {({ pages }) => {
          const items = pages.flatMap((p) => p.items)
          if (!items.length) return null
          return (
            <div className="border-t border-line">
              <h3 className="px-5 pt-4 pb-1 font-medium">Requests</h3>
              <ul className="divide-y divide-line">
                {items.map((r) => (
                  <li key={r.id} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 px-5 py-2.5">
                    <div className="min-w-0">
                      <p>{PURPOSES[r.purpose] ?? r.purpose}</p>
                      <p className="text-sm break-words text-text-3" title={`Prompt ${r.prompt_version}`}>
                        {name(r.provider)}, {r.model}
                      </p>
                    </div>
                    <div className="flex flex-wrap items-baseline gap-x-4 text-sm text-text-2">
                      <Status tone={r.outcome === 'ok' ? 'good' : 'warn'}>{OUTCOMES[r.outcome] ?? r.outcome}</Status>
                      {r.input_tokens !== null && <span className="tabular">{count(r.input_tokens + (r.output_tokens ?? 0))} tokens</span>}
                      {r.cost_micros !== null && <span className="tabular">{dollars(r.cost_micros)}</span>}
                      <span className="tabular">{(r.ms / 1000).toFixed(1)} s</span>
                      <time dateTime={r.created_at} title={dateTime(r.created_at, org.timezone)} className="text-text-3">
                        {ago(r.created_at)}
                      </time>
                    </div>
                  </li>
                ))}
              </ul>
              {runs.hasNextPage && (
                <div className="border-t border-line p-3 text-center">
                  <Button look="ghost" busy={runs.isFetchingNextPage} onClick={() => void runs.fetchNextPage()}>
                    Show older
                  </Button>
                </div>
              )}
            </div>
          )
        }}
      </Loaded>
    </Panel>
  )
}

export function Ai() {
  const { id, org } = useWorkspace()
  const providers = useQuery(providersQuery(id))
  const choice = useQuery(choiceQuery(id))
  const [adding, setAdding] = useState<Provider | null>(null)
  const [removing, setRemoving] = useState<Provider | null>(null)
  const remove = useMutation({
    mutationFn: (provider: string) => get(api.DELETE('/api/v1/orgs/{org_id}/ai/providers/{provider}/key', { params: { path: { org_id: id, provider } } })),
    onSuccess: () => {
      void refresh(id)
      setRemoving(null)
    },
  })
  return (
    <Loaded query={providers}>
      {(items) => (
        <div className="grid gap-6">
          <Loaded query={choice}>{(saved) => <ChooseModel providers={items} saved={saved} />}</Loaded>
          <Panel flush title="Providers">
            <ul className="divide-y divide-line">
              {items.map((p) => (
                <li key={p.id} className="flex items-center gap-4 px-5 py-3">
                  <div className="min-w-0 grow">
                    <p className="font-medium">{p.label}</p>
                    {p.local && <p className="text-sm text-text-3">Runs on ClipForge's own computer and costs nothing per use. What is said in your videos isn't sent to an AI company.</p>}
                    {p.key && (
                      <p className="text-sm text-text-3">
                        Key ending in {p.key.hint}, added {date(p.key.created_at, org.timezone)}
                      </p>
                    )}
                  </div>
                  {p.key && <Status tone="good" className="max-sm:hidden">Key saved</Status>}
                  {p.local ? <Status tone="good" className="max-sm:hidden">No key needed</Status> : <Button look="ghost" aria-label={p.key ? `Replace the ${p.label} key` : `Add key for ${p.label}`} onClick={() => setAdding(p)}>
                    {p.key ? 'Replace' : 'Add key'}
                  </Button>}
                  {p.key && (
                    <Button look="ghost" aria-label={`Remove the ${p.label} key`} onClick={() => setRemoving(p)}>
                      Remove
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          </Panel>
          <Spent providers={items} />
          {adding && <KeyForm provider={adding} onClose={() => setAdding(null)} />}
          {removing && (
            <Confirm title={`Remove the ${removing.label} key?`} action="Remove key" busy={remove.isPending} error={remove.error} onConfirm={() => remove.mutate(removing.id)} onClose={() => setRemoving(null)}>
              If this provider writes your texts now, new videos are made without AI until you choose another one. If it is the backup, there is none any more.
            </Confirm>
          )}
        </div>
      )}
    </Loaded>
  )
}
