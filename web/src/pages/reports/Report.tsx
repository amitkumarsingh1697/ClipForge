import { useMutation, useQuery } from '@tanstack/react-query'
import { Link, useNavigate, useParams } from '@tanstack/react-router'
import { Copy, Download, FileText, Link2Off, Send, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { api, get, type Schemas } from '@/api/client'
import { ago, date } from '@/lib/format'
import { queryClient } from '@/lib/query'
import { reportLinksQuery, reportQuery, type ReportItem } from '@/lib/reports'
import { useWorkspace } from '@/lib/session'
import { ReportHeader, ReportNumbers } from '@/report/ReportView'
import { Button, buttonClass, IconButton } from '@/ui/Button'
import { Confirm, Dialog } from '@/ui/Dialog'
import { fieldError, FormError, Select, TextArea, TextField, values } from '@/ui/Field'
import { Loaded, Page, Panel, Trail } from '@/ui/Page'
import { Status } from '@/ui/Status'
import { toast } from '@/ui/toast'
import { ReportStatus } from './Reports'

type ReportLink = Schemas['ReportLinkOut']
const changed = (id: string) => Promise.all(['report', 'reports', 'report-links'].map((k) => queryClient.invalidateQueries({ queryKey: ['org', id, k] })))
const copy = (url: string) => void navigator.clipboard.writeText(url).then(() => toast.ok('Copied.'), () => toast.bad('The browser did not allow copying.'))

function SendReport({ report, last, onClose }: { report: ReportItem; last?: ReportLink; onClose: () => void }) {
  const { id, org } = useWorkspace()
  const send = useMutation({
    mutationFn: (v: Record<string, string>) =>
      get(api.POST('/api/v1/orgs/{org_id}/reports/{report_id}/links', {
        params: { path: { org_id: id, report_id: report.id } },
        body: { name: v.name!, email: v.email!, message: v.message?.trim() || null, days: Number(v.days) },
      })),
    onSuccess: () => changed(id),
  })
  if (send.data) {
    const { link, url } = send.data
    return (
      <Dialog title="Sent to the client" onClose={onClose}>
        <div className="grid gap-5">
          <p>{link.name} gets an email at {link.email}. The link works until {date(link.expires_at, org.timezone)}.</p>
          <div className="flex items-end gap-2">
            <div className="grow"><TextField label="The link" readOnly value={url} onFocus={(e) => e.target.select()} hint="You can also send it yourself, for example in a chat. It is shown only now." /></div>
            <IconButton icon={Copy} label="Copy the link" className="mb-6.5 h-10!" onClick={() => copy(url)} />
          </div>
          <Button look="primary" className="justify-self-end" onClick={onClose}>Done</Button>
        </div>
      </Dialog>
    )
  }
  return (
    <Dialog title="Send to the client" onClose={onClose}>
      <form
        className="grid gap-5"
        onSubmit={(e) => {
          e.preventDefault()
          if (!send.isPending) send.mutate(values(e.currentTarget))
        }}
      >
        <TextField label="Name" name="name" required maxLength={80} defaultValue={last?.name} error={fieldError(send.error, 'name')} />
        <TextField label="Email" name="email" type="email" required maxLength={200} defaultValue={last?.email} error={fieldError(send.error, 'email')} hint="They need no account. Everyone who has the link can read this report." />
        <TextArea label="Message" name="message" optional maxLength={2000} hint="It is in the email only." />
        <Select label="The link works for" name="days" defaultValue="90">
          {[7, 30, 90, 365].map((d) => <option key={d} value={d}>{d} days</option>)}
        </Select>
        <FormError error={send.error} shown={['name', 'email']} />
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" look="primary" busy={send.isPending}>Send</Button>
        </div>
      </form>
    </Dialog>
  )
}

const LINK: Record<ReportLink['status'], Parameters<typeof Status>[0]> = {
  open: { tone: 'good', children: 'Works' },
  expired: { tone: 'off', children: 'Expired' },
  revoked: { tone: 'off', children: 'Withdrawn' },
}

/** The emails of a regular report leave a moment later. A person's email left with the click. */
const MAIL: Record<NonNullable<ReportLink['mail']>, Parameters<typeof Status>[0] | null> = {
  due: { tone: 'busy', children: 'Email on its way' },
  sending: { tone: 'busy', children: 'Email on its way' },
  sent: null,
  failed: { tone: 'bad', children: 'Email not sent' },
  unknown: { tone: 'wait', children: 'Email unclear' },
}

function Links({ links }: { links: ReportLink[] }) {
  const { id, org } = useWorkspace()
  const [revoking, setRevoking] = useState<ReportLink | null>(null)
  const revoke = useMutation({
    mutationFn: (report_link_id: string) => get(api.DELETE('/api/v1/orgs/{org_id}/report-links/{report_link_id}', { params: { path: { org_id: id, report_link_id } } })),
    onSuccess: () => setRevoking(null),
    onSettled: () => changed(id),
  })
  if (!links.length) return null
  return (
    <Panel flush title="Sent to">
      <ul aria-label="Links to this report" className="divide-y divide-line">
        {links.map((l) => (
          <li key={l.id} className="flex items-center justify-between gap-3 px-5 py-3">
            <div className="min-w-0">
              <p className="truncate font-medium">{l.name} <span className="font-normal text-text-3">{l.email}</span></p>
              <p className="text-sm text-text-3">
                {l.mail && MAIL[l.mail] ? 'Added' : 'Sent'} {ago(l.created_at)}, {l.opened_at ? `first opened ${ago(l.opened_at)}` : 'not opened yet'}{l.status === 'open' && `, works until ${date(l.expires_at, org.timezone)}`}
              </p>
            </div>
            <div className="flex shrink-0 items-center gap-2">
              <Status {...((l.status === 'open' && !l.opened_at && l.mail && MAIL[l.mail]) || LINK[l.status])} />
              {l.status === 'open' && <IconButton icon={Link2Off} label={`Withdraw the link for ${l.name}`} onClick={() => setRevoking(l)} />}
            </div>
          </li>
        ))}
      </ul>
      {revoking && (
        <Confirm title="Withdraw this link?" action="Withdraw" busy={revoke.isPending} error={revoke.error} onClose={() => setRevoking(null)} onConfirm={() => revoke.mutate(revoking.id)}>
          {revoking.name} can't open the report any more. A file they already downloaded stays with them.
        </Confirm>
      )}
    </Panel>
  )
}

export function Report() {
  const { id, slug, can } = useWorkspace()
  const { reportId } = useParams({ from: '/inside/w/$slug/reports/$reportId' })
  const navigate = useNavigate()
  const report = useQuery(reportQuery(id, reportId))
  const manage = can('reports.send')
  const links = useQuery({ ...reportLinksQuery(id, reportId), enabled: manage }).data ?? []
  const [doing, setDoing] = useState<'send' | 'delete' | null>(null)
  const remove = useMutation({
    mutationFn: () => get(api.DELETE('/api/v1/orgs/{org_id}/reports/{report_id}', { params: { path: { org_id: id, report_id: reportId } } })),
    onSuccess: async () => {
      toast.ok('The report was deleted.')
      await navigate({ to: '/w/$slug/reports', params: { slug } })
      queryClient.removeQueries({ queryKey: ['org', id, 'report', reportId] })
      void queryClient.invalidateQueries({ queryKey: ['org', id, 'reports'] })
    },
  })
  const file = (kind: 'pdf' | 'csv') => `/api/v1/orgs/${id}/reports/${reportId}/${kind}`
  return (
    <Loaded query={report}>
      {(r) => (
        <Page
          title={r.title}
          about={<ReportStatus report={r} />}
          above={<Trail><Link to="/w/$slug/reports" params={{ slug }}>Reports</Link></Trail>}
          actions={
            <>
              {r.status === 'ready' && (
                <>
                  {manage && <Button look="primary" icon={Send} onClick={() => setDoing('send')}>Send to the client</Button>}
                  <a href={file('pdf')} download className={buttonClass()}><FileText size={16} aria-hidden /> PDF</a>
                  <a href={file('csv')} download className={buttonClass()}><Download size={16} aria-hidden /> CSV</a>
                </>
              )}
              {manage && <IconButton icon={Trash2} label="Delete this report" onClick={() => setDoing('delete')} />}
            </>
          }
        >
          <div className="grid grid-cols-[minmax(0,1fr)] gap-6">
            <ReportHeader page={r.page} />
            {r.status === 'ready' ? (
              <ReportNumbers page={r.page} />
            ) : (
              <Panel>
                <div role="status" className="grid justify-items-center gap-2 py-8 text-center">
                  <p className="font-medium">Asking the platforms for their numbers</p>
                  <p className="max-w-md text-text-2">This usually takes less than a minute. If a platform doesn't answer, we ask again a few times, and then the report says what is missing. You can leave this page.</p>
                </div>
              </Panel>
            )}
            <Links links={links} />
          </div>
          {doing === 'send' && <SendReport report={r} last={links[0]} onClose={() => setDoing(null)} />}
          {doing === 'delete' && (
            <Confirm title="Delete this report?" action="Delete" busy={remove.isPending} error={remove.error} onClose={() => setDoing(null)} onConfirm={() => remove.mutate()}>
              Links to it stop working. The posts stay where they are.
            </Confirm>
          )}
        </Page>
      )}
    </Loaded>
  )
}
