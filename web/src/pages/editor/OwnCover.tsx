import { useMutation } from '@tanstack/react-query'
import { ImageUp } from 'lucide-react'
import { useRef } from 'react'
import { api, get, type Schemas } from '@/api/client'
import { asJpeg } from '@/lib/picture'
import { useWorkspace } from '@/lib/session'
import { Button } from '@/ui/Button'
import { FormError } from '@/ui/Field'

/** Somebody's own picture for the cover. It is sent at once, and used when the new version is made. */
export function OwnCover({ clipId, has, use }: { clipId: string; has: boolean; use: (p: Schemas['Picture']) => void }) {
  const { id } = useWorkspace()
  const picker = useRef<HTMLInputElement>(null)
  const send = useMutation({
    mutationFn: async (file: File) => {
      const picture = await asJpeg(file)
      return get(api.POST('/api/v1/orgs/{org_id}/clips/{clip_id}/pictures', {
        params: { path: { org_id: id, clip_id: clipId } },
        body: picture as unknown as string, bodySerializer: (b: string) => b as unknown as BodyInit, headers: { 'Content-Type': 'image/jpeg' },
      }))
    },
    onSuccess: use,
  })
  return (
    <>
      <input
        ref={picker}
        type="file"
        accept="image/jpeg,image/png,image/webp"
        aria-label="Cover picture file"
        className="hidden"
        onChange={(e) => {
          const file = e.target.files?.[0]
          if (file) send.mutate(file)
          e.target.value = ''
        }}
      />
      <Button icon={ImageUp} busy={send.isPending} onClick={() => picker.current?.click()}>{has ? 'Use another picture' : 'Use my own picture'}</Button>
      {send.error && <div className="basis-full"><FormError error={send.error} /></div>}
    </>
  )
}
