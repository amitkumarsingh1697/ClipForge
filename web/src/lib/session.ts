import { queryOptions, useQuery } from '@tanstack/react-query'
import { useParams } from '@tanstack/react-router'
import { api, ApiFailure, get, setCsrf, type Schemas } from '@/api/client'
import { queryClient } from './query'
import { stopUploads } from './uploads'

export type User = Schemas['UserOut']
export type Workspace = Schemas['WorkspaceOut']

export const meQuery = queryOptions({
  queryKey: ['me'],
  staleTime: 60_000,
  queryFn: async (): Promise<User | null> => {
    try {
      const me = await get(api.GET('/api/v1/me'))
      setCsrf(me.csrf_token)
      return me.user
    } catch (e) {
      if (e instanceof ApiFailure && e.status === 401) return null
      throw e
    }
  },
})

export const workspacesQuery = queryOptions({
  queryKey: ['workspaces'],
  staleTime: 60_000,
  queryFn: async () => (await get(api.GET('/api/v1/orgs'))).items,
})

export const workspaceQuery = (slug: string) =>
  queryOptions({
    queryKey: ['workspace', slug],
    staleTime: 60_000,
    queryFn: async () => {
      const org = (await queryClient.ensureQueryData(workspacesQuery)).find((o) => o.slug === slug)
      if (!org) throw new ApiFailure(404, 'not_found', 'This workspace does not exist, or you are not in it.')
      return get(api.GET('/api/v1/orgs/{org_id}', { params: { path: { org_id: org.id } } }))
    },
  })

/** After signing in: forget what the last person saw, and remember who this is. */
export function signedIn(answer: Schemas['SignedIn']) {
  queryClient.clear()
  setCsrf(answer.csrf_token)
  queryClient.setQueryData(meQuery.queryKey, answer.user)
}

export function signedOut() {
  stopUploads()
  setCsrf('')
  queryClient.clear()
  queryClient.setQueryData(meQuery.queryKey, null)
}

export function useMe(): User {
  return useQuery(meQuery).data!
}

export type Permission =
  | 'org.manage' | 'members.manage' | 'clients.create' | 'clients.manage' | 'brands.manage' | 'sources.create' | 'campaigns.manage'
  | 'clips.edit' | 'review.internal' | 'review.client' | 'posts.schedule' | 'posts.publish' | 'accounts.connect' | 'analytics.view' | 'reports.view' | 'reports.send' | 'audit.view' | 'billing.manage' | 'org.delete'

/** The workspace in the address. `can` only tidies the screen: the server decides. */
export function useWorkspace() {
  const { slug } = useParams({ strict: false }) as { slug: string }
  const org = useQuery(workspaceQuery(slug)).data!
  return { org, id: org.id, slug, can: (...any: Permission[]) => any.some((p) => org.me.permissions.includes(p)) }
}
