import { useMutation, useQuery } from '@tanstack/react-query'
import { Link, useNavigate } from '@tanstack/react-router'
import { api, get } from '@/api/client'
import { queryClient } from '@/lib/query'
import { useMe, workspaceQuery, workspacesQuery } from '@/lib/session'
import { useTitle } from '@/lib/title'
import { here } from '@/lib/zones'
import { Button } from '@/ui/Button'
import { ButtonLink } from '@/ui/ButtonLink'
import { fieldError, FormError, TextField, values } from '@/ui/Field'
import { Logo } from '@/ui/Status'
import { ZoneSelect } from '@/ui/ZoneSelect'
import { waitingInvitation } from './link'

/** The first step of a new agency, and "New workspace" for someone who already has one. */
export function Welcome() {
  const me = useMe()
  const mine = useQuery(workspacesQuery).data ?? []
  const first = mine.length === 0
  useTitle(first ? 'Welcome' : 'New workspace')
  const navigate = useNavigate()
  const create = useMutation({
    mutationFn: (v: Record<string, string>) => get(api.POST('/api/v1/orgs', { body: { name: v.name!, timezone: v.timezone! } })),
    onSuccess: async (org) => {
      await queryClient.invalidateQueries({ queryKey: workspacesQuery.queryKey })
      queryClient.setQueryData(workspaceQuery(org.slug).queryKey, org)
      await navigate({ to: '/w/$slug', params: { slug: org.slug } })
    },
  })
  return (
    <main className="stage-light grid min-h-dvh place-items-center p-6">
      <form
        className="animate-page grid w-full max-w-md gap-5"
        onSubmit={(e) => {
          e.preventDefault()
          create.mutate(values(e.currentTarget))
        }}
      >
        <Logo size={36} />
        <div>
          <h1 className="text-2xl">{first ? `Welcome, ${me.name}` : 'New workspace'}</h1>
          <p className="mt-1 text-text-2">
            A workspace holds one agency: its clients, team, brands and videos. Nobody outside it can see them.
          </p>
        </div>
        {first && waitingInvitation.get() && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-panel border border-line bg-surface-1 p-4">
            <p>An invitation is waiting for you.</p>
            <ButtonLink to="/invitation">Open it</ButtonLink>
          </div>
        )}
        <TextField label="Agency name" name="name" maxLength={80} autoComplete="organization" required error={fieldError(create.error, 'name')} />
        <ZoneSelect label="Time zone" name="timezone" defaultValue={here()} hint="For dates and monthly limits. You can change it later." />
        <FormError error={create.error} shown={['name']} />
        <Button type="submit" look="primary" busy={create.isPending} className="h-10">
          Create workspace
        </Button>
        {first ? (
          <p className="text-sm text-text-3">Were you invited to a workspace? Open the link in that email instead.</p>
        ) : (
          <Link to="/" className="justify-self-start text-accent-text hover:underline">
            Back
          </Link>
        )}
      </form>
    </main>
  )
}
