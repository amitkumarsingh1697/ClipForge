import { useMutation, useQuery } from '@tanstack/react-query'
import { ExternalLink } from 'lucide-react'
import { useState } from 'react'
import { api, get, type Schemas } from '@/api/client'
import { choiceQuery, providersQuery } from '@/lib/data'
import { date } from '@/lib/format'
import { queryClient } from '@/lib/query'
import { useWorkspace } from '@/lib/session'
import { Button } from '@/ui/Button'
import { Confirm, Dialog } from '@/ui/Dialog'
import { fieldError, FormError, Select, TextField, values } from '@/ui/Field'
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

function ChooseModel({ providers }: { providers: Provider[] }) {
  const { id } = useWorkspace()
  const saved = useQuery(choiceQuery(id)).data
  const [picked, setPicked] = useState<{ provider: string; model: string } | null>(null)
  const ready = providers.filter((p) => p.key)
  const provider = picked?.provider ?? saved?.provider ?? ''
  const model = picked?.model ?? saved?.model ?? ''
  const models = useQuery({
    queryKey: [...providersQuery(id).queryKey, 'models', provider],
    enabled: !!provider && ready.some((p) => p.id === provider),
    staleTime: 600_000,
    queryFn: async () =>
      (await get(api.GET('/api/v1/orgs/{org_id}/ai/providers/{provider}/models', { params: { path: { org_id: id, provider } } }))).items,
  })
  const save = useMutation({
    mutationFn: () =>
      get(api.PUT('/api/v1/orgs/{org_id}/ai/choice', { params: { path: { org_id: id } }, body: provider ? { provider, model } : {} })),
    onSuccess: (choice) => {
      queryClient.setQueryData(choiceQuery(id).queryKey, choice)
      setPicked(null)
      toast.ok('Saved. New videos use it.')
    },
  })
  const names = models.data ?? []
  return (
    <Panel title="Who writes">
      <div className="grid max-w-md gap-5">
        <p className="text-text-2">Used for titles, hooks and descriptions, and to pick between moments. Without AI, clips are chosen by sound, and texts come from the transcript.</p>
        <Select label="Provider" value={provider} onChange={(e) => setPicked({ provider: e.target.value, model: '' })} hint={ready.length ? undefined : 'Add a key below first.'}>
          <option value="">Without AI</option>
          {ready.map((p) => (
            <option key={p.id} value={p.id}>
              {p.label}
            </option>
          ))}
        </Select>
        {provider && (
          <Select label="Model" value={model} disabled={models.isLoading} onChange={(e) => setPicked({ provider, model: e.target.value })} hint={models.isLoading ? 'Asking the provider for its models.' : undefined}>
            <option value="">Choose a model</option>
            {model && !names.includes(model) && <option value={model}>{model}</option>}
            {names.map((m) => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
          </Select>
        )}
        <FormError error={save.error ?? models.error} />
        <Button look="primary" className="justify-self-start" busy={save.isPending} disabled={!picked || (!!provider && !model)} onClick={() => save.mutate()}>
          Save
        </Button>
      </div>
    </Panel>
  )
}

export function Ai() {
  const { id, org } = useWorkspace()
  const providers = useQuery(providersQuery(id))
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
          <ChooseModel providers={items} />
          <Panel flush title="Providers">
            <ul className="divide-y divide-line">
              {items.map((p) => (
                <li key={p.id} className="flex items-center gap-4 px-5 py-3">
                  <div className="min-w-0 grow">
                    <p className="font-medium">{p.label}</p>
                    {p.key && (
                      <p className="text-sm text-text-3">
                        Key ending in {p.key.hint}, added {date(p.key.created_at, org.timezone)}
                      </p>
                    )}
                  </div>
                  {p.key && <Status tone="good" className="max-sm:hidden">Key saved</Status>}
                  <Button look="ghost" aria-label={p.key ? `Replace the ${p.label} key` : `Add key for ${p.label}`} onClick={() => setAdding(p)}>
                    {p.key ? 'Replace' : 'Add key'}
                  </Button>
                  {p.key && (
                    <Button look="ghost" aria-label={`Remove the ${p.label} key`} onClick={() => setRemoving(p)}>
                      Remove
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          </Panel>
          {adding && <KeyForm provider={adding} onClose={() => setAdding(null)} />}
          {removing && (
            <Confirm title={`Remove the ${removing.label} key?`} action="Remove key" busy={remove.isPending} error={remove.error} onConfirm={() => remove.mutate(removing.id)} onClose={() => setRemoving(null)}>
              If this provider writes your texts now, new videos are made without AI until you choose another one.
            </Confirm>
          )}
        </div>
      )}
    </Loaded>
  )
}
