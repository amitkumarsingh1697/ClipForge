import type { Schemas } from '@/api/client'
import { RANKINGS } from '@/lib/content'

type Reasons = Schemas['Why']
const PARTS: Record<keyof Schemas['Judged'], string> = {
  relevance: 'Fits what you look for', engagement: 'Keeps people watching', completeness: 'Has a beginning and a point', hook: 'Strong first seconds', context: 'Clear without the rest',
}
const PLATFORMS: Record<string, string> = { youtube: 'YouTube', instagram: 'Instagram', tiktok: 'TikTok', facebook: 'Facebook', linkedin: 'LinkedIn' }

function how({ by, livelier_than: share }: Reasons): string {
  if (by === 'viewers') return 'One of the parts that viewers replayed most.'
  if (by === 'live') return 'Something happened in the live stream here.'
  if (by === 'whole') return 'The whole video: it is too short to choose a part.'
  return `Chosen by sound and movement${share ? `: livelier than ${Math.floor(share * 100)}% of the video` : ''}.`
}

/** Why this moment became a clip. It says who judged, so that nobody takes an opinion for a measurement. */
export function Why({ why }: { why: Reasons }) {
  const parts = (Object.keys(PARTS) as (keyof typeof PARTS)[]).filter((p) => why.parts?.[p] != null)
  const fits = [why.audience && `For ${why.audience.charAt(0).toLowerCase()}${why.audience.slice(1)}`, why.platform && `best on ${PLATFORMS[why.platform] ?? why.platform}`].filter(Boolean).join(', ')
  return (
    <section aria-label="Why this moment" className="grid gap-3 rounded-control border border-line bg-canvas p-4">
      <h3 className="font-medium">Why this moment</h3>
      {why.by === 'ai' ? (
        <>
          {why.reason && <p className="break-words">{why.reason}</p>}
          {!!why.flags?.length && (
            <p className="text-warning">Check before posting: {why.flags.join(', ')}.</p>
          )}
          {parts.length > 0 && (
            <ul className="grid gap-1.5 text-sm">
              {parts.map((p) => (
                <li key={p} className="flex items-center justify-between gap-3">
                  <span className="text-text-2">{PARTS[p]}</span>
                  <span className="flex items-center gap-2">
                    <span aria-hidden className="h-1.5 w-20 overflow-hidden rounded-full bg-surface-3">
                      <span className="block h-full origin-left bg-text-2" style={{ transform: `scaleX(${why.parts![p]! / 10})` }} />
                    </span>
                    <span className="tabular w-8 text-right">{why.parts![p]}</span>
                  </span>
                </li>
              ))}
            </ul>
          )}
          {fits && <p className="break-words text-text-2">{fits.charAt(0).toUpperCase() + fits.slice(1)}.</p>}
          <p className="text-sm text-text-3">
            The AI's opinion{why.confidence && `, with ${why.confidence} confidence`}, looking for: {RANKINGS[why.strategy ?? 'engagement'].toLowerCase()}. It is not a forecast of views.
          </p>
        </>
      ) : (
        <p className="text-text-2">{how(why)}</p>
      )}
    </section>
  )
}
