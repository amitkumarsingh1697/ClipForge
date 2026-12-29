// The page behind the link to a report. Like the portal, it has no router and no menu.
import { QueryClientProvider, useMutation, useQuery } from '@tanstack/react-query'
import { Download, FileText } from 'lucide-react'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { api, ApiFailure, get } from '@/api/client'
import { queryClient } from '@/lib/query'
import { useTitle } from '@/lib/title'
import { Button } from '@/ui/Button'
import { Failure, Skeleton } from '@/ui/Page'
import { toast, Toasts } from '@/ui/toast'
import { ReportHeader, ReportNumbers, type ReportPage } from './ReportView'
import '../styles.css'

const token = new URLSearchParams(location.hash.slice(1)).get('token') ?? ''
const link = { params: { header: { 'x-report-link': token } } }

/** The secret goes in a header, so a plain link to the file can't work. */
function useFile(kind: 'pdf' | 'csv', title: string) {
  return useMutation({
    mutationFn: () => get<unknown>(kind === 'pdf' ? api.GET('/api/v1/report/pdf', { ...link, parseAs: 'blob' }) : api.GET('/api/v1/report/csv', { ...link, parseAs: 'blob' })),
    onSuccess: (file) => {
      const a = document.createElement('a')
      a.href = URL.createObjectURL(file as Blob)
      a.download = `${title}.${kind}`
      a.click()
      setTimeout(() => URL.revokeObjectURL(a.href), 60_000)
    },
    onError: toast.bad,
  })
}

function Report({ page }: { page: ReportPage }) {
  useTitle(page.title)
  const pdf = useFile('pdf', page.title)
  const csv = useFile('csv', page.title)
  return (
    <div className="mx-auto w-full max-w-5xl px-4 py-6 md:px-8 md:py-8">
      <main className="grid grid-cols-[minmax(0,1fr)] gap-6">
        <header className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
          <h1 className="min-w-0 text-2xl break-words">{page.title}</h1>
          <div className="flex flex-wrap gap-2">
            <Button icon={FileText} busy={pdf.isPending} onClick={() => pdf.mutate()}>Download PDF</Button>
            <Button look="ghost" icon={Download} busy={csv.isPending} onClick={() => csv.mutate()}>CSV</Button>
          </div>
        </header>
        <ReportHeader page={page} />
        <ReportNumbers page={page} />
      </main>
      <footer className="mt-10 border-t border-line pt-4 text-sm text-text-2">Made with ClipForge</footer>
      <Toasts />
    </div>
  )
}

function Guest() {
  const page = useQuery({ queryKey: ['report'], queryFn: () => get(api.GET('/api/v1/report', link)), enabled: !!token, refetchOnWindowFocus: false })
  if (!token || (page.error instanceof ApiFailure && page.error.code === 'link_closed')) {
    return (
      <main className="grid min-h-dvh place-content-center justify-items-center gap-3 p-6 text-center">
        <h1 className="text-2xl">This link doesn't work any more</h1>
        <p className="max-w-md text-text-2">It has expired, was withdrawn, or is not complete. Please ask the agency for a new one.</p>
      </main>
    )
  }
  if (page.data) return <Report page={page.data} />
  return <main>{page.error ? <Failure error={page.error} retry={() => void page.refetch()} /> : <Skeleton />}</main>
}

addEventListener('hashchange', () => location.reload()) // another link in the same tab
createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <Guest />
    </QueryClientProvider>
  </StrictMode>,
)
