import { useQuery } from '@tanstack/react-query'
import { AtSign, Check, MessageSquare, RotateCcw, Trash2 } from 'lucide-react'
import { useRef, useState } from 'react'
import type { Clip } from '@/lib/content'
import { peopleQuery } from '@/lib/data'
import { ago, duration, plural } from '@/lib/format'
import { commentsQuery, mentioned, threads, type Comment } from '@/lib/review'
import { useWorkspace } from '@/lib/session'
import { Button, IconButton } from '@/ui/Button'
import { cx } from '@/ui/cx'
import { Confirm } from '@/ui/Dialog'
import { Checkbox, FormError, TextArea } from '@/ui/Field'
import { Menu, MenuItem } from '@/ui/Menu'
import { Loaded } from '@/ui/Page'
import { useComments } from './actions'

/** Writing a comment or an answer. A person's name is put into the text, and they count as mentioned while it is there. */
function Write({ clip, label, action, busy, error, onSend, onFocus, onCancel, children, focused, about }: {
  clip: Clip
  label: string
  action: string
  busy: boolean
  error: unknown
  onSend: (text: string, mentions: string[], visibility: Comment['visibility'], done: () => void) => void
  onFocus?: () => void
  onCancel?: () => void
  children?: React.ReactNode
  focused?: boolean
  about?: Comment // what this answers
}) {
  const { id, can } = useWorkspace()
  // Nobody writes to the client by accident: it is chosen each time, except when answering them
  const mayTell = can('clients.manage', 'posts.schedule') && about?.visibility !== 'internal'
  const [tell, setTell] = useState(mayTell && about?.visibility === 'client')
  const people = useQuery(peopleQuery(id, clip.client_id)).data ?? []
  const [text, setText] = useState('')
  const form = useRef<HTMLFormElement>(null)
  const caret = useRef<number | null>(null)
  /** Goes on writing after the name, once the menu has closed. */
  const goOn = () => {
    if (caret.current === null) return false
    const box = form.current!.querySelector('textarea')!
    box.focus()
    box.setSelectionRange(caret.current, caret.current)
    caret.current = null
    return true
  }
  const send = () => !busy && text.trim() && onSend(text.trim(), mentioned(text, people), tell ? 'client' : 'internal', () => {
    setText('')
    setTell(false)
  })
  const name = (who: string) => {
    const box = form.current!.querySelector('textarea')!
    const at = box.selectionStart
    const before = text.slice(0, at)
    const put = `${before && !/\s$/.test(before) ? ' ' : ''}@${who} `
    setText(before + put + text.slice(at))
    caret.current = at + put.length
  }
  return (
    <form
      ref={form}
      className="grid gap-3"
      onSubmit={(e) => {
        e.preventDefault()
        send()
      }}
    >
      <TextArea
        label={label}
        value={text}
        rows={2}
        maxLength={2000}
        // It was opened to be written in
        // oxlint-disable-next-line jsx-a11y/no-autofocus
        autoFocus={focused}
        onFocus={onFocus}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => e.key === 'Enter' && (e.metaKey || e.ctrlKey) && send()}
      />
      {children}
      {mayTell && <Checkbox checked={tell} onChange={(e) => setTell(e.target.checked)} label="The client can read this" hint={tell ? undefined : 'Now only your team sees it.'} />}
      <FormError error={error} />
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" busy={busy} disabled={!text.trim()}>{action}</Button>
        {people.length > 0 && (
          <Menu align="start" focusAfter={goOn} trigger={<IconButton icon={AtSign} label="Mention someone" />}>
            {people.map((p) => (
              <MenuItem key={p.id} onSelect={() => name(p.name)}>{p.name}</MenuItem>
            ))}
          </Menu>
        )}
        {onCancel && <Button look="ghost" onClick={onCancel}>Cancel</Button>}
      </div>
    </form>
  )
}

function Text({ comment }: { comment: Comment }) {
  const names = comment.mentions.map((m) => `@${m.name}`).toSorted((a, b) => b.length - a.length)
  let parts: { text: string; name?: boolean }[] = [{ text: comment.body }]
  for (const n of names) {
    parts = parts.flatMap((p) => (p.name ? [p] : p.text.split(n).flatMap((text, i) => (i ? [{ text: n, name: true }, { text }] : [{ text }]))))
  }
  return (
    <p className="break-words whitespace-pre-wrap">
      {parts.map((p, i) => (p.name ? <span key={i} className="font-medium text-accent-text">{p.text}</span> : p.text))}
    </p>
  )
}

function Head({ comment: c }: { comment: Comment }) {
  return (
    <p className="text-sm text-text-2">
      <span className="font-medium text-text">{c.author}</span>{c.from_client && ' (client)'} {ago(c.created_at)}
      {c.visibility === 'client' && !c.from_client && <span className="block text-info">The client can read this</span>}
    </p>
  )
}

