import { useMutation, useQuery } from '@tanstack/react-query'
import { Outlet } from '@tanstack/react-router'
import { ArrowLeft } from 'lucide-react'
import { api, ApiFailure, get } from '@/api/client'
import { queryClient } from '@/lib/query'
import { Button } from '@/ui/Button'
import { ButtonLink } from '@/ui/ButtonLink'
import { fieldError, FormError, TextField, values } from '@/ui/Field'
import { Failure, Page, Panel, Skeleton } from '@/ui/Page'
import { Tabs } from '@/ui/Tabs'
import { overviewQuery } from './data'

/** A stolen password is not enough here: the area opens with a code from an authenticator app, for two hours. */
function Locked() {
  const open = useMutation({
    mutationFn: (code: string) => get(api.POST('/api/v1/admin/open', { body: { code } })),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['admin'] }),
  })
  return (
    <Panel title="Enter a code" className="max-w-md">
      <form
        className="grid gap-5"
        onSubmit={(e) => {
          e.preventDefault()
          open.mutate(values(e.currentTarget).code!.replace(/\s/g, ''))
        }}
      >
        <TextField label="Code from your authenticator app" name="code" inputMode="numeric" autoComplete="one-time-code" required maxLength={7} error={fieldError(open.error, 'code')} />
        <FormError error={open.error} shown={['code']} />
        <Button type="submit" look="primary" busy={open.isPending}>Open</Button>
      </form>
    </Panel>
  )
}

export function AdminLayout() {
  const overview = useQuery(overviewQuery)
  const error = overview.error instanceof ApiFailure ? overview.error : null
  return (
    <main className="stage-light min-h-dvh">
      <Page
        wide
        title="Running ClipForge"
        about="All workspaces together. What customers make is not shown here."
        above={<ButtonLink to="/" look="ghost" icon={ArrowLeft} className="mb-4 -ml-3">Back to work</ButtonLink>}
      >
        {error?.code === 'code_needed' ? (
          <Locked />
        ) : overview.data ? (
          <>
            <Tabs
              label="Administration"
              tabs={[
                { label: 'Overview', to: '/admin', exact: true },
                { label: 'Workspaces', to: '/admin/workspaces' },
                { label: 'People', to: '/admin/people' },
                { label: 'Payments', to: '/admin/payments' },
                { label: 'Jobs', to: '/admin/jobs' },
                { label: 'Log', to: '/admin/log' },
              ]}
            />
            <Outlet />
          </>
        ) : overview.error ? (
          <Failure error={overview.error} />
        ) : (
          <Skeleton />
        )}
      </Page>
    </main>
  )
}
