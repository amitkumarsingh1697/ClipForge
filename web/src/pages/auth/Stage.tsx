import { useEffect, useRef, useState } from 'react'
import { cx } from '@/ui/cx'

type Hints = Navigator & { deviceMemory?: number; connection?: { saveData?: boolean; effectiveType?: string } }

/** The moving picture is an extra. It is not even downloaded where it would bother someone or slow them down. */
function wanted(): boolean {
  const { deviceMemory, connection, hardwareConcurrency } = navigator as Hints
  return (
    matchMedia('(min-width: 64rem)').matches &&
    !matchMedia('(prefers-reduced-motion: reduce)').matches &&
    !connection?.saveData &&
    !/2g|3g/.test(connection?.effectiveType ?? '') &&
    (deviceMemory ?? 8) >= 4 &&
    (hardwareConcurrency || 8) >= 4 &&
    !!document.createElement('canvas').getContext('webgl2')
  )
}

export function Stage() {
  const host = useRef<HTMLDivElement>(null)
  const [moving, setMoving] = useState(false)
  useEffect(() => {
    if (!wanted()) return
    let stop = () => {}
    let gone = false
    const start = () => {
      // After the form can be used
      const wait = setTimeout(() => {
        void import('@/scene/film').then(({ playFilm }) => {
          if (gone || !host.current) return
          stop = playFilm(host.current, () => setMoving(true), () => setMoving(false)).stop
        }).catch(() => {}) // no WebGL, or no connection: the still picture is there
      }, 250)
      stop = () => clearTimeout(wait)
    }
    if (document.readyState === 'complete') start()
    else addEventListener('load', start, { once: true })
    return () => {
      gone = true
      removeEventListener('load', start)
      stop()
    }
  }, [])
  return (
    <div aria-hidden className="relative overflow-hidden border-l border-line bg-surface-1 max-lg:hidden">
      <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(60%_50%_at_50%_45%,rgb(120_96_200/0.22),transparent_75%)]" />
      <div className={cx('absolute inset-0 flex items-center transition-opacity duration-500', moving && 'opacity-0')}>
        <Still />
      </div>
      <div ref={host} data-testid="scene" className={cx('absolute inset-0 transition-opacity duration-500', !moving && 'opacity-0')} />
    </div>
  )
}

/** What ClipForge does, as a picture: a long recording with the good moments lifted out of it. */
function Still() {
  const cuts = [2, 5, 8]
  return (
    <div className="w-full [transform:perspective(1400px)_rotateX(16deg)_rotateY(-20deg)_rotateZ(5deg)_scale(1.12)]">
      <div className="flex gap-2 border-y border-line bg-canvas py-5 shadow-float">
        {Array.from({ length: 11 }, (_, i) => (
          <span
            key={i}
            className={
              cuts.includes(i)
                ? 'aspect-[9/16] w-[11%] shrink-0 -translate-y-9 rounded-control border border-accent-text/50 bg-linear-to-b from-surface-3 to-accent/50 shadow-float'
                : 'w-[8%] shrink-0 rounded-[3px] border border-line bg-surface-2'
            }
          />
        ))}
      </div>
    </div>
  )
}
