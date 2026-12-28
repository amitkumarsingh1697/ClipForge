import { ArrowRight, ChevronsLeft } from 'lucide-react'
import { Button } from '@/ui/Button'

/** Page by page instead of endless scrolling: the page stays small, and the back button works. */
export function Pages({ after, next, go }: { after?: string; next: string | null; go: (cursor?: string) => void }) {
  if (!after && !next) return null
  return (
    <nav aria-label="Pages" className="flex justify-between gap-3 border-t border-line p-3">
      {after ? <Button look="ghost" icon={ChevronsLeft} onClick={() => go()}>Newest</Button> : <span />}
      {next && (
        <Button look="ghost" onClick={() => go(next)}>
          Older <ArrowRight size={16} aria-hidden />
        </Button>
      )}
    </nav>
  )
}
