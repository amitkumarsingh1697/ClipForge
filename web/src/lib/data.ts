import { queryOptions } from '@tanstack/react-query'
import { api, get, type Schemas } from '@/api/client'

export type Client = Schemas['ClientOut']
export type Role = Schemas['RoleOut']
export type Member = Schemas['MemberOut']

const org = (org_id: string) => ({ params: { path: { org_id } } })

/** Everything a workspace has starts with ['org', id], so leaving it or changing it can clear it in one go. */
export const clientsQuery = (id: string) =>
  queryOptions({
    queryKey: ['org', id, 'clients'],
    queryFn: async () => {
      const all: Client[] = []
      let cursor: string | undefined
      do {
        const page = await get(
          api.GET('/api/v1/orgs/{org_id}/clients', { params: { path: { org_id: id }, query: { limit: 100, cursor } } }),
        )
        all.push(...page.items)
        cursor = page.next_cursor ?? undefined
      } while (cursor)
      return all
    },
  })

/** Also finds an archived client, which the list leaves out. */
export const clientQuery = (id: string, client_id: string) =>
  queryOptions({
    queryKey: ['org', id, 'client', client_id],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/clients/{client_id}', { params: { path: { org_id: id, client_id } } })),
  })

export const archivedQuery = (id: string) =>
  queryOptions({
    queryKey: ['org', id, 'clients', 'archived'],
    queryFn: async () =>
      (await get(api.GET('/api/v1/orgs/{org_id}/clients', { params: { path: { org_id: id }, query: { limit: 100, status: 'archived' } } }))).items,
  })

export const teamQuery = (id: string, client_id: string) =>
  queryOptions({
    queryKey: ['org', id, 'client', client_id, 'team'],
    queryFn: async () =>
      (await get(api.GET('/api/v1/orgs/{org_id}/clients/{client_id}/team', { params: { path: { org_id: id, client_id } } }))).member_ids,
  })

/** Who can be given work for this client. */
export const peopleQuery = (id: string, client_id: string) =>
  queryOptions({
    queryKey: ['org', id, 'client', client_id, 'people'],
    queryFn: async () =>
      (await get(api.GET('/api/v1/orgs/{org_id}/clients/{client_id}/people', { params: { path: { org_id: id, client_id } } }))).items,
  })

export const rolesQuery = (id: string) =>
  queryOptions({
    queryKey: ['org', id, 'roles'],
    queryFn: async () => (await get(api.GET('/api/v1/orgs/{org_id}/roles', org(id)))).items,
  })

export const membersQuery = (id: string) =>
  queryOptions({
    queryKey: ['org', id, 'members'],
    queryFn: async () => (await get(api.GET('/api/v1/orgs/{org_id}/members', org(id)))).items,
  })

export const invitationsQuery = (id: string) =>
  queryOptions({
    queryKey: ['org', id, 'invitations'],
    queryFn: async () => (await get(api.GET('/api/v1/orgs/{org_id}/invitations', org(id)))).items,
  })

export const providersQuery = (id: string) =>
  queryOptions({
    queryKey: ['org', id, 'ai'],
    queryFn: async () => (await get(api.GET('/api/v1/orgs/{org_id}/ai/providers', org(id)))).items,
  })

export const choiceQuery = (id: string) =>
  queryOptions({
    queryKey: ['org', id, 'ai', 'choice'],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/ai/choice', org(id))),
  })

export const aiUsageQuery = (id: string) =>
  queryOptions({
    queryKey: ['org', id, 'ai', 'usage'],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/ai/usage', org(id))),
  })

export const billingQuery = (id: string) =>
  queryOptions({
    queryKey: ['org', id, 'billing'],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/billing', org(id))),
  })

export const usageQuery = (id: string) =>
  queryOptions({
    queryKey: ['org', id, 'usage'],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/usage', org(id))),
  })
