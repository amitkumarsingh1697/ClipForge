// One report. The agency's page and the page behind a client's link both show this, so it has no router.
import type { ReactNode } from 'react'
import type { Schemas } from '@/api/client'
import { date, dateTime, days, number, plural } from '@/lib/format'
import { PLATFORM } from '@/lib/social'
import { Panel } from '@/ui/Page'

export type ReportPage = Schemas['ReportPage']
type Total = Schemas['Total']

const COUNTS = ['views', 'likes', 'comments', 'shares', 'saves'] as const
const NAMES = { views: 'Views', likes: 'Likes', comments: 'Comments', shares: 'Shares', saves: 'Saves' }
const head = 'px-4 py-2.5 text-left text-sm font-medium text-text-3'
const cell = 'px-4 py-3 align-top'
const right = 'tabular text-right whitespace-nowrap'

/** Nothing instead of zero: the platform did not give this number. */
const Value = ({ n }: { n: number | null }) =>
  n === null ? <span className="text-text-3"><span aria-hidden>–</span><span className="sr-only">not given</span></span> : number(n)

function Tile({ name, total, posts }: { name: string; total: Total; posts: number }) {
  return (
    <div className="rounded-panel border border-line bg-surface-1 px-4 py-3.5 shadow-edge">
      <dt className="text-sm text-text-2">{name}</dt>
      <dd>
        <span className="tabular block font-display text-2xl font-bold"><Value n={total.value} /></span>
        {total.known < posts && <span className="text-sm text-text-3">{total.value === null ? 'Not given by the platforms' : `From ${total.known} of ${plural(posts, 'post')}`}</span>}
      </dd>
    </div>
  )
}

/** On a phone the table moves sideways, also with the arrow keys. */
const Scroller = ({ label, children }: { label: string; children: ReactNode }) => (
  // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
  <div role="region" aria-label={label} tabIndex={0} className="relative overflow-x-auto focus-visible:outline-offset-[-2px]">
    <table className="w-full min-w-160 border-collapse">{children}</table>
  </div>
)

export function ReportHeader({ page: p }: { page: ReportPage }) {
  return (
    <div className="overflow-hidden rounded-panel border border-line bg-surface-1 shadow-edge">
      <div className="h-1.5" style={{ backgroundColor: p.color }} />
      <div className="flex flex-wrap items-center gap-x-6 gap-y-4 p-5">
        {p.brand_logo_url && <img src={p.brand_logo_url} alt={`Logo of ${p.client}`} className="max-h-14 max-w-40 object-contain" />}
        <div className="min-w-0">
          <p className="font-medium break-words">{p.client}</p>
          <p className="text-text-2">
            {days(p.first_day, p.last_day)}
            {p.campaign && `, campaign ${p.campaign}`}
            {p.platform && `, only ${PLATFORM[p.platform]}`}
          </p>
        </div>
        <div className="flex items-center gap-3 text-sm sm:ml-auto text-text-2">
          Prepared by {p.agency_logo_url ? <img src={p.agency_logo_url} alt={p.agency} className="max-h-8 max-w-28 object-contain" /> : <span className="font-medium text-text">{p.agency}</span>}
        </div>
      </div>
      {p.note && <p className="border-t border-line px-5 py-4 break-words whitespace-pre-wrap">{p.note}</p>}
    </div>
  )
}

export function ReportNumbers({ page: p }: { page: ReportPage }) {
  const { totals, platforms, posts } = p
  if (!posts.length) return <Panel><p className="py-6 text-center text-text-2">Nothing was posted in this time.</p></Panel>
  const partly = platforms.some((x) => COUNTS.some((c) => x[c].known > 0 && x[c].known < x.posts))
  return (
    <>
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
        <Tile name="Posts" total={{ value: posts.length, known: posts.length }} posts={posts.length} />
        {totals && (['views', 'likes', 'comments', 'shares'] as const).map((c) => (
          <Tile key={c} name={NAMES[c]} total={totals[c]} posts={posts.length} />
        ))}
      </dl>
      <Panel flush title="By platform">
        <Scroller label="Numbers by platform">
          <thead>
            <tr>
              <th scope="col" className={head}>Platform</th>
              <th scope="col" className={`${head} text-right!`}>Posts</th>
              {COUNTS.map((c) => <th key={c} scope="col" className={`${head} text-right!`}>{NAMES[c]}</th>)}
            </tr>
          </thead>
          <tbody>
            {platforms.map((x) => (
              <tr key={x.platform} className="border-t border-line">
                <th scope="row" className={`${cell} text-left font-medium`}>{PLATFORM[x.platform]}</th>
                <td className={`${cell} ${right}`}>{x.posts}</td>
                {COUNTS.map((c) => (
                  <td key={c} className={`${cell} ${right}`}>
                    <Value n={x[c].value} />{x[c].known > 0 && x[c].known < x.posts && '*'}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </Scroller>
        {partly && <p className="border-t border-line px-4 py-3 text-sm text-text-3">* Some posts are not in this sum, because their number was not given.</p>}
      </Panel>
      <Panel flush title="Posts">
        <Scroller label="Numbers of each post">
          <thead>
            <tr>
              <th scope="col" className={head}>Post</th>
              {COUNTS.map((c) => <th key={c} scope="col" className={`${head} text-right!`}>{NAMES[c]}</th>)}
            </tr>
          </thead>
          <tbody>
            {posts.map((x) => (
              <tr key={x.id} className="border-t border-line">
                <th scope="row" className={`${cell} text-left font-normal`}>
                  {x.link ? (
                    <a href={x.link} target="_blank" rel="noreferrer" className="font-medium break-words underline decoration-line-strong underline-offset-3 hover:decoration-current">{x.title}</a>
                  ) : (
                    <span className="font-medium break-words">{x.title}</span>
                  )}
                  <span className="block text-sm text-text-3">{PLATFORM[x.platform]}, {date(x.published_at, p.timezone)}</span>
                  {x.missing && <span className="block text-sm text-text-2">{x.missing}</span>}
                </th>
                {COUNTS.map((c) => <td key={c} className={`${cell} ${right}`}><Value n={x[c]} /></td>)}
              </tr>
            ))}
          </tbody>
        </Scroller>
      </Panel>
      <p className="text-sm text-text-3">
        The numbers come from the platforms themselves{p.captured_at && `, as they were on ${dateTime(p.captured_at, p.timezone)} (${p.timezone})`}. A dash means that a platform does not share this number. Instagram's numbers can be two days behind.
      </p>
    </>
  )
}
