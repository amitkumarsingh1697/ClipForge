import { useQuery } from '@tanstack/react-query'
import { Copy, ExternalLink, HandCoins } from 'lucide-react'
import { earningsQuery, MARKETPLACES, type Campaign } from '@/lib/campaigns'
import { date, money, number, plural } from '@/lib/format'
import { VISIBILITY } from '@/lib/posts'
import { useWorkspace } from '@/lib/session'
import { PLATFORM } from '@/lib/social'
import { useZone } from '@/pages/calendar/PostView'
import { IconButton } from '@/ui/Button'
import { Empty, Loaded, Panel } from '@/ui/Page'
import { toast } from '@/ui/toast'

const copy = (url: string) => void navigator.clipboard.writeText(url).then(() => toast.ok('Copied.'), () => toast.bad('The browser did not allow copying.'))
const outside = 'inline-flex items-center gap-1.5 text-accent-text underline'

/** A campaign that pays per view: the links to hand in, and what the views so far would bring. */
export function Earn({ campaign: c, pay }: { campaign: Campaign; pay: NonNullable<Campaign['pay']> }) {
  const { id } = useWorkspace()
  const zone = useZone(c.client_id)
  const earnings = useQuery(earningsQuery(id, c.id))
  const place = MARKETPLACES[pay.marketplace]
  const asked = [...(pay.hashtags ?? []).map((t) => `#${t}`), ...(pay.mentions ?? []).map((m) => `@${m}`)]
  return (
    <section aria-label="Paid per view" className="mt-8">
      <h2 className="mb-3 text-xl">Paid per view</h2>
      <Panel flush title={place.name}>
        <div className="grid gap-3 px-5 py-4">
          <p className="text-text-2">{place.how}</p>
          <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-5 gap-y-1.5 [&_dt]:text-text-3">
            {pay.rate_minor && <><dt>For 1,000 views</dt><dd>{money(pay.rate_minor, pay.currency)}</dd></>}
            {asked.length > 0 && <><dt>Asked for</dt><dd className="break-words">{asked.join(' ')}</dd></>}
          </dl>
          {(pay.page || pay.videos) && (
            <p className="flex flex-wrap gap-x-5 gap-y-1">
              {pay.page && <a href={pay.page} target="_blank" rel="noreferrer" className={outside}>Open the campaign <ExternalLink size={14} aria-hidden /></a>}
              {pay.videos && <a href={pay.videos} target="_blank" rel="noreferrer" className={outside}>Videos to cut from <ExternalLink size={14} aria-hidden /></a>}
            </p>
          )}
        </div>
        <div className="border-t border-line">
          <Loaded query={earnings}>
            {(e) => e.posts.length === 0 ? (
              <Empty icon={HandCoins} title="Nothing to hand in yet">When clips of this campaign are posted, their links appear here.</Empty>
            ) : (
              <>
                {e.estimate_minor !== null && (
                  <p className="px-5 pt-4">
                    <span className="tabular block font-display text-2xl font-bold">about {money(e.estimate_minor, e.currency)}</span>
                    <span className="text-sm text-text-3">for the views so far{e.estimated < e.posts_total && `, from ${e.estimated} of ${plural(e.posts_total, 'post')}`}</span>
                  </p>
                )}
                <ul className="divide-y divide-line">
                  {e.posts.map((p) => (
                    <li key={p.id} className="flex items-center gap-4 px-5 py-3">
                      <span className="min-w-0 flex-1">
                        {p.link ? <a href={p.link} target="_blank" rel="noreferrer" className="block truncate font-medium underline decoration-line-strong underline-offset-3 hover:decoration-current">{p.title}</a> : <span className="block truncate font-medium">{p.title}</span>}
                        <span className="block text-sm text-text-3">
                          {PLATFORM[p.platform]}, {p.account}, {date(p.published_at, zone)}
                          {p.visibility && VISIBILITY[p.visibility] !== 'Everyone' && <span className="text-warning">. Not public, so its views may not count</span>}
                        </span>
                      </span>
                      <span className="tabular shrink-0 text-right">
                        <span className="block">{p.views === null ? 'No views yet' : plural(p.views, 'view')}</span>
                        {p.estimate_minor !== null && <span className="block text-sm text-text-3">about {money(p.estimate_minor, e.currency)}</span>}
                      </span>
                      {p.link && <IconButton icon={Copy} label={`Copy the link: ${p.title}, ${PLATFORM[p.platform]}`} onClick={() => copy(p.link!)} />}
                    </li>
                  ))}
                </ul>
                {e.posts_total > e.posts.length && <p className="border-t border-line px-5 py-3 text-sm text-text-3">These are the {number(e.posts.length)} newest posts. The sum counts all of them.</p>}
                <p className="border-t border-line px-5 py-3 text-sm text-text-3">
                  {e.estimate_minor !== null ? 'This is an estimate. ' : ''}The campaign itself decides which views it pays for.
                  {pay.rate_minor && e.posts.some((p) => p.platform === 'youtube' && p.views !== null && p.estimate_minor === null) && ' YouTube does not allow tools to calculate money from its views, so its posts have no estimate.'}
                </p>
              </>
            )}
          </Loaded>
        </div>
      </Panel>
    </section>
  )
}
