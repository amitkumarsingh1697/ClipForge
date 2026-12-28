import { Outlet } from '@tanstack/react-router'
import { Logo } from '@/ui/Status'
import { Stage } from './Stage'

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
      <Stage />
    </div>
  )
}