export function Comments({ clip, version, now, show, pause }: {
  clip: Clip
  version: number // the one that is on the screen
  now: number
  show: (version: number, at: number | null) => void
  pause: () => void
}) {
  const { id } = useWorkspace()
  const comments = useQuery(commentsQuery(id, clip.id))
  const { add, resolve, remove } = useComments(clip.id)
  const [timed, setTimed] = useState(true)
  const [answering, setAnswering] = useState<string | null>(null)
  const [deleting, setDeleting] = useState<Comment | null>(null)
  const [showDone, setShowDone] = useState(false)
  return (
    <div className="grid gap-5">
      <Write
        clip={clip}
        label="New comment"
        action="Add comment"
        busy={add.isPending && !add.variables.parent_id}
        error={add.variables?.parent_id ? null : add.error}
        onFocus={pause}
        onSend={(body, mentions, visibility, done) => add.mutate({ version, body, mentions, visibility, at_s: timed ? Math.round(now * 100) / 100 : null }, { onSuccess: done })}
      >
        <Checkbox checked={timed} onChange={(e) => setTimed(e.target.checked)} label={<>About the moment at <span className="tabular">{duration(Math.floor(now))}</span></>} />
      </Write>
      <Loaded query={comments} rows={2}>
        {(all) => {
          const found = threads(all)
          const done = found.filter((t) => t.first.resolved_at)
          const shown = showDone ? found : found.filter((t) => !t.first.resolved_at)
          return (
            <>
              {shown.length === 0 && <p className="flex items-center gap-2.5 text-text-2"><MessageSquare size={18} className="text-text-3" aria-hidden /> {done.length ? 'Everything is done.' : 'No comments yet.'}</p>}
              <ul aria-label="Comments" className="grid gap-3 empty:hidden">
                {shown.map(({ first: c, answers }) => (
                  <li key={c.id} className={cx('grid gap-2.5 rounded-control border border-line bg-canvas p-3.5', c.resolved_at && 'opacity-75')}>
                    <div className="flex items-start justify-between gap-2">
                      <div className="grid gap-1">
                        <Head comment={c} />
                        {(c.at_s !== null || c.version !== version) && (
                          <button type="button" onClick={() => show(c.version, c.at_s)} className="tabular justify-self-start text-sm text-accent-text underline max-md:min-h-8">
                            {[c.at_s !== null && `At ${duration(Math.floor(c.at_s))}`, c.version !== version && `version ${c.version}`].filter(Boolean).join(', ').replace(/^v/, 'V')}
                          </button>
                        )}
                      </div>
                      <div className="-mt-1.5 -mr-1.5 flex">
                        <IconButton icon={c.resolved_at ? RotateCcw : Check} label={c.resolved_at ? 'Open again' : 'Mark as done'} onClick={() => resolve.mutate(c)} />
                        {c.mine && <IconButton icon={Trash2} label="Delete this comment" onClick={() => setDeleting(c)} />}
                      </div>
                    </div>
                    <Text comment={c} />
                    {answers.length > 0 && (
                      <ul aria-label="Answers" className="grid gap-3 border-l-2 border-line pl-3.5">
                        {answers.map((a) => (
                          <li key={a.id} className="flex items-start justify-between gap-2">
                            <div className="min-w-0"><Head comment={a} /><Text comment={a} /></div>
                            {a.mine && <IconButton icon={Trash2} label="Delete this answer" onClick={() => setDeleting(a)} />}
                          </li>
                        ))}
                      </ul>
                    )}
                    {answering === c.id ? (
                      <Write
                        focused
                        about={c}
                        clip={clip}
                        label="Your answer"
                        action="Answer"
                        busy={add.isPending}
                        error={add.variables?.parent_id ? add.error : null}
                        onCancel={() => setAnswering(null)}
                        onSend={(body, mentions, visibility) => add.mutate({ version: c.version, body, mentions, visibility, parent_id: c.id }, { onSuccess: () => setAnswering(null) })}
                      />
                    ) : (
                      !c.resolved_at && <Button look="ghost" className="-ml-3.5 justify-self-start" onClick={() => setAnswering(c.id)}>Answer</Button>
                    )}
                  </li>
                ))}
              </ul>
              {done.length > 0 && <Button look="ghost" className="justify-self-start" onClick={() => setShowDone(!showDone)}>{showDone ? 'Hide' : 'Show'} {plural(done.length, 'finished comment')}</Button>}
            </>
          )
        }}
      </Loaded>
      {deleting && (
        <Confirm title={deleting.parent_id ? 'Delete this answer?' : 'Delete this comment?'} action="Delete" busy={remove.isPending} error={remove.error} onClose={() => setDeleting(null)} onConfirm={() => remove.mutate(deleting, { onSuccess: () => setDeleting(null) })}>
          {deleting.parent_id ? 'It disappears for everyone.' : 'It disappears for everyone, with its answers.'}
        </Confirm>
      )}
    </div>
  )
}
