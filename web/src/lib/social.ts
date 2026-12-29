import { queryOptions } from '@tanstack/react-query'
import { api, get, type Schemas } from '@/api/client'

export type Account = Schemas['AccountOut']
export type Platform = Account['platform']
export type Provider = Schemas['SocialProvider']['provider']

export const PLATFORM: Record<Platform, string> = { youtube: 'YouTube', instagram: 'Instagram', facebook: 'Facebook', tiktok: 'TikTok' }
export const PROVIDER: Record<Provider, { button: string; about: string }> = {
  google: { button: 'YouTube', about: 'Sign in with the Google login that manages the channel.' },
  meta: { button: 'Instagram and Facebook', about: 'Sign in with the Facebook login that manages the Page. Instagram accounts must be professional accounts linked to a Page.' },
  tiktok: { button: 'TikTok', about: 'Sign in with the TikTok account itself.' },
}

/** What TikTok allows this account at the moment. It wants to be asked each time. */
export const postingQuery = (id: string, account_id: string) =>
  queryOptions({
    queryKey: ['org', id, 'posting', account_id],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/social-accounts/{account_id}/posting', { params: { path: { org_id: id, account_id } } })),
    staleTime: 60_000,
    retry: false,
  })

/** All accounts of a client, or of every client this member sees. */
export const accountsQuery = (id: string, client_id?: string) =>
  queryOptions({
    queryKey: ['org', id, 'accounts', client_id ?? 'all'],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/social-accounts', { params: { path: { org_id: id }, query: { client_id } } })),
  })
