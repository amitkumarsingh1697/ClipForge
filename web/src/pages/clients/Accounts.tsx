import { useMutation, useQuery } from '@tanstack/react-query'
import { Plug, RefreshCw, Unplug } from 'lucide-react'
import { useState } from 'react'
import { api, get } from '@/api/client'
import { ago, date } from '@/lib/format'
import { queryClient } from '@/lib/query'
import { useWorkspace } from '@/lib/session'
import { accountsQuery, PLATFORM, PROVIDER, type Account, type Provider } from '@/lib/social'
import { Button, IconButton } from '@/ui/Button'
import { Confirm } from '@/ui/Dialog'
import { FormError } from '@/ui/Field'
import { Empty, Loaded, Panel } from '@/ui/Page'
import { Status } from '@/ui/Status'
import { TestMode } from '@/ui/TestMode'
import { toast } from '@/ui/toast'
import { useClientId } from './Client'

const WEEK = 7 * 86_400_000

function Row({ account: a, onDisconnect }: { account: Account; onDisconnect: () => void }) {
  const { id, org, can } = useWorkspace()
  const check = useMutation({
    mutationFn: () => get(api.POST('/api/v1/orgs/{org_id}/social-accounts/{account_id}/check', { params: { path: { org_id: id, account_id: a.id } } })),
    onSuccess: (now) => {
      void queryClient.invalidateQueries({ queryKey: ['org', id, 'accounts'] })
      if (now.status === 'connected' && !now.last_error) toast.ok('The connection works.')
    },
    onError: toast.bad,
  })
  const [now] = useState(() => Date.now())
  const ends = a.expires_at && new Date(a.expires_at).getTime() - now < WEEK
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-3.5">
      <div className="min-w-48 flex-1">
        <p className="font-medium break-words">{a.display_name}</p>
        <p className="text-sm text-text-3">{PLATFORM[a.platform]}</p>
      </div>
      <div className="min-w-56 flex-1">
        {a.status === 'connected' ? (
          <Status tone={ends ? 'warn' : 'good'}>{ends ? `Connect again before ${date(a.expires_at!, org.timezone)}` : 'Connected'}</Status>
        ) : (
          <Status tone="bad">Connect again</Status>
        )}
        <p className="text-sm text-text-3">{a.last_error ?? (a.last_checked_at && `Checked ${ago(a.last_checked_at)}`)}</p>
      </div>
      {can('accounts.connect') && (
        <div className="flex min-w-20 justify-end gap-1">
          {a.status === 'connected' && <IconButton icon={RefreshCw} label={`Check ${PLATFORM[a.platform]} ${a.display_name} now`} disabled={check.isPending} onClick={() => check.mutate()} />}
          <IconButton icon={Unplug} label={`Disconnect ${PLATFORM[a.platform]} ${a.display_name}`} onClick={onDisconnect} />
        </div>
      )}
    </li>
  )
}

export function ClientAccounts() {
  const { id, can } = useWorkspace()
  const clientId = useClientId()
  const accounts = useQuery({ ...accountsQuery(id, clientId), refetchOnMount: 'always' })
  const [leaving, setLeaving] = useState<Account | null>(null)
  const signIn = useMutation({
    mutationFn: (provider: Provider) =>
      get(api.POST('/api/v1/orgs/{org_id}/clients/{client_id}/social-accounts/sign-in', { params: { path: { org_id: id, client_id: clientId } }, body: { provider } })),
    onSuccess: ({ url }) => window.location.assign(url),
  })
  const disconnect = useMutation({
    mutationFn: (a: Account) => get(api.DELETE('/api/v1/orgs/{org_id}/social-accounts/{account_id}', { params: { path: { org_id: id, account_id: a.id } } })),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['org', id, 'accounts'] })
      setLeaving(null)
      toast.ok('Disconnected.')
    },
  })
  return (
    <Loaded query={accounts}>
      {({ items, providers, test_mode }) => (
        <>
          {test_mode && <TestMode />}
          <div className="grid items-start gap-6 lg:grid-cols-[1fr_22rem]">
            <Panel title="Accounts of this client" flush>
              {items.length ? (
                <ul className="divide-y divide-line">
                  {items.map((a) => (
                    <Row key={a.id} account={a} onDisconnect={() => setLeaving(a)} />
                  ))}
                </ul>
              ) : (
                <Empty icon={Plug} title="No account connected">Connect the channels where this client's clips should appear. Nothing is posted before you schedule it.</Empty>
              )}
            </Panel>
            {can('accounts.connect') && (
              <Panel title="Connect">
                <div className="grid gap-5">
                  {providers.map((p) => (
                    <div key={p.provider} className="grid gap-1.5">
                      <Button icon={Plug} disabled={!p.configured} busy={signIn.isPending && signIn.variables === p.provider} onClick={() => signIn.mutate(p.provider)} className="justify-self-start">
                        {PROVIDER[p.provider].button}
                      </Button>
                      <p className="text-sm text-text-3">{p.configured ? PROVIDER[p.provider].about : 'Requires external configuration: ClipForge is not registered with this platform yet.'}</p>
                    </div>
                  ))}
                  <FormError error={signIn.error} />
                </div>
              </Panel>
            )}
          </div>
          {leaving && (
            <Confirm title={`Disconnect ${leaving.display_name}?`} action="Disconnect" busy={disconnect.isPending} error={disconnect.error} onConfirm={() => disconnect.mutate(leaving)} onClose={() => setLeaving(null)}>
              ClipForge forgets its permission and can't post there any more. What was posted stays. The client can also remove ClipForge in the security settings of {PLATFORM[leaving.platform]}.
            </Confirm>
          )}
        </>
      )}
    </Loaded>
  )
}
