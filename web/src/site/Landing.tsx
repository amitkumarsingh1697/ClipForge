import { Check } from 'lucide-react'
import type { ReactNode } from 'react'
import { money } from '@/lib/format'
import { LIMITS } from '@/lib/plans'
import { PLATFORM, type Platform } from '@/lib/social'
import { useTitle } from '@/lib/title'
import { Stage } from '@/pages/auth/Stage'
import { buttonClass } from '@/ui/Button'
import type { Site } from './main'

const list = new Intl.ListFormat('en', { type: 'conjunction' })
const Start = ({ site, className }: { site: Site; className?: string }) =>
  site.open ? (
    <a href="/register" className={buttonClass('primary', className)}>{site.selling && site.trial_days ? `Try it free for ${site.trial_days} days` : 'Create an account'}</a>
  ) : (
    <p className="text-text-2">New accounts can't be made at the moment.</p>
  )

function Section({ id, title, children }: { id?: string; title: string; children: ReactNode }) {
  return (
    <section id={id} className="mx-auto w-full max-w-6xl scroll-mt-6 px-4 pt-20 md:px-8">
      <h2 className="max-w-2xl text-2xl md:text-3xl">{title}</h2>
      {children}
    </section>
  )
}

/** Only what ClipForge does today. No invented customers, numbers or quotes. */
export function Landing({ site }: { site: Site }) {
  useTitle('Clips for all your clients')
  const names = site.platforms.map((p) => PLATFORM[p as Platform])
  const steps: [string, string][] = [
    ['Upload the long video', 'A podcast, a talk, a webinar. ClipForge listens to it and picks the moments that stand on their own, and says why it picked them.'],
    ['Look through the clips', "Each clip has captions and the client's logo, colours and font. Trim it, reword it, or throw it out in the editor."],
    ['Get the client’s yes', 'Send one link. Your client watches on the phone, approves or asks for a change, and needs no account.'],
    ['Plan, post and report', names.length
      ? `Approved clips go out on ${list.format(names)} at the time you chose. A report with your logo shows what they did.`
      : 'Plan approved clips in a calendar for all clients. A report with your logo shows what they did.'],
  ]
  const facts: [string, string][] = [
    ['Clients stay apart', "Every client has their own brand, videos, accounts and team. An editor sees the clients they work for, and nothing else."],
    ['Nothing goes out without a yes', 'Only an approved clip can be planned. If somebody changes it afterwards, it needs a new yes.'],
    ['Your AI key, your costs', 'Connect the AI provider you already use, and set a monthly limit. You see what every request cost.'],
    ['Honest numbers', 'Results come from the platforms, with the day they were read. If a number is missing, the report says so.'],
    ['Advice for one client at a time', 'After enough posts, ClipForge shows what works for this client. It never uses one client’s results for another.'],
    ['Leave whenever you want', 'Download every clip and all data in one file. Cancel in two clicks, and use the month you paid for.'],
  ]
  const questions: [string, string][] = [
    ...(site.selling && site.trial_days ? [['Do I need a card to try it?', 'No. When the trial ends, the workspace is paused until you choose a plan. Nothing is charged by itself.'] as [string, string]] : []),
    ['Do my clients need an account?', 'No. They get a link by email and confirm once, with a code, that it is them. They cost you no seat.'],
    ['Can I use videos from YouTube?', 'You upload files, or pick them in Google Drive when it is set up. ClipForge doesn’t download videos from links.'],
    ['Which languages work?', 'Speech is recognised in many languages. Captions come in Latin scripts and Hindi. Chinese, Japanese and Thai captions don’t work yet.'],
    ['Will my clips go viral?', 'Nobody can promise that. ClipForge gives each clip a score with its reasons, and you decide.'],
  ]
  return (
    <>
      <div className="mx-auto grid w-full max-w-6xl items-center gap-x-10 px-4 md:px-8 lg:grid-cols-[1fr_1.1fr]">
        <div className="py-14 lg:py-28">
          <h1 className="text-[2.5rem] leading-[1.08] text-balance md:text-[3.25rem]">One long video. A week of clips, for every client.</h1>
          <p className="mt-5 max-w-lg text-xl text-text-2">ClipForge is for agencies that make short videos. It finds the good moments, puts them in each client's brand, gets the approval and keeps the calendar.</p>
          <div className="mt-8 flex flex-wrap items-center gap-3">
            <Start site={site} />
            {site.selling && <a href="#prices" className={buttonClass('ghost')}>See the prices</a>}
          </div>
        </div>
        <div className="relative h-full min-h-120 [mask-image:radial-gradient(closest-side,black_55%,transparent)] max-lg:hidden [&>div]:absolute [&>div]:inset-0 [&>div]:border-0 [&>div]:bg-transparent">
          <Stage />
        </div>
      </div>

      <Section title="From the recording to the report">
        <ol className="mt-8 grid gap-x-10 border-t border-line md:grid-cols-2">
          {steps.map(([title, words], i) => (
            <li key={title} className="flex gap-5 border-b border-line py-6">
              <span className="tabular w-6 shrink-0 font-display text-2xl font-semibold text-accent-text" aria-hidden>{i + 1}</span>
              <div><h3 className="text-xl">{title}</h3><p className="mt-1.5 text-lg text-text-2">{words}</p></div>
            </li>
          ))}
        </ol>
      </Section>

      <Section title="Made for more than one client">
        <dl className="mt-8 grid gap-x-10 gap-y-8 sm:grid-cols-2 lg:grid-cols-3">
          {facts.map(([t, d]) => (
            <div key={t}><dt className="font-display text-lg font-semibold">{t}</dt><dd className="mt-1 text-lg text-text-2">{d}</dd></div>
          ))}
        </dl>
      </Section>

      <Section id="prices" title="Prices">
        {site.selling && site.plans.length ? (
          <>
            <p className="mt-2 text-lg text-text-2">
              {site.trial_days > 0 && `Your first ${site.trial_days} days are free, without a card. `}A month at a time.{site.tax_percent > 0 && ` Prices are without ${site.tax_percent}% GST.`}
            </p>
            <ul className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              {site.plans.map((p) => (
                <li key={p.id} className="rounded-panel border border-line bg-surface-1 p-5 shadow-edge">
                  <h3 className="text-lg">{p.name}</h3>
                  <p className="mt-2"><span className="tabular text-2xl font-semibold">{money(p.net, 'INR')}</span> <span className="text-text-2">a month</span></p>
                  {site.tax_percent > 0 && <p className="text-sm text-text-3">{money(p.total, 'INR')} with GST</p>}
                  <ul className="mt-4 grid gap-1.5 text-text-2">
                    {LIMITS.map(([key, words]) => p.limits[key] !== undefined && (
                      <li key={key} className="flex gap-2"><Check size={16} className="mt-0.75 shrink-0 text-text-3" aria-hidden /> {words(p.limits[key]!)}</li>
                    ))}
                  </ul>
                </li>
              ))}
            </ul>
            <p className="mt-5 text-lg text-text-2">Every plan has every feature. {site.email && <>Need more? Write to <a href={`mailto:${site.email}`} className="text-accent-text underline underline-offset-2">{site.email}</a>.</>}</p>
          </>
        ) : (
          <p className="mt-3 max-w-2xl text-lg text-text-2">Nothing is sold yet. You can use ClipForge for free, within the limits that your workspace shows.</p>
        )}
      </Section>

      <Section title="Before you ask">
        <dl className="mt-6 max-w-3xl divide-y divide-line border-y border-line">
          {questions.map(([q, a]) => (
            <div key={q} className="py-5"><dt className="text-lg font-medium">{q}</dt><dd className="mt-1 text-lg text-text-2">{a}</dd></div>
          ))}
        </dl>
      </Section>

      <div className="mx-auto w-full max-w-6xl px-4 py-20 md:px-8">
        <p className="mb-6 max-w-xl font-display text-2xl font-semibold text-balance">Take one video you already have, and see which moments it finds.</p>
        <Start site={site} />
      </div>
    </>
  )
}
