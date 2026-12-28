import { Link } from '@tanstack/react-router'
import { useWorkspace } from '@/lib/session'
import { MOD } from '@/lib/device'
import { Dialog } from '@/ui/Dialog'

const Key = ({ children }: { children: string }) => <kbd className="rounded-[4px] border border-line-strong bg-canvas px-1.5 py-0.5 font-sans text-sm">{children}</kbd>

const STEPS = [
  ['Add a client', 'and confirm that they allow you to use their videos.', '/w/$slug/clients'],
  ['Give the client a brand', 'with colours, logo, captions and voice. The preview is a real render.', '/w/$slug/clients'],
  ['Create a project', 'and choose how many clips you want, how long, and in which shapes.', '/w/$slug/projects'],
  ['Upload a long video.', 'ClipForge finds the best moments and makes the clips. You can close the page once the upload is finished.', '/w/$slug/projects'],
  ['Watch and edit', 'the clips in the Video Library, and send the good ones for review.', '/w/$slug/library'],
  ['Decide in Approvals:', 'approve a clip, or write what should change at which moment.', '/w/$slug/approvals'],
] as const

export function Help({ onClose }: { onClose: () => void }) {
  const { slug } = useWorkspace()
  return (
    <Dialog side title="Help" onClose={onClose}>
      <div className="grid gap-8">
        <section>
          <h3 className="mb-3 text-lg">From a long video to clips</h3>
          <ol className="grid list-decimal gap-3 pl-5 marker:text-text-3">
            {STEPS.map(([name, rest, to]) => (
              <li key={name} className="pl-1 text-text-2">
                <Link to={to} params={{ slug }} onClick={onClose} className="font-medium text-text underline decoration-line-strong hover:decoration-current">{name}</Link> {rest}
              </li>
            ))}
          </ol>
        </section>
        <section>
          <h3 className="mb-3 text-lg">When something does not work</h3>
          <p className="text-text-2">Failed videos and clips say what went wrong, and have a button to try again. An upload that was interrupted goes on when you choose the same file in the same project.</p>
        </section>
        <section>
          <h3 className="mb-3 text-lg">Keyboard</h3>
          <dl className="grid grid-cols-[auto_1fr] items-center gap-x-5 gap-y-2.5 text-text-2">
            <dt className="flex gap-1"><Key>{MOD}</Key><Key>K</Key></dt>
            <dd>Search and go anywhere</dd>
            <dt className="flex gap-1"><Key>J</Key><Key>K</Key></dt>
            <dd>Next and previous clip in a review</dd>
            <dt className="flex gap-1"><Key>A</Key><Key>C</Key></dt>
            <dd>Approve, or request changes</dd>
            <dt><Key>Esc</Key></dt>
            <dd>Close what is open</dd>
          </dl>
        </section>
      </div>
    </Dialog>
  )
}
