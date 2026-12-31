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

type Pay = NonNullable<Campaign['pay']>
/** Where people pay for the views of clips. None of them takes links from other apps, so they are handed in by hand. */
export const MARKETPLACES: Record<Pay['marketplace'], { name: string; how: string }> = {
  whop: { name: 'Whop Content Rewards', how: 'Join a campaign there, post, and hand in the link of each post. It pays for each 1,000 views.' },
  contentrewards: { name: 'Content Rewards', how: 'Pick a campaign there, post by its rules, and hand in the link.' },
  vyro: { name: 'Vyro', how: 'Hand in the link soon after posting: only views from then on count.' },
  clipaffiliates: { name: 'ClipAffiliates', how: 'Each campaign has its own rate. Hand in the links of your posts.' },
  promote: { name: 'Promote.fun', how: 'It pays for each 1,000 views. Hand in the links of your posts.' },
  clipster: { name: 'Clipster', how: 'The campaign sets the pay. Hand in the links of your posts.' },
  clippingnet: { name: 'Clipping.net', how: 'It pays for each 1,000 views. Hand in the links of your posts.' },
  kick: { name: 'Kick Bounties', how: 'It pays a fixed reward for a challenge, not for views.' },
  direct: { name: 'Direct deal with a creator', how: 'Send the links to whoever pays you.' },
  other: { name: 'Somewhere else', how: 'Hand in the links of your posts where the campaign is.' },
}
/** "#ad, streamerx" -> ['ad', 'streamerx'] */
export const words = (text: string) => [...new Set(text.split(/[\s,]+/).map((w) => w.replace(/[^\p{L}\p{M}\p{N}_.-]/gu, '')).filter(Boolean))]

export const earningsQuery = (id: string, campaign_id: string) =>
  queryOptions({
    queryKey: ['org', id, 'earnings', campaign_id],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/analytics/campaigns/{campaign_id}/earnings', { params: { path: { org_id: id, campaign_id } } })),
  })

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
