import { ImageUp, Trash2 } from 'lucide-react'
import { useRef } from 'react'
import { Button } from './Button'
import { FormError } from './Field'

type Doing<T> = { mutate: (v: T) => void; isPending: boolean; error: unknown }

/** A logo and what can be done with it. `about` says where it appears. */
export function LogoPicker({ url, alt, about, set, remove, disabled }: {
  url: string | null
  alt: string
  about: string
  set: Doing<File>
  remove: Doing<void>
  disabled?: boolean
}) {
  const picker = useRef<HTMLInputElement>(null)
  return (
    <div className="flex flex-wrap items-center gap-5">
      <div className="flex h-24 w-40 items-center justify-center rounded-control border border-line bg-surface-3 p-3">
        {url ? <img src={url} alt={alt} className="max-h-full max-w-full object-contain" /> : <span className="text-sm text-text-2">No logo</span>}
      </div>
      <div className="grid gap-3">
        <p className="max-w-sm text-text-2">A PNG picture up to 2 MB, best with a transparent background. {about}</p>
        <div className={disabled ? 'hidden' : 'flex gap-2'}>
          <input
            ref={picker}
            type="file"
            accept="image/png"
            aria-label="Logo file"
            className="hidden"
            onChange={(e) => {
              const file = e.target.files?.[0]
              if (file) set.mutate(file)
              e.target.value = ''
            }}
          />
          <Button icon={ImageUp} busy={set.isPending} onClick={() => picker.current?.click()}>
            {url ? 'Replace' : 'Choose a file'}
          </Button>
          {url && (
            <Button look="ghost" icon={Trash2} busy={remove.isPending} onClick={() => remove.mutate()}>
              Remove
            </Button>
          )}
        </div>
        <FormError error={set.error} />
      </div>
    </div>
  )
}

/** The API takes the picture as it is, not in a form. */
export const asPng = (file: File) => ({
  body: file as unknown as string, bodySerializer: (b: string) => b as unknown as BodyInit, headers: { 'Content-Type': 'image/png' },
})
