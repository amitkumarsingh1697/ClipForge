import type { Source } from '@/lib/content'

const RISK = { low: 'Low copyright risk', medium: 'Some copyright risk', high: 'High copyright risk', unknown: 'Copyright risk unknown' }
const EARNS = { likely: 'The original probably earns money from ads.', unlikely: 'The original probably earns no money from ads.', unknown: null }

/** What the site shows about a video from a link, and what to make of it. */
export function Rights({ rights: r }: { rights: NonNullable<Source['rights']> }) {
  return (
    <section aria-label="Copyright" className="mt-3 grid gap-3 rounded-control border border-line bg-canvas p-4">
      <h3 className="font-medium">{RISK[r.risk]}</h3>
      <ul className="grid list-disc gap-1.5 pl-5">
        {r.reasons.map((x) => <li key={x}>{x}</li>)}
      </ul>
      {EARNS[r.monetised] && <p>{EARNS[r.monetised]}</p>}
      <p className="font-medium">What helps</p>
      <ul className="grid list-disc gap-1.5 pl-5">
        {r.advice.map((x) => <li key={x}>{x}</li>)}
      </ul>
      <p className="text-sm text-text-3">A guess from what the site shows, not legal advice.</p>
    </section>
  )
}
