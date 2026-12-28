import { Pause, Play, RotateCcw } from 'lucide-react'
import { useRef, useState } from 'react'
import type { Clip } from '@/lib/content'
import { differences, type Version } from '@/lib/review'
import { Button } from '@/ui/Button'
import { cx } from '@/ui/cx'
import { Watch } from './Watch'

/** Two versions next to each other. They play together, with the sound of the newer one. */
export function Compare({ clip, older, newer }: { clip: Clip; older: Version; newer: Version }) {
  const [a, b] = [useRef<HTMLVideoElement>(null), useRef<HTMLVideoElement>(null)]
  const both = () => [a.current, b.current].filter((v) => v !== null)
  const [playing, setPlaying] = useState(false)
  const found = differences(older, newer)
  const toggle = () => {
    if (playing) both().forEach((v) => v.pause())
    else {
      if (both().every((v) => v.ended)) both().forEach((v) => void (v.currentTime = 0))
      both().forEach((v) => !v.ended && v.play().catch(() => {})) // paused again before it began
    }
    setPlaying(!playing)
  }
  const onTime = () => setPlaying(both().some((v) => !v.paused && !v.ended))
  const side = (v: Version, ref: typeof a, muted: boolean) => (
    <figure className="grid min-w-0 gap-2">
      <Watch small clip={clip} version={v.version} video={ref} muted={muted} onTime={onTime} label={`Version ${v.version}`} />
      <figcaption className="text-center text-sm text-text-2">Version {v.version}</figcaption>
    </figure>
  )
  return (
    <div className="grid gap-4">
      <div className={cx('grid gap-3', clip.format === 'landscape' ? 'sm:grid-cols-2' : 'grid-cols-2')}>
        {side(older, a, true)}
        {side(newer, b, false)}
      </div>
      <div className="flex justify-center gap-2">
        <Button icon={playing ? Pause : Play} onClick={toggle}>{playing ? 'Pause both' : 'Play both'}</Button>
        <Button look="ghost" icon={RotateCcw} onClick={() => both().forEach((v) => void (v.currentTime = 0))}>From the start</Button>
      </div>
      <section aria-label="What is different">
        <h3 className="mb-2 text-base">What is different</h3>
        {found.length ? (
          <dl className="divide-y divide-line rounded-control border border-line">
            {found.map((d) => (
              <div key={d.what} className="grid gap-x-4 gap-y-1 px-3.5 py-2.5 sm:grid-cols-[9rem_minmax(0,1fr)_minmax(0,1fr)]">
                <dt className="text-text-2">{d.what}</dt>
                <dd className="line-clamp-6 break-words whitespace-pre-line text-text-2"><span className="sr-only">Before: </span>{d.before}</dd>
                <dd className="line-clamp-6 break-words whitespace-pre-line"><span className="sr-only">Now: </span>{d.after}</dd>
              </div>
            ))}
          </dl>
        ) : (
          <p className="text-text-2">Nothing: both have the same texts and settings.</p>
        )}
      </section>
    </div>
  )
}
