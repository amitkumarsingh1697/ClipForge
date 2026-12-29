import { useQuery } from '@tanstack/react-query'
import { TrendingDown, TrendingUp } from 'lucide-react'
import { difference, insightsQuery, kind, type Finding, type Insight } from '@/lib/analytics'
import { ago, plural } from '@/lib/format'
import { useWorkspace } from '@/lib/session'
import { PLATFORM, type Platform } from '@/lib/social'
import { Panel } from '@/ui/Page'

const SURE = { high: 'High confidence', medium: 'Medium confidence' }

function Item({ of: f }: { of: Finding }) {
  const Icon = f.more ? TrendingUp : TrendingDown
  return (
    <li className="flex gap-3 px-5 py-4">
      <Icon size={18} className={`mt-0.5 shrink-0 ${f.more ? 'text-success' : 'text-warning'}`} aria-hidden />
      <div className="min-w-0">
        <p className="font-medium">Make {f.more ? 'more' : 'fewer'} {kind(f)}</p>
        <p className="text-text-2">They typically got {difference(f.ratio)} than the others: {plural(f.clips, 'clip')} next to {f.others}.</p>
        <p className="text-sm text-text-3">
          {SURE[f.confidence]}. The real difference is most likely between {difference(f.low)} and {difference(f.high)}.
        </p>
      </div>
    </li>
  )
}

function Words({ of: p, needed }: { of: Insight; needed: number }) {
  if (p.status === 'not_allowed') return <>YouTube has to approve tools that draw conclusions from its numbers, and this has not happened yet. So ClipForge gives no advice for YouTube.</>
  if (p.status === 'few_clips') return <>{p.clips} of {needed} clips so far. A clip counts when it has been out for a week. Before that, any advice would be a guess.</>
  if (p.status === 'few_views') return <>There are {p.clips} clips, but too few views to learn from.</>
  return <>{p.clips} clips were compared by hook, length, captions, goal, format and time. No difference is clear enough yet to be more than chance.</>
}

/** What works for this client on this platform. */
export function Insights({ clientId, platform }: { clientId: string; platform: Platform }) {
  const { id } = useWorkspace()
  const all = useQuery(insightsQuery(id, clientId)).data
  const p = all?.platforms.find((x) => x.platform === platform)
  if (!all || !p) return null
  return (
    <Panel flush title={`What works on ${PLATFORM[platform]}`}>
      {p.findings.length ? (
        <>
          <ul className="divide-y divide-line">{p.findings.map((f) => <Item key={`${f.factor}${f.value}`} of={f} />)}</ul>
          <p className="border-t border-line px-5 py-3 text-sm text-text-3">
            Calculated from {p.clips} clips of this client only, not written by AI{all.learned_at && `, ${ago(all.learned_at)}`}. It shows what goes together, which does not prove the cause.
            {all.hook_used && p.findings.some((f) => f.factor === 'hook' && f.value === all.hook_used) && ' Most new clips of this client now get this kind of hook, when AI writes them. Some still try the others.'}
          </p>
        </>
      ) : <p className="px-5 py-5 text-text-2"><Words of={p} needed={all.clips_needed} /></p>}
    </Panel>
  )
}
