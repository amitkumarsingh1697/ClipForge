// Opens Google's own window for picking files. It is a page of its own, because Google's script may run only here
// (app/core/http_security.py). ClipForge sees the picked files and nothing else in the Drive.
import { QueryClientProvider, useMutation, useQuery } from '@tanstack/react-query'
import { StrictMode, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { api, ApiFailure, get, setCsrf, type Schemas } from '@/api/client'
import { plural } from '@/lib/format'
import { goToDrive, homeFromDrive } from '@/lib/drive'
import { queryClient } from '@/lib/query'
import { Button, buttonClass } from '@/ui/Button'
import { FormError } from '@/ui/Field'
import { Skeleton } from '@/ui/Page'
import { openPicker } from './picker'
import '../styles.css'

const asked = Object.fromEntries(new URLSearchParams(location.search))
const org_id = asked.org ?? asked.state?.split('.')[0]?.replace(/^(.{8})(.{4})(.{4})(.{4})(.{12})$/, '$1-$2-$3-$4-$5') ?? ''
const home = homeFromDrive()

async function open(): Promise<Schemas['DriveWindow']> {
  setCsrf((await get(api.GET('/api/v1/me'))).csrf_token)
  if (!asked.code) return get(api.GET('/api/v1/orgs/{org_id}/projects/{project_id}/drive', { params: { path: { org_id, project_id: asked.project ?? '' } } }))
  const found = await get(api.POST('/api/v1/orgs/{org_id}/drive/finish', { params: { path: { org_id } }, body: { state: asked.state!, code: asked.code } }))
  history.replaceState(null, '', `/drive?org=${org_id}&project=${found.project_id}`) // the code works once
  return found
}

/** Google's window, for as long as this is on the page. */
function Picker({ page, onPick, onProblem }: { page: Schemas['DriveWindow']; onPick: (ids: string[]) => void; onProblem: (e: Error) => void }) {
  useEffect(() => {
    let on = true
    let close = () => {}
    openPicker(page, (ids) => (ids ? onPick(ids) : location.replace(page.back))).then(
      (c) => (on ? (close = c) : c()),
      (e: Error) => on && onProblem(e),
    )
    return () => {
      on = false
      close()
    }
  }, [page, onPick, onProblem])
  return null
}

function Drive() {
  const w = useQuery({ queryKey: ['drive'], queryFn: open, retry: false, staleTime: Infinity, refetchOnWindowFocus: false })
  const path = { org_id, project_id: w.data?.project_id ?? asked.project ?? '' }
  const back = w.data?.back ?? home
  const add = useMutation({
    mutationFn: (file_ids: string[]) => get(api.POST('/api/v1/orgs/{org_id}/projects/{project_id}/drive/files', { params: { path }, body: { file_ids } })),
    onSuccess: (r) => {
      if (!r.refused.length) location.replace(back)
    },
  })
  const sign = useMutation({ mutationFn: () => goToDrive(org_id, path.project_id, back, true) })
  const leave = useMutation({
    mutationFn: () => get(api.DELETE('/api/v1/orgs/{org_id}/drive', { params: { path: { org_id } } })),
    onSuccess: () => location.replace(back),
  })
  const [problem, setProblem] = useState<Error | null>(null)
  const [times, setTimes] = useState(0) // the window can be opened again
  const page = w.data
  const again = () => {
    setProblem(null)
    add.reset()
    setTimes(times + 1)
  }
  const error = w.error ?? add.error ?? problem
  const expired = error instanceof ApiFailure && error.code === 'drive_sign_in'
  return (
    <main className="mx-auto grid w-full max-w-lg gap-5 p-4 py-16">
      {page && <Picker key={times} page={page} onPick={add.mutate} onProblem={setProblem} />}
      <h1 className="text-2xl">Videos from Google Drive</h1>
      {w.isPending ? (
        <Skeleton rows={2} />
      ) : (
        <>
          {page && !error && !add.data && (
            <p className="text-text-2" role="status">
              {add.isPending ? 'Adding your videos…' : `Pick videos for ${page.project}. ClipForge can open only the files you pick.`}
            </p>
          )}
          <FormError error={error} />
          {!!add.data?.refused.length && (
            <div className="grid gap-3" role="status">
              <p>{plural(add.data.source_ids.length, 'video')} added. {add.data.refused.length === 1 ? 'This one was' : 'These were'} not:</p>
              <ul className="grid gap-2">
                {add.data.refused.map((r, i) => (
                  <li key={i} className="rounded-control border border-line bg-surface-1 px-4 py-3">
                    <p className="font-medium break-words">{r.name}</p>
                    <p className="text-sm text-text-2">{r.why}</p>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <div className="flex flex-wrap gap-2">
            {expired && path.project_id ? (
              <Button look="primary" busy={sign.isPending} onClick={() => sign.mutate()}>Sign in to Google Drive</Button>
            ) : (
              page && (error || add.data) && <Button look="primary" onClick={again}>Pick again</Button>
            )}
            <a href={back} className={buttonClass()}>Back to ClipForge</a>
          </div>
          {page && !expired && (
            <div className="border-t border-line pt-4 text-sm text-text-2">
              <p>Your Google account here: <span className="break-all text-text">{page.email}</span></p>
              <div className="mt-2 flex flex-wrap gap-2">
                <Button look="ghost" busy={sign.isPending} onClick={() => sign.mutate()}>Use another account</Button>
                <Button look="ghost" busy={leave.isPending} onClick={() => leave.mutate()}>Disconnect Google Drive</Button>
              </div>
            </div>
          )}
          <FormError error={sign.error ?? leave.error} />
        </>
      )}
    </main>
  )
}

if (asked.error || (!asked.code && !asked.project)) location.replace(home) // cancelled at Google's sign-in
else
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <QueryClientProvider client={queryClient}>
        <Drive />
      </QueryClientProvider>
    </StrictMode>,
  )
