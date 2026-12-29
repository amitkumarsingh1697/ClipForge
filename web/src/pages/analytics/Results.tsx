import { useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { ChartNoAxesColumn } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { BY, groupName, PERIODS, resultsQuery, sorted, type By, type PlatformResults, type PostResult, type Sort } from '@/lib/analytics'
import { ago, date, number, plural } from '@/lib/format'
import { useWorkspace } from '@/lib/session'
import { PLATFORM, type Platform } from '@/lib/social'
import { Choice, Filter } from '@/ui/Filter'
import { Empty, Loaded, Panel } from '@/ui/Page'
import { Insights } from './Insights'
import { ViewsChart } from './ViewsChart'

type Known = PlatformResults['views']
const head = 'px-4 py-2.5 text-left text-sm font-medium text-text-3'
const cell = 'px-4 py-3 align-top'
const right = 'tabular text-right whitespace-nowrap'
const FIRST = 10

/** A dash is not a zero: the platform did not give this number. */
export const Value = ({ n, unit = '' }: { n: number | null; unit?: string }) =>
  n === null ? <span className="text-text-3"><span aria-hidden>–</span><span className="sr-only">not given</span></span> : <>{number(n)}{unit}</>

function Tile({ name, of, posts, unit }: { name: string; of: Known; posts: number; unit?: string }) {
  return (
    <div className="rounded-panel border border-line bg-surface-1 px-4 py-3.5 shadow-edge">
      <dt className="text-sm text-text-2">{name}</dt>
      <dd>
        <span className="tabular block font-display text-2xl font-bold"><Value n={of.value} unit={unit} /></span>
        {of.known < posts && <span className="text-sm text-text-3">{of.value === null ? 'Not given' : `From ${of.known} of ${plural(posts, 'post')}`}</span>}
      </dd>
    </div>
  )
}

/** Which kinds of clips got the most views. It only counts. Insights.tsx says whether a difference means something. */
function Groups({ groups, inCampaign }: { groups: PlatformResults['groups']; inCampaign: boolean }) {
  const there = (Object.keys(BY) as By[]).filter((k) => groups[k].length > 0 && !(k === 'campaign' && inCampaign))
  const [by, setBy] = useState<By>('hook')
  const now = there.includes(by) ? by : there[0]
  if (!now) return null
  const most = Math.max(1, ...groups[now].map((g) => g.average ?? 0))
  return (
    <Panel flush title="Views by kind of clip" action={
      <Filter label="Compare by" value={now} onChange={(v) => setBy(v as By)}>
        {there.map((k) => <option key={k} value={k}>{BY[k]}</option>)}
      </Filter>
    }>
      <ul className="grid py-2">
        {groups[now].map((g) => (
          <li key={g.name} className="grid grid-cols-[minmax(0,2fr)_minmax(0,3fr)] items-center gap-3 px-5 py-2">
            <span className="min-w-0">
              <span className="block truncate" title={groupName(now, g.name)}>{groupName(now, g.name)}</span>
              <span className="text-sm text-text-3">{plural(g.posts, 'post')}</span>
            </span>
            <span className="flex items-center gap-2.5">
              {!!g.average && <span aria-hidden className="h-4 rounded-r-[4px] bg-chart" style={{ width: `calc(${(g.average / most) * 100}% - 4rem)`, minWidth: 4 }} />}
              <span className="tabular font-medium"><Value n={g.average === null ? null : Math.round(g.average)} /></span>
            </span>
          </li>
        ))}
      </ul>
      <p className="border-t border-line px-5 py-3 text-sm text-text-3">Average views of one post. A few posts can differ by chance.</p>
    </Panel>
  )
}

function Posts({ posts, zone, total }: { posts: PostResult[]; zone: string; total: number }) {
  const { slug, can } = useWorkspace()
  const [by, setBy] = useState<Sort>('views')
  const [all, setAll] = useState(false)
  const rows = sorted(posts, by)
  return (
    <Panel flush title="Posts" action={
      <Filter label="Order of the posts" value={by} onChange={(v) => setBy(v as Sort)}>
        <option value="views">Most views first</option>
        <option value="fewest">Fewest views first</option>
        <option value="newest">Newest first</option>
      </Filter>
    }>
      {/* oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
      <div role="region" aria-label="Numbers of each post" tabIndex={0} className="relative overflow-x-auto focus-visible:outline-offset-[-2px]">
        <table className="w-full min-w-160 border-collapse">
          <thead>
            <tr>
              <th scope="col" className={head}>Post</th>
              {['Views', 'Likes', 'Comments', 'Shares', 'Saves', 'Watched'].map((c) => <th key={c} scope="col" className={`${head} text-right!`}>{c}</th>)}
            </tr>
          </thead>
          <tbody>
            {(all ? rows : rows.slice(0, FIRST)).map((p) => (
              <tr key={p.id} className="border-t border-line">
                <th scope="row" className={`${cell} text-left font-normal`}>
                  {p.clip_id && can('sources.create', 'review.internal') ? (
                    <Link to="/w/$slug/library" params={{ slug }} search={{ clip: p.clip_id }} className="font-medium break-words underline decoration-line-strong underline-offset-3 hover:decoration-current">{p.title}</Link>
                  ) : p.link ? (
                    <a href={p.link} target="_blank" rel="noreferrer" className="font-medium break-words underline decoration-line-strong underline-offset-3 hover:decoration-current">{p.title}</a>
                  ) : <span className="font-medium break-words">{p.title}</span>}
                  <span className="block text-sm text-text-3">{p.account}, {date(p.published_at, zone)}</span>
                  {p.missing ? <span className="block text-sm text-text-2">{p.missing}{p.captured_at && ` These numbers are from ${ago(p.captured_at)}.`}</span>
                    : !p.captured_at && <span className="block text-sm text-text-2">The first numbers come within hours.</span>}
                </th>
                {([p.views, p.likes, p.comments, p.shares, p.saves] as const).map((n, i) => <td key={i} className={`${cell} ${right}`}><Value n={n} /></td>)}
                <td className={`${cell} ${right}`}>
                  <Value n={p.avg_watch_s} unit=" s" />
                  {p.avg_view_pct !== null && <span className="block text-sm text-text-3">{number(p.avg_view_pct)}%</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length > FIRST && (
        <button type="button" onClick={() => setAll(!all)} className="w-full border-t border-line px-5 py-3 text-left font-medium text-text-2 hover:text-text focus-visible:outline-offset-[-2px]">
          {all ? 'Show fewer' : `Show all ${rows.length}`}
        </button>
      )}
      {total > 500 && <p className="border-t border-line px-5 py-3 text-sm text-text-3">The list has the 500 newest posts. The sums above count all of them.</p>}
    </Panel>
  )
}

function OnPlatform({ of: p, posts, zone, inCampaign, total, advice }: { of: PlatformResults; posts: PostResult[]; zone: string; inCampaign: boolean; total: number; advice: ReactNode }) {
  const name = PLATFORM[p.platform]
  const points = p.views_by_day.map((d) => ({ at: d.day, views: d.views }))
  return (
    <>
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Tile name="Posts" of={{ value: p.posts, known: p.posts }} posts={p.posts} />
        <Tile name="Views" of={p.views} posts={p.posts} />
        <Tile name="Likes" of={p.likes} posts={p.posts} />
        <Tile name="Comments" of={p.comments} posts={p.posts} />
        <Tile name="Shares" of={p.shares} posts={p.posts} />
        {p.platform === 'instagram' && <Tile name="Saves" of={p.saves} posts={p.posts} />}
        <Tile name="Average time watched" of={p.avg_watch_s} posts={p.posts} unit=" s" />
        {p.platform === 'youtube' && <Tile name="Average part watched" of={p.avg_view_pct} posts={p.posts} unit="%" />}
        {p.engagement && <Tile name="Engagement rate" of={p.engagement} posts={p.posts} unit="%" />}
      </dl>
      <Panel title={`Views on ${name}, all so far`}>
        {points.length > 1 ? (
          <>
            <ViewsChart points={points} label={`Views on ${name} by day`} />
            <details className="mt-4 text-text-2">
              <summary className="w-fit cursor-pointer hover:text-text">Show as a table</summary>
              <div className="mt-2 max-h-64 overflow-y-auto">
                <table className="w-full max-w-sm">
                  <thead><tr><th scope="col" className="py-1 text-left text-sm font-medium text-text-3">Day</th><th scope="col" className="py-1 text-right text-sm font-medium text-text-3">Views</th></tr></thead>
                  <tbody>{points.map((d) => <tr key={d.at} className="border-t border-line"><td className="py-1">{date(`${d.at}T12:00:00Z`, 'UTC')}</td><td className="tabular py-1 text-right">{number(d.views)}</td></tr>)}</tbody>
                </table>
              </div>
            </details>
          </>
        ) : <p className="py-4 text-text-2">The line starts on the second day after the first numbers.</p>}
      </Panel>
      {advice}
      <Groups groups={p.groups} inCampaign={inCampaign} />
      <Posts posts={posts} zone={zone} total={total} />
    </>
  )
}

/** How a client's posts are doing, or those of one campaign. One platform at a time: their numbers are never added up. */
export function Results({ clientId, campaignId }: { clientId: string; campaignId?: string }) {
  const { id, can } = useWorkspace()
  const [days, setDays] = useState(campaignId ? 366 : 90)
  const [wanted, setWanted] = useState<Platform | null>(null)
  const query = useQuery(resultsQuery(id, clientId, days, campaignId))
  return (
    <div className="grid gap-6 [&>*]:min-w-0">
      <div className="flex flex-wrap items-center gap-3">
        {query.data && query.data.platforms.length > 0 && (
          <Choice label="Platform" value={(query.data.platforms.find((p) => p.platform === wanted) ?? query.data.platforms[0]!).platform}
            options={query.data.platforms.map((p) => ({ value: p.platform, label: PLATFORM[p.platform] }))} onChange={setWanted} />
        )}
        <Filter label="Time" value={String(days)} onChange={(v) => setDays(Number(v))}>
          {PERIODS.map(([n, label]) => <option key={n} value={n}>{label}</option>)}
        </Filter>
        {query.data?.as_of && <span className="text-sm text-text-3">Newest numbers from {ago(query.data.as_of)}</span>}
      </div>
      <Loaded query={query}>
        {(r) => {
          const p = r.platforms.find((x) => x.platform === wanted) ?? r.platforms[0]
          if (!p) return (
            <Panel flush>
              <Empty icon={ChartNoAxesColumn} title="Nothing was posted in this time">When clips are posted from ClipForge, each platform is asked for their numbers again and again, and they appear here.</Empty>
            </Panel>
          )
          return (
            <>
              <OnPlatform key={p.platform} of={p} posts={r.posts.filter((x) => x.platform === p.platform)} zone={r.timezone} inCampaign={!!campaignId} total={r.posts_total}
                advice={!campaignId && can('sources.create', 'review.internal') && <Insights clientId={clientId} platform={p.platform} />} />
              <p className="text-sm text-text-3">
                These are posts of the chosen time, with everything they reached until now. The numbers come from {PLATFORM[p.platform]} itself. A dash means that it does not share this number.
                {p.platform === 'youtube' && ' YouTube does not allow tools to calculate an engagement rate, or to add its numbers to those of other platforms.'}
                {p.platform === 'instagram' && " Instagram's numbers can be two days behind."}
                {p.engagement && ' The engagement rate is likes, comments and shares for each 100 views.'}
              </p>
            </>
          )
        }}
      </Loaded>
    </div>
  )
}
