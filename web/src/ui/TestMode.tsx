import { FlaskConical } from 'lucide-react'

/** Nobody may mistake a stand-in for a real platform. */
export function TestMode() {
  return (
    <p className="mb-5 flex items-center gap-3 rounded-panel border border-warning/40 bg-warning/6 px-5 py-3 text-text">
      <FlaskConical size={18} className="shrink-0 text-warning" aria-hidden />
      <span><strong className="font-medium">Test platforms.</strong> This server uses stand-ins for YouTube, Instagram, Facebook and TikTok. Nothing here reaches a real account.</span>
    </p>
  )
}
