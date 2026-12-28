import { queryOptions } from '@tanstack/react-query'
import { api, get, type Schemas } from '@/api/client'
import type { Shown } from './content'

export type Campaign = Schemas['CampaignOut']
export type Platform = Campaign['platforms'][number]

export const PLATFORMS: Record<Platform, string> = { youtube: 'YouTube', instagram: 'Instagram', facebook: 'Facebook', tiktok: 'TikTok' }
export const CAMPAIGN_STATUS: Record<Campaign['status'], Shown> = {
  draft: { tone: 'wait', text: 'Draft' },
  active: { tone: 'good', text: 'Active' },
  paused: { tone: 'off', text: 'Paused' },
  completed: { tone: 'good', text: 'Completed' },
  archived: { tone: 'off', text: 'Archived' },
}

type Query = { client_id?: string; status?: Campaign['status']; q?: string; cursor?: string; limit?: number }

export const campaignsQuery = (id: string, query: Query = {}) =>
  queryOptions({
    queryKey: ['org', id, 'campaigns', query],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/campaigns', { params: { path: { org_id: id }, query } })),
  })

export const campaignQuery = (id: string, campaign_id: string) =>
  queryOptions({
    queryKey: ['org', id, 'campaign', campaign_id],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/campaigns/{campaign_id}', { params: { path: { org_id: id, campaign_id } } })),
  })
