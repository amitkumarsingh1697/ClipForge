import { useMutation, useQuery } from '@tanstack/react-query'
import { Link, useParams } from '@tanstack/react-router'
import { Check, Copy, Download, FileText, RotateCcw, Trash2, Undo2 } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { api, get } from '@/api/client'
import { clipQuery } from '@/lib/content'
import { dateTime } from '@/lib/format'
import { queryClient } from '@/lib/query'
import { useWorkspace } from '@/lib/session'
import { POST_KINDS, textsQuery, type PostKind, type Written } from '@/lib/texts'
import { Button, IconButton } from '@/ui/Button'
import { Confirm } from '@/ui/Dialog'
import { fieldError, FormError, Select, TextArea, TextField } from '@/ui/Field'
import { Empty, Loaded, Page, Panel, Trail } from '@/ui/Page'
import { Progress } from '@/ui/Progress'
import { Status } from '@/ui/Status'
import { toast } from '@/ui/toast'

const useChanged = (clipId: string) => {
  const { id } = useWorkspace()
  return () => queryClient.invalidateQueries({ queryKey: textsQuery(id, clipId).queryKey })
}
const titleLabel = (kind: PostKind) => ({ quote_card: 'Who said it', newsletter: 'Subject line' })[kind as string] ?? 'Title'

function New({ clipId }: { clipId: string }) {
  const { id } = useWorkspace()
  const [kind, setKind] = useState<PostKind>('linkedin')
  const changed = useChanged(clipId)
  const make = useMutation({
    mutationFn: ({ title, body }: { title: string; body: string }) => get(api.POST('/api/v1/orgs/{org_id}/clips/{clip_id}/texts', { params: { path: { org_id: id, clip_id: clipId } }, body: { kind, title, body } })),
    onSuccess: changed,
  })
  return (
    <Panel title="Make something new" className="lg:sticky lg:top-20">
      <form
        className="grid gap-4"
        onSubmit={(e: FormEvent<HTMLFormElement>) => {
          e.preventDefault()
          const form = e.currentTarget
          const data = new FormData(form)
          make.mutate({ title: String(data.get('title') ?? ''), body: String(data.get('body') ?? '') }, { onSuccess: () => form.reset() })
        }}
      >
        <Select label="What" value={kind} onChange={(e) => setKind(e.target.value as PostKind)}>
          {Object.entries(POST_KINDS).map(([value, label]) => (
            <option key={value} value={value}>{label}</option>
          ))}
        </Select>
        {kind === 'quote_card' && <TextField label="Who said it" name="title" maxLength={150} optional />}
        <TextArea label={kind === 'quote_card' ? 'Quote' : 'Your own text'} name="body" rows={4} maxLength={10_000} optional hint="Leave it empty and the AI writes it from what is said in the clip, in the voice of the brand." error={fieldError(make.error, 'body')} />
        <FormError error={make.error} shown={['body']} />
        <Button type="submit" look="primary" busy={make.isPending}>Make it</Button>
      </form>
    </Panel>
  )
}

