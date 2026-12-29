import { useQuery } from '@tanstack/react-query'
import { postResultsQuery } from '@/lib/analytics'
import { ago } from '@/lib/format'
import { useWorkspace } from '@/lib/session'
import { Value } from './Results'
import { ViewsChart } from './ViewsChart'

/** What one post has reached, and how its views grew. */
export function PostNumbers({ postId, zone }: { postId: string; zone: string }) {
  const { id } = useWorkspace()
  const p = useQuery(postResultsQuery(id, postId)).data
  if (!p) return null
  const points = p.history.filter((h) => h.views !== null).map((h) => ({ at: h.captured_at, views: h.views! }))
  return (
    <section aria-label="Numbers" className="grid gap-4 border-t border-line pt-4">
      {p.captured_at && (
        <dl className="grid grid-cols-3 gap-x-4 gap-y-3 [&_dt]:text-sm [&_dt]:text-text-3 [&_dd]:tabular [&_dd]:font-medium">
          {([['Views', p.views], ['Likes', p.likes], ['Comments', p.comments], ['Shares', p.shares], ['Saves', p.saves]] as const).map(([name, n]) => (
            <div key={name}><dt>{name}</dt><dd><Value n={n} /></dd></div>
          ))}
          <div><dt>Watched</dt><dd><Value n={p.avg_watch_s} unit=" s" />{p.avg_view_pct !== null && <> (<Value n={p.avg_view_pct} unit="%" />)</>}</dd></div>
        </dl>
      )}
      <ViewsChart points={points} label="Views of this post" zone={zone} className="h-28" />
      <p className="text-sm text-text-3">
        {p.missing ? `${p.missing} ` : ''}
        {p.captured_at ? `Numbers from ${ago(p.captured_at)}.` : !p.missing && 'The first numbers come within hours.'}
      </p>
    </section>
  )
}
