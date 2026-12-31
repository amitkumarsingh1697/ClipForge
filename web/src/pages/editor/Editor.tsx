import { useMutation, useQuery } from '@tanstack/react-query'
import { Link, useBlocker, useNavigate, useParams } from '@tanstack/react-router'
import { Pause, Play } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { api, get } from '@/api/client'
import { CAPTIONS, clipQuery, contentChanged, editingQuery, LANGUAGES, projectQuery, SWITCHES, type Clip, type Switch } from '@/lib/content'
import { changes, cropWidth, draftOf, LONGEST, onlyTexts, placed, SHORTEST, trimmed, type Draft, type Editing } from '@/lib/editing'
import { plural } from '@/lib/format'
import { queryClient } from '@/lib/query'
import { useWorkspace } from '@/lib/session'
import { Button } from '@/ui/Button'
import { Confirm } from '@/ui/Dialog'
import { Checkbox, fieldError, FormError, Select, TextArea, TextField } from '@/ui/Field'
import { Choice } from '@/ui/Filter'
import { Failure, Page, Skeleton, Trail } from '@/ui/Page'
import { toast } from '@/ui/toast'
import { Ideas } from './Ideas'
import { Lines } from './Lines'
import { OwnCover } from './OwnCover'
import { Place } from './Place'
import { Stage } from './Stage'
import { clock, Timeline } from './Timeline'

type Tab = 'texts' | 'captions' | 'picture' | 'cover'
const TABS: { value: Tab; label: string }[] = [
  { value: 'texts', label: 'Texts' }, { value: 'captions', label: 'Captions' }, { value: 'picture', label: 'Picture' }, { value: 'cover', label: 'Cover' },
]
const ELSEWHERE: Switch[] = ['captions', 'hook', 'cover_intro'] // their own tabs have them

/** A number of seconds as people type it, taken over when they are done. */
function Seconds({ label, value, set, hint }: { label: string; value: number; set: (t: number) => void; hint?: string }) {
  return (
    <TextField
      key={value}
      label={label}
      hint={hint}
      type="number"
      step={0.1}
      min={0}
      defaultValue={value.toFixed(1)}
      onKeyDown={(e) => e.key === 'Enter' && e.currentTarget.blur()}
      onBlur={(e) => e.target.value && Number(e.target.value) !== Number(value.toFixed(1)) && set(Number(e.target.value))}
    />
  )
}

function Notice({ children }: { children: ReactNode }) {
  return <p className="mb-5 rounded-control border border-warning/40 bg-warning/6 px-4 py-3">{children}</p>
}