function Item({ text, clipId }: { text: Written; clipId: string }) {
  const { id, org, can } = useWorkspace()
  const [title, setTitle] = useState(text.title)
  const [body, setBody] = useState(text.body)
  const [asking, setAsking] = useState(false)
  const changed = useChanged(clipId)
  const kind = text.kind as PostKind
  const path = { params: { path: { org_id: id, text_id: text.id } } }
  const base_version = text.version
  const save = useMutation({ mutationFn: () => get(api.PUT('/api/v1/orgs/{org_id}/texts/{text_id}', { ...path, body: { base_version, title, body } })), onSuccess: changed })
  const again = useMutation({ mutationFn: () => get(api.POST('/api/v1/orgs/{org_id}/texts/{text_id}/rewrite', { ...path, body: { base_version } })), onSuccess: changed })
  const approve = useMutation({ mutationFn: (approved: boolean) => get(api.PUT('/api/v1/orgs/{org_id}/texts/{text_id}/approval', { ...path, body: { base_version, approved } })), onSuccess: changed, onError: toast.bad })
  const remove = useMutation({ mutationFn: () => get(api.DELETE('/api/v1/orgs/{org_id}/texts/{text_id}', path)), onSuccess: changed })
  const unsaved = title !== text.title || body !== text.body
  const edit = can('clips.edit')
  const file = text.download_url ?? `/api/v1/orgs/${id}/texts/${text.id}/file`
  const name = POST_KINDS[kind]
  return (
    <article aria-label={name}><Panel
      title={name}
      action={
        text.status === 'writing' ? <Status tone="busy">Being made</Status>
          : text.status === 'failed' ? <Status tone="bad">Failed</Status>
            : text.approved_by ? <Status tone="good">Approved</Status> : <Status tone="wait">Draft</Status>
      }
    >
      {text.status === 'writing' ? (
        <Progress label={`Making: ${name}`} />
      ) : (
        <div className="grid gap-4">
          {text.error && <p className="text-danger">{text.error}</p>}
          {text.picture_url && <img src={text.picture_url} alt={`Quote card: ${text.body}`} className="max-h-[28rem] justify-self-center rounded-control" />}
          <TextField label={titleLabel(kind)} value={title} maxLength={150} disabled={!edit} onChange={(e) => setTitle(e.target.value)} />
          <TextArea
            label={kind === 'quote_card' ? 'Quote' : 'Text'} rows={kind === 'quote_card' ? 3 : 10} value={body} maxLength={10_000} disabled={!edit} onChange={(e) => setBody(e.target.value)}
            hint={kind === 'x' ? 'A line with --- separates the posts.' : undefined} error={fieldError(save.error, 'body')}
          />
          {text.notes.map((n) => <p key={n} className="text-warning">{n}</p>)}
          {text.approved_by && text.approved_at && <p className="text-sm text-text-3">Approved by {text.approved_by}, {dateTime(text.approved_at, org.timezone)}. A change takes this back.</p>}
          <FormError error={save.error ?? again.error} shown={['body']} />
          <div className="flex flex-wrap gap-2">
            {edit && (unsaved || (text.status === 'failed' && text.body)) && <Button look="primary" busy={save.isPending} disabled={!body.trim()} onClick={() => save.mutate()}>{unsaved ? 'Save' : 'Keep this text'}</Button>}
            {edit && !unsaved && <Button icon={RotateCcw} busy={again.isPending} onClick={() => again.mutate()}>{text.status === 'failed' ? 'Try again' : 'Write another'}</Button>}
            {can('review.internal') && text.status === 'ready' && !unsaved && (
              <Button icon={text.approved_by ? Undo2 : Check} busy={approve.isPending} onClick={() => approve.mutate(!text.approved_by)}>{text.approved_by ? 'Take approval back' : 'Approve'}</Button>
            )}
            {text.status === 'ready' && !unsaved && (
              <>
                <a href={file} download className="inline-flex h-9 items-center gap-2 rounded-control border border-line-strong px-3.5 font-medium hover:bg-surface-2"><Download size={16} aria-hidden /> Download</a>
                <IconButton icon={Copy} label={`Copy: ${name}`} onClick={() => void navigator.clipboard.writeText(text.body).then(() => toast.ok('Copied.'), () => toast.bad('The browser did not allow copying.'))} />
              </>
            )}
            {edit && <IconButton icon={Trash2} label={`Delete: ${name}`} onClick={() => setAsking(true)} />}
          </div>
        </div>
      )}
      {asking && (
        <Confirm title="Delete this text?" action="Delete" busy={remove.isPending} error={remove.error} onConfirm={() => remove.mutate()} onClose={() => setAsking(false)}>
          This can't be undone.
        </Confirm>
      )}
    </Panel></article>
  )
}

/** What a clip can become besides a video: posts, a quote card, a part of a newsletter. */
export function TextsPage() {
  const { id, slug, can } = useWorkspace()
  const { clipId } = useParams({ from: '/inside/w/$slug/clips/$clipId/texts' })
  const clip = useQuery(clipQuery(id, clipId))
  const texts = useQuery(textsQuery(id, clipId))
  return (
    <Loaded query={clip}>
      {(c) => (
        <Page
          title="Posts from this clip"
          about="For channels that want words or a picture. ClipForge does not publish them: copy or download them when they are approved."
          above={<Trail><Link to="/w/$slug/projects/$projectId" params={{ slug, projectId: c.project_id }} search={{ clip: c.id }}>{c.title ?? 'Clip'}</Link></Trail>}
        >
          <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_22rem]">
            <div className="grid gap-6 max-lg:order-2">
              <Loaded query={texts}>
                {(all) => {
                  const items = all.filter((t) => t.kind !== 'ideas').reverse()
                  return items.length ? items.map((t) => <Item key={`${t.id} ${t.version} ${t.status}`} text={t} clipId={clipId} />) : (
                    <Panel flush><Empty icon={FileText} title="Nothing yet">One clip can also be a LinkedIn post, a thread or a quote card.</Empty></Panel>
                  )
                }}
              </Loaded>
            </div>
            {can('clips.edit') && <New clipId={clipId} />}
          </div>
        </Page>
      )}
    </Loaded>
  )
}
