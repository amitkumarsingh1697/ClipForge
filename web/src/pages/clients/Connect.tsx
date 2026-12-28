import { useMutation, useQuery } from '@tanstack/react-query'
import { useNavigate } from '@tanstack/react-router'
import { useEffect, useRef, useState } from 'react'
import { api, ApiFailure, get } from '@/api/client'
import { clientQuery } from '@/lib/data'
import { queryClient } from '@/lib/query'
import { workspacesQuery } from '@/lib/session'
import { PLATFORM } from '@/lib/social'
import { useTitle } from '@/lib/title'
import { Button } from '@/ui/Button'
import { ButtonLink } from '@/ui/ButtonLink'
import { Checkbox, FormError } from '@/ui/Field'
import { Failure, Loaded, Panel, Skeleton } from '@/ui/Page'

/** Where YouTube, Meta and TikTok send people back to. The first part of `state` is the workspace. */
export function Connect() {
  useTitle('Connect accounts')
  const [back] = useState(() => Object.fromEntries(new URLSearchParams(window.location.search)))
  const workspaces = useQuery(workspacesQuery)
  const org = workspaces.data?.find((o) => o.id.replaceAll('-', '') === back.state?.split('.')[0])
  const navigate = useNavigate()
  const [chosen, setChosen] = useState<string[]>([])
  const finish = useMutation({
    mutationFn: (org_id: string) => get(api.POST('/api/v1/orgs/{org_id}/social-connections/finish', { params: { path: { org_id } }, body: { state: back.state!, code: back.code! } })),
    onSuccess: (o) => setChosen(o.accounts.length === 1 ? [key(o.accounts[0]!)] : []),
  })
  const options = finish.data
  const client = useQuery({ ...clientQuery(org?.id ?? '', options?.client_id ?? ''), enabled: !!options }).data
  const connect = useMutation({
    mutationFn: () =>
      get(api.POST('/api/v1/orgs/{org_id}/social-connections/{connection_id}/choose', {
        params: { path: { org_id: org!.id, connection_id: options!.id } },
        body: { accounts: options!.accounts.filter((a) => chosen.includes(key(a))).map(({ platform, external_id }) => ({ platform, external_id })) },
      })),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['org', org!.id, 'accounts'] })
      await navigate({ to: '/w/$slug/clients/$clientId/accounts', params: { slug: org!.slug, clientId: options!.client_id } })
    },
  })
  const once = useRef(false)
  const { mutate } = finish
  useEffect(() => {
    if (!org || !back.code || once.current) return
    once.current = true
    window.history.replaceState(window.history.state, '', '/connect') // the code works once, and belongs in no history
    mutate(org.id)
  }, [org, back.code, mutate])

  const cancelled = !back.code || !back.state
  return (
    <main className="mx-auto w-full max-w-lg p-4 py-16">
      <Loaded query={workspaces}>
        {() =>
          cancelled || !org || finish.error ? (
            <div className="grid justify-items-center gap-5 text-center">
              {finish.error ? (
                <Failure error={finish.error} />
              ) : (
                <div>
                  <h1 className="text-2xl">Nothing was connected</h1>
                  <p className="mt-1 text-text-2">{cancelled ? 'The sign-in was cancelled, or this page was opened again.' : 'This sign-in belongs to a workspace that you are not in.'}</p>
                </div>
              )}
              <ButtonLink to="/">Go to ClipForge</ButtonLink>
            </div>
          ) : !options ? (
            <Skeleton rows={3} />
          ) : (
            <Panel>
              <form
                className="grid gap-5"
                onSubmit={(e) => {
                  e.preventDefault()
                  connect.mutate()
                }}
              >
                <div>
                  <h1 className="text-xl">Which belong to {client?.name ?? 'this client'}?</h1>
                  <p className="mt-1 text-text-2">This login can use these accounts. Only the ones you tick are connected.</p>
                </div>
                <fieldset className="grid gap-3">
                  <legend className="sr-only">Accounts</legend>
                  {options.accounts.map((a) => (
                    <Checkbox
                      key={key(a)}
                      label={a.name}
                      hint={PLATFORM[a.platform]}
                      checked={chosen.includes(key(a))}
                      onChange={(e) => setChosen(e.target.checked ? [...chosen, key(a)] : chosen.filter((k) => k !== key(a)))}
                    />
                  ))}
                </fieldset>
                <FormError error={connect.error} />
                {connect.error instanceof ApiFailure && connect.error.code === 'not_found' ? (
                  <ButtonLink to="/">Go to ClipForge</ButtonLink>
                ) : (
                  <Button type="submit" look="primary" disabled={!chosen.length} busy={connect.isPending} className="justify-self-start">
                    Connect
                  </Button>
                )}
              </form>
            </Panel>
          )
        }
      </Loaded>
    </main>
  )
}

const key = (a: { platform: string; external_id: string }) => `${a.platform} ${a.external_id}`