function Editor({ clip, first }: { clip: Clip; first: Editing }) {
  const { id, slug } = useWorkspace()
  const navigate = useNavigate()
  const video = useRef<HTMLVideoElement>(null)
  // The start of this work. Asking again only brings new links, because those stop working after ten minutes
  const [editing] = useState(first)
  const links = useQuery(editingQuery(id, clip.id))
  const askedAt = useRef(0)
  const [base] = useState(() => draftOf(editing))
  const [draft, setDraft] = useState(base)
  const [tab, setTab] = useState<Tab>('texts')
  const [now, setNow] = useState(base.start)
  const [playing, setPlaying] = useState(false)
  const project = useQuery(projectQuery(id, clip.project_id)).data

  const copy = editing.work_copy
  const last = copy?.end_s ?? editing.source.duration_s ?? draft.end
  const first_s = copy?.start_s ?? 0
  const found = changes(base, draft)
  const n = Object.keys(found).length
  const back = { to: '/w/$slug/projects/$projectId', params: { slug, projectId: clip.project_id }, search: { clip: clip.id } } as const

  const save = useMutation({
    mutationFn: () => get(api.POST('/api/v1/orgs/{org_id}/clips/{clip_id}/versions', { params: { path: { org_id: id, clip_id: clip.id } }, body: { base_version: editing.version, rewrite: false, ...found } })),
    onSuccess: async (saved) => {
      queryClient.setQueryData(clipQuery(id, clip.id).queryKey, saved)
      void contentChanged(id)
      toast.ok(onlyTexts(found) ? `Version ${saved.version} is ready.` : 'The new version is being made.')
      await navigate({ ...back, ignoreBlocker: true })
    },
  })
  const unsaved = n > 0 && !save.isSuccess
  const leaving = useBlocker({ shouldBlockFn: () => unsaved, enableBeforeUnload: () => unsaved, withResolver: true })

  function seek(t: number) {
    const to = Math.min(last, Math.max(first_s, t))
    setNow(to)
    if (video.current && copy) video.current.currentTime = to - copy.start_s
  }
  function toggle() {
    const v = video.current
    if (!v) return
    if (!v.paused) return v.pause()
    if (now < draft.start || now >= draft.end - 0.15) seek(draft.start)
    v.play().catch(() => {}) // paused again before it began
  }
  // While it plays, look at the time with every picture: the browser's own event comes only four times a second
  useEffect(() => {
    if (!playing || !copy) return
    let frame = 0
    const look = () => {
      const v = video.current
      if (!v) return
      const t = v.currentTime + copy.start_s
      if (t >= draft.end) {
        v.pause()
        setNow(draft.end)
      } else {
        setNow(t)
        frame = requestAnimationFrame(look)
      }
    }
    frame = requestAnimationFrame(look)
    return () => cancelAnimationFrame(frame)
  }, [playing, copy, draft.end])

  const trim = (side: 'start' | 'end', t: number) => {
    const next = trimmed(draft, side, t, first_s, last)
    setDraft(next)
    if (now < next.start || now >= next.end) seek(next.start)
  }
  const effect = (key: Switch) => (
    <Checkbox key={key} label={SWITCHES[key]} checked={draft.effects[key]} onChange={(e) => setDraft({ ...draft, effects: { ...draft.effects, [key]: e.target.checked } })} />
  )
  const other = draft.effects.captions_language !== base.effects.captions_language
  const locked = !editing.source.available
  const share = cropWidth(editing)
  const coverOutside = draft.cover_at !== null && (draft.cover_at < draft.start || draft.cover_at > draft.end)
  return (
    <Page
      wide
      title={`Edit “${base.title || 'Clip'}”`}
      above={
        <Trail>
          <Link to="/w/$slug/projects" params={{ slug }}>Content Studio</Link>
          <span aria-hidden>/</span>
          <Link {...back}>{project?.name ?? 'Project'}</Link>
        </Trail>
      }
      about={n ? `${plural(n, 'change')}, not saved yet` : `Version ${editing.version}. Your changes make a new version, and this one stays.`}
      actions={
        <>
          <Button disabled={!n || save.isPending} onClick={() => setDraft(base)}>Undo all changes</Button>
          <Button look="primary" disabled={!n} busy={save.isPending} onClick={() => save.mutate()}>{n && onlyTexts(found) ? 'Save new version' : 'Make new version'}</Button>
        </>
      }
    >
      {save.error && <div className="mb-5"><FormError error={save.error} /></div>}
      {locked && editing.source.joined && <Notice>This clip is made of other clips, so only the title and the text for posts can be changed. To change more, edit those clips and join them again.</Notice>}
      {locked && !editing.source.joined && <Notice>The original video is no longer stored, so only the title and the text for posts can be changed.</Notice>}
      {!locked && !copy && <Notice>The original can't be shown here, because making the piece to edit with did not work. Your changes still count.</Notice>}
      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
        {!locked && (
          <section aria-label="Preview and length" className="grid min-w-0 gap-4 rounded-panel border border-line bg-surface-1 p-4 shadow-edge">
            {copy && (
              <>
                <Stage
                  editing={editing}
                  draft={draft}
                  video={video}
                  src={links.data?.work_copy?.video_url ?? copy.video_url}
                  now={now}
                  onTime={(t) => !playing && setNow(t + copy.start_s)}
                  onPlaying={setPlaying}
                  onCrop={(crop) => setDraft(placed(draft, now, crop))}
                  onBroken={() => {
                    if (Date.now() - askedAt.current < 60_000) return
                    askedAt.current = Date.now()
                    void links.refetch()
                  }}
                />
                <div className="flex flex-wrap items-center gap-3">
                  <Button icon={playing ? Pause : Play} onClick={toggle}>{playing ? 'Pause' : 'Play'}</Button>
                  <span className="tabular text-text-2">{clock(now)}</span>
                  <span className="grow" />
                  <Button onClick={() => trim('start', now)}>Start here</Button>
                  <Button onClick={() => trim('end', now)}>End here</Button>
                </div>
                <Timeline copy={copy} strip={copy.strip_url} draft={draft} now={now} seek={seek} change={setDraft} />
              </>
            )}
            <div className="grid grid-cols-2 gap-4">
              <Seconds label="Starts at second" value={draft.start} set={(t) => trim('start', t)} />
              <Seconds label="Ends at second" value={draft.end} set={(t) => trim('end', t)} />
            </div>
            <p className="text-sm text-text-3">
              <span className="tabular">{clock(draft.end - draft.start)}</span> long. {SHORTEST} to {LONGEST} seconds are possible. Silent gaps that are cut out make the finished clip shorter.
            </p>
          </section>
        )}
        <section aria-label="What to change" className="grid min-w-0 gap-5 rounded-panel border border-line bg-surface-1 p-4 shadow-edge">
          {!locked && (
            <div className="justify-self-start">
              <Choice label="What to change" value={tab} options={TABS} onChange={setTab} />
            </div>
          )}
          {tab === 'texts' && (
            <>
              <TextField label="Title" value={draft.title} maxLength={100} required onChange={(e) => setDraft({ ...draft, title: e.target.value })} error={fieldError(save.error, 'title')} />
              {!locked && (
                <TextField label="Hook" value={draft.hook} maxLength={80} onChange={(e) => setDraft({ ...draft, hook: e.target.value })} hint="The text over the first seconds. Leave it empty for none." />
              )}
              <TextArea label="Text for posts" rows={6} value={draft.caption} maxLength={2000} onChange={(e) => setDraft({ ...draft, caption: e.target.value })} hint="Leave it empty to have it written automatically." />
              <Ideas clipId={clip.id} hooks={!locked} use={(field, text) => setDraft({ ...draft, [field]: text })} />
            </>
          )}
          {tab === 'captions' && (
            <>
              <div className="grid items-end gap-4 sm:grid-cols-2">
                <Select label="Look of the captions" value={draft.effects.caption_style} disabled={!draft.effects.captions}
                  onChange={(e) => setDraft({ ...draft, effects: { ...draft.effects, caption_style: e.target.value as Draft['effects']['caption_style'] } })}>
                  {Object.entries(CAPTIONS).map(([value, label]) => (
                    <option key={value} value={value}>{label}</option>
                  ))}
                </Select>
                <div className="pb-2.5">{effect('captions')}</div>
              </div>
              <Select label="Language of the captions" value={draft.effects.captions_language} hint={other ? 'The AI translates them when the new version is made. Then you can correct them here.' : undefined}
                onChange={(e) => setDraft({ ...draft, effects: { ...draft.effects, captions_language: e.target.value as Draft['effects']['captions_language'] } })}>
                <option value="spoken">As it is spoken</option>
                {LANGUAGES.map(([code, name]) => <option key={code} value={code}>{name}</option>)}
              </Select>
              {!other && <Lines editing={editing} draft={draft} now={now} seek={seek} change={setDraft} />}
            </>
          )}
          {tab === 'picture' && (
            <>
              {share ? (
                <Place editing={editing} draft={draft} now={now} seek={seek} change={setDraft} />
              ) : (
                <p className="text-text-3">The clip shows the whole width of the original.</p>
              )}
              <fieldset className="grid gap-3">
                <legend className="mb-3 font-medium">Effects</legend>
                {(Object.keys(SWITCHES) as Switch[]).filter((k) => !ELSEWHERE.includes(k)).map(effect)}
              </fieldset>
            </>
          )}
          {tab === 'cover' && (
            <>
              <TextField label="Text on the cover" value={draft.cover_text} maxLength={80} onChange={(e) => setDraft({ ...draft, cover_text: e.target.value })} hint="Leave it empty to have it chosen automatically." />
              <div className="grid gap-2">
                <p className="font-medium">Picture</p>
                <p className="text-text-2">
                  {draft.cover_picture ? 'Your own picture. What doesn’t fit the shape of the clip is cut off.' : draft.cover_at === null ? 'The best moment is chosen automatically.' : coverOutside ? 'The chosen moment is no longer in the clip, so the best one is chosen automatically.' : `The moment at ${clock(draft.cover_at)}.`}
                </p>
                {draft.cover_picture && <img src={draft.cover_picture.url} alt="Your cover" className="max-h-60 max-w-full justify-self-start rounded-control border border-line object-contain" />}
                <div className="flex flex-wrap gap-2">
                  <Button disabled={now < draft.start || now > draft.end} onClick={() => setDraft({ ...draft, cover_picture: null, cover_at: Math.round(now * 100) / 100 })}>Use the moment at {clock(now)}</Button>
                  <OwnCover clipId={clip.id} has={!!draft.cover_picture} use={(cover_picture) => setDraft((d) => ({ ...d, cover_picture }))} />
                  {(draft.cover_at !== null || draft.cover_picture) && <Button onClick={() => setDraft({ ...draft, cover_at: null, cover_picture: null })}>Choose automatically</Button>}
                </div>
              </div>
              {effect('cover_intro')}
            </>
          )}
        </section>
      </div>
      {leaving.status === 'blocked' && (
        <Confirm title="Leave without saving?" action="Leave" onConfirm={leaving.proceed} onClose={leaving.reset}>
          Your changes to this clip are not saved yet.
        </Confirm>
      )}
    </Page>
  )
}

export function EditorPage() {
  const { id } = useWorkspace()
  const { clipId } = useParams({ from: '/inside/w/$slug/clips/$clipId/edit' })
  const clip = useQuery(clipQuery(id, clipId))
  const editing = useQuery(editingQuery(id, clipId))
  const failed = clip.error ?? editing.error
  if (failed) return <Failure error={failed} retry={() => void Promise.all([clip.refetch(), editing.refetch()])} />
  if (!clip.data || !editing.data) return <Skeleton />
  return <Editor key={clipId} clip={clip.data} first={editing.data} />
}
