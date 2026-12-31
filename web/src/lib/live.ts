import { queryOptions } from '@tanstack/react-query'
import { api, get, type Schemas } from '@/api/client'
import { moving, type Shown } from './content'
import { duration } from './format'

export type Live = Schemas['LiveOut']
export type Moment = Schemas['MomentOut']

export const liveQuery = (id: string, source_id: string) =>
  queryOptions({
    queryKey: ['org', id, 'live', source_id],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/live/{source_id}', { params: { path: { org_id: id, source_id } } })),
    refetchInterval: (q) => {
      const now = q.state.data
      if (!now) return false
      const making = now.moments.some((m) => m.clips.some((c) => c.render_status === 'queued' || c.render_status === 'rendering'))
      return moving(now.source) ? 2000 : making ? 2500 : false
    },
  })

export function liveStatus({ source, state, stopping }: Live): Shown {
  if (source.job?.status === 'running') {
    if (stopping) return { tone: 'busy', text: 'Stopping' }
    if (!state || state.state === 'ended' || state.state === 'failed') return { tone: 'busy', text: 'Connecting' }
    return state.state === 'reconnecting' ? { tone: 'warn', text: 'Connecting again' } : { tone: 'busy', text: 'Watching' }
  }
  if (source.job?.status === 'queued') return { tone: 'wait', text: 'Waiting for a free place' }
  if (source.job?.status === 'cancelled') return { tone: 'off', text: 'Stopped' }
  return source.status === 'failed' ? { tone: 'bad', text: 'Stopped by a problem' } : { tone: 'good', text: 'Ended' }
}

/** Numbers about the stream, each with a word on whether it is fine. */
export function facts({ source, state: s, silent_s }: Live): { label: string; value: string; bad?: boolean }[] {
  if (!s) return []
  const on = source.job?.status === 'running'
  const silent = s.buffer.last_piece_s + (silent_s ?? 0)
  const slow = s.state === 'reconnecting' || silent > 40
  const chat = s.chat
  return [
    { label: 'Watched', value: duration(s.watched_s) },
    ...(on
      ? [
          { label: 'Connection', value: s.state === 'reconnecting' ? 'Trying again' : slow ? `Nothing for ${Math.round(silent)} s` : 'Good', bad: slow },
          { label: 'Kept to clip from', value: `${duration(s.buffer.held_s)} of ${duration(s.buffer.keep_s)}` },
          { label: chat?.name ?? 'Chat', value: !chat ? 'Not at this site' : chat.error ? 'Not readable' : chat.messages ? `${chat.per_min} a minute, usually ${chat.normal_per_min}` : 'Quiet', bad: !!chat?.error },
        ]
      : []),
    { label: 'Missed', value: s.missed_s > 0 ? duration(s.missed_s) : 'Nothing', bad: s.missed_s > 0 },
  ]
}
