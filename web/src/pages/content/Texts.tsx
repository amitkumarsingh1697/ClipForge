import { Copy } from 'lucide-react'
import { useState } from 'react'
import { IconButton } from '@/ui/Button'
import { Select } from '@/ui/Field'
import { toast } from '@/ui/toast'

const TEXTS = { instagram: 'Instagram', tiktok: 'TikTok', facebook: 'Facebook', youtube_description: 'YouTube description' } as const

/** What is posted with the clip, for each platform. */
export function Texts({ copy }: { copy: Record<string, unknown> }) {
  const found = (Object.keys(TEXTS) as (keyof typeof TEXTS)[]).filter((k) => typeof copy[k] === 'string' && copy[k])
  const [key, setKey] = useState(found[0])
  if (!key) return null
  const text = String(copy[key])
  return (
    <section className="grid gap-2">
      <div className="flex items-end gap-2">
        <div className="grow">
          <Select label="Text for" value={key} onChange={(e) => setKey(e.target.value as keyof typeof TEXTS)}>
            {found.map((k) => (
              <option key={k} value={k}>{TEXTS[k]}</option>
            ))}
          </Select>
        </div>
        <IconButton icon={Copy} label="Copy this text" className="h-10!" onClick={() => void navigator.clipboard.writeText(text).then(() => toast.ok('Copied.'), () => toast.bad('The browser did not allow copying.'))} />
      </div>
      {/* It scrolls, so the keyboard has to reach it */}
      {/* oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
      <div tabIndex={0} role="group" aria-label={`Text for ${TEXTS[key]}`} className="max-h-44 overflow-y-auto rounded-control border border-line bg-canvas p-3 break-words whitespace-pre-wrap text-text-2">
        {text}
      </div>
    </section>
  )
}
