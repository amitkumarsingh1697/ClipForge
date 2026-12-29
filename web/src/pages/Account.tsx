import { useMutation, useQuery } from '@tanstack/react-query'
import { ArrowLeft } from 'lucide-react'
import { useRef, useState } from 'react'
import { api, get, setCsrf } from '@/api/client'
import { ago, date } from '@/lib/format'
import { queryClient } from '@/lib/query'
import { signedOut, useMe, workspacesQuery } from '@/lib/session'
import { device } from '@/lib/device'
import { Button } from '@/ui/Button'
import { ButtonLink } from '@/ui/ButtonLink'
import { Dialog } from '@/ui/Dialog'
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

const deletedKey = ['deleted-workspaces']

/** Shown only when there is something to bring back. */
function DeletedWorkspaces() {
  const all = useQuery({ queryKey: deletedKey, queryFn: async () => (await get(api.GET('/api/v1/me/deleted-workspaces'))).items })
  const restore = useMutation({
    mutationFn: (id: string) => get(api.POST('/api/v1/me/deleted-workspaces/{workspace_id}/restore', { params: { path: { workspace_id: id } } })),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: deletedKey })
      void queryClient.invalidateQueries({ queryKey: workspacesQuery.queryKey })
      toast.ok('The workspace is back. Planned posts were cancelled, so plan them again. If you had a paid plan, look at Billing.')
    },
    onError: toast.bad,
  })
  if (!all.data?.length) return null
  return (
    <Panel title="Deleted workspaces" flush>
      <ul aria-label="Deleted workspaces" className="divide-y divide-line">
        {all.data.map((w) => (
          <li key={w.id} className="flex items-center justify-between gap-4 px-5 py-3">
            <div className="min-w-0">
              <p className="truncate font-medium">{w.name}</p>
              <p className="text-sm text-text-3">Erased for good on {date(w.erased_on)}</p>
            </div>
            <Button busy={restore.isPending && restore.variables === w.id} onClick={() => restore.mutate(w.id)}>Bring back</Button>
          </li>
        ))}
      </ul>
    </Panel>
  )
}

function DeleteAccount() {
  const [open, setOpen] = useState(false)
  const remove = useMutation({
    mutationFn: (password: string) => get(api.POST('/api/v1/me/deletion', { body: { password } })),
    onSuccess: () => {
      signedOut()
      location.assign('/sign-in')
    },
  })
  return (
    <Panel title="Delete account">
      <p className="max-w-2xl text-text-2">You leave all workspaces, and your account is erased at once. What you made in them belongs to the agency and stays. This can't be undone.</p>
      <Button look="danger" className="mt-4" onClick={() => setOpen(true)}>Delete account</Button>
      {open && (
        <Dialog title="Delete your account?" onClose={() => setOpen(false)}>
          <form
            className="grid gap-5"
            onSubmit={(e) => {
              e.preventDefault()
              remove.mutate(values(e.currentTarget).password!)
            }}
          >
            <TextField label="Your password" name="password" type="password" autoComplete="current-password" required error={fieldError(remove.error, 'password')} />
            <FormError error={remove.error} shown={['password']} />
            <Button type="submit" look="danger" busy={remove.isPending}>Delete account</Button>
          </form>
        </Dialog>
      )}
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
          <DeletedWorkspaces />
          <DeleteAccount />
        </div>
      </Page>
    </main>
  )
}
