import { useMutation, useQuery } from '@tanstack/react-query'
import { ArrowLeft } from 'lucide-react'
import { useRef } from 'react'
import { api, get, setCsrf } from '@/api/client'
import { ago } from '@/lib/format'
import { queryClient } from '@/lib/query'
import { useMe } from '@/lib/session'
import { device } from '@/lib/device'
import { Button } from '@/ui/Button'
import { ButtonLink } from '@/ui/ButtonLink'
import { fieldError, FormError, TextField, values } from '@/ui/Field'
import { Loaded, Page, Panel } from '@/ui/Page'
import { Status } from '@/ui/Status'
import { toast } from '@/ui/toast'

const sessionsKey = ['sessions']

function Password() {
  const form = useRef<HTMLFormElement>(null)
  const change = useMutation({
    mutationFn: (v: Record<string, string>) =>
      get(api.POST('/api/v1/me/password', { body: { current_password: v.current!, new_password: v.new! } })),
    onSuccess: (answer) => {
      setCsrf(answer.csrf_token)
      form.current?.reset()
      void queryClient.invalidateQueries({ queryKey: sessionsKey })
      toast.ok('Your password was changed. Other devices were signed out.')
    },
  })
  const email = useMe().email
  return (
    <Panel title="Password">
      <form
        ref={form}
        className="grid max-w-md gap-4"
        onSubmit={(e) => {
          e.preventDefault()
          change.mutate(values(e.currentTarget))
        }}
      >
        <input type="email" value={email} autoComplete="username" readOnly hidden />
        <TextField label="Current password" name="current" type="password" autoComplete="current-password" required error={fieldError(change.error, 'current_password')} />
        <TextField label="New password" name="new" type="password" autoComplete="new-password" minLength={12} required hint="At least 12 characters." error={fieldError(change.error, 'password')} />
        <FormError error={change.error} shown={['current_password', 'password']} />
        <Button type="submit" busy={change.isPending} className="justify-self-start">
          Change password
        </Button>
      </form>
    </Panel>
  )
}

function Devices() {
  const sessions = useQuery({ queryKey: sessionsKey, queryFn: async () => (await get(api.GET('/api/v1/me/sessions'))).items })
  const refresh = () => queryClient.invalidateQueries({ queryKey: sessionsKey })
  const end = useMutation({
    mutationFn: (id: string) => get(api.DELETE('/api/v1/me/sessions/{session_id}', { params: { path: { session_id: id } } })),
    onSuccess: refresh,
    onError: toast.bad,
  })
  const endOthers = useMutation({ mutationFn: () => get(api.DELETE('/api/v1/me/sessions')), onSuccess: refresh, onError: toast.bad })
  return (
    <Panel
      flush
      title="Signed-in devices"
      action={
        (sessions.data?.length ?? 0) > 1 && (
          <Button look="ghost" busy={endOthers.isPending} onClick={() => endOthers.mutate()}>
            Sign out all others
          </Button>
        )
      }
    >
      <Loaded query={sessions} rows={2}>
        {(items) => (
          <ul className="divide-y divide-line">
            {items.map((s) => (
              <li key={s.id} className="flex items-center justify-between gap-4 px-5 py-3">
                <div className="min-w-0">
                  <p className="font-medium">{device(s.user_agent)}</p>
                  <p className="truncate text-sm text-text-3">
                    {s.ip ?? 'Unknown address'}, used {ago(s.last_seen_at)}
                  </p>
                </div>
                {s.current ? (
                  <Status tone="good">This device</Status>
                ) : (
                  <Button look="ghost" onClick={() => end.mutate(s.id)} busy={end.isPending && end.variables === s.id}>
                    Sign out
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </Loaded>
    </Panel>
  )
}

export function Account() {
  const me = useMe()
  return (
    <main className="stage-light min-h-dvh">
      <Page
        title="Your account"
        about={`${me.name}, ${me.email}`}
        above={
          <ButtonLink to="/" look="ghost" icon={ArrowLeft} className="mb-4 -ml-3">
            Back to work
          </ButtonLink>
        }
      >
        <div className="grid gap-6">
          <Password />
          <Devices />
        </div>
      </Page>
    </main>
  )
}
