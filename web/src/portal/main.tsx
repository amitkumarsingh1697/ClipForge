// The page behind the link that people of the client get. It has no router and no menu, so it stays small.
import { QueryClientProvider, useMutation, useQuery } from '@tanstack/react-query'
import { StrictMode, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { api, ApiFailure, get, type Schemas } from '@/api/client'
import { date, plural } from '@/lib/format'
import { queryClient } from '@/lib/query'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { FormError, TextField } from '@/ui/Field'
import { Failure, Skeleton } from '@/ui/Page'
import { Toasts } from '@/ui/toast'
import { Items, steady } from './Items'
import '../styles.css'

const token = new URLSearchParams(location.hash.slice(1)).get('token') ?? ''
const link = { params: { header: { 'x-approval-link': token } } }
const pageKey = ['portal']

/** A code from the mailbox shows that the link is used by the person it was made for. */
function WhoIsThere({ email, onSure, onClose }: { email: string; onSure: () => void; onClose: () => void }) {
  const send = useMutation({ mutationFn: () => get(api.POST('/api/v1/portal/code', link)) })
  const confirm = useMutation({
    mutationFn: (code: string) => get(api.POST('/api/v1/portal/confirm', { ...link, body: { code } })),
    onSuccess: async () => {
      queryClient.setQueryData(pageKey, (p: Schemas['LinkPage'] | undefined) => p && { ...p, confirmed: true })
      onSure()
    },
  })
  return (
    <Dialog title="Is it you?" onClose={onClose}>
      {send.isSuccess ? (
        <form
          className="grid gap-5"
          onSubmit={(e) => {
            e.preventDefault()
            if (!confirm.isPending) confirm.mutate(String(new FormData(e.currentTarget).get('code')).replace(/\s/g, ''))
          }}
        >
          <TextField label="Code" name="code" inputMode="numeric" autoComplete="one-time-code" required maxLength={12} hint={`We sent six digits to ${email}. Look in spam if they don't arrive.`} />
          <FormError error={confirm.error ?? send.error} />
          <div className="flex flex-wrap justify-end gap-2">
            <Button look="ghost" busy={send.isPending} onClick={() => send.mutate()}>Send a new code</Button>
            <Button type="submit" look="primary" busy={confirm.isPending}>Confirm</Button>
          </div>
        </form>
      ) : (
        <div className="grid gap-5">
          <p>Before your first answer we send a code to {email}. You only do this once in this browser.</p>
          <FormError error={send.error} />
          <Button look="primary" className="justify-self-end" busy={send.isPending} onClick={() => send.mutate()}>Send me the code</Button>
        </div>
      )}
    </Dialog>
  )
}

function Portal() {
  const page = useQuery({
    queryKey: pageKey,
    queryFn: async () => steady(await get(api.GET('/api/v1/portal', link))),
    enabled: !!token,
  })
  const [after, setAfter] = useState<{ then: () => void } | null>(null)
  const show = (p: Schemas['LinkPage']) => queryClient.setQueryData(pageKey, steady(p))
  const closed = !token || (page.error instanceof ApiFailure && page.error.code === 'link_closed')
  if (closed) {
    return (
      <main className="grid min-h-dvh place-content-center justify-items-center gap-3 p-6 text-center">
        <h1 className="text-2xl">This link doesn't work any more</h1>
        <p className="max-w-md text-text-2">It has expired, was withdrawn, or is not complete. Please ask the agency for a new one.</p>
      </main>
    )
  }
  if (page.error && !page.data) return <main><Failure error={page.error} retry={() => void page.refetch()} /></main>
  if (!page.data) return <main><Skeleton /></main>
  const p = page.data
  return (
    <div className="mx-auto w-full max-w-5xl px-4 py-6 md:px-8 md:py-8">
      <header className="mb-6 border-b border-line pb-5">
        {p.agency_logo_url ? <img src={p.agency_logo_url} alt={p.agency} className="max-h-12 max-w-48 object-contain" /> : <p className="font-display text-lg font-bold">{p.agency}</p>}
      </header>
      <main>
        <h1 className="text-2xl">Hello {p.reviewer}</h1>
        <p className="mt-1 mb-6 text-text-2">
          {p.asked_by} asks you to look at {plural(p.items.length, 'video')}. This link works until {date(p.expires_at)}.
        </p>
        {p.note && <p className="mb-6 rounded-panel bg-surface-2 px-4 py-3 break-words whitespace-pre-wrap">{p.note}</p>}
        <Items
          page={p}
          portal={{
            decide: async (request_id, body) => show(await get(api.POST('/api/v1/portal/requests/{request_id}/decisions', { params: { ...link.params, path: { request_id } }, body }))),
            comment: async (request_id, body) => show(await get(api.POST('/api/v1/portal/requests/{request_id}/comments', { params: { ...link.params, path: { request_id } }, body }))),
            refresh: () => void page.refetch(),
            sure: (then) => (p.confirmed ? then() : setAfter({ then })),
          }}
        />
      </main>
      <footer className="mt-10 border-t border-line pt-4 text-sm text-text-2">Made with ClipForge</footer>
      {after && (
        <WhoIsThere
          email={p.email}
          onClose={() => setAfter(null)}
          onSure={() => {
            setAfter(null)
            after.then()
          }}
        />
      )}
      <Toasts />
    </div>
  )
}

addEventListener('hashchange', () => location.reload()) // another link in the same tab
createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <Portal />
    </QueryClientProvider>
  </StrictMode>,
)
