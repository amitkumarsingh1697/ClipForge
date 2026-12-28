import { Outlet } from '@tanstack/react-router'
import { Logo } from '@/ui/Status'

/** The frame around sign-in and the pages that emails link to. */
export function Door() {
  return (
    <div className="stage-light grid min-h-dvh lg:grid-cols-[minmax(28rem,1fr)_1.25fr]">
      <main className="flex flex-col px-6 py-8 sm:px-12">
        <p className="flex items-center gap-2.5 font-display text-lg font-bold">
          <Logo /> ClipForge
        </p>
        <div className="animate-page m-auto w-full max-w-sm py-10">
          <Outlet />
        </div>
        <p className="text-sm text-text-3">Long videos in, branded clips out, for every client.</p>
      </main>
      <Still />
    </div>
  )
}

/** What ClipForge does, as a picture: a long recording with the good moments lifted out of it. */
function Still() {
  const cuts: Record<number, number> = { 2: 9 / 16, 5: 9 / 16, 8: 9 / 16 }
  return (
    <div aria-hidden className="relative flex items-center overflow-hidden border-l border-line bg-surface-1 max-lg:hidden">
      <div className="w-full [transform:perspective(1400px)_rotateX(16deg)_rotateY(-20deg)_rotateZ(5deg)_scale(1.12)]">
        <div className="flex gap-2 border-y border-line bg-canvas py-5 shadow-float">
          {Array.from({ length: 11 }, (_, i) => (
            <span
              key={i}
              className={
                i in cuts
                  ? 'aspect-[9/16] w-[11%] shrink-0 -translate-y-9 rounded-control border border-accent-text/50 bg-linear-to-b from-surface-3 to-accent/50 shadow-float'
                  : 'w-[8%] shrink-0 rounded-[3px] border border-line bg-surface-2'
              }
            />
          ))}
        </div>
      </div>
    </div>
  )
}
