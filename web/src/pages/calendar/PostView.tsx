import { useMutation, useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { ExternalLink } from 'lucide-react'
import { useState } from 'react'
import { api, get } from '@/api/client'
import { contentChanged } from '@/lib/content'
import { clientQuery } from '@/lib/data'
import { dateTime } from '@/lib/format'
import { postStatus, useMove, VISIBILITY, type Post } from '@/lib/posts'
import { useWorkspace } from '@/lib/session'
import { PLATFORM } from '@/lib/social'
import { PostNumbers } from '@/pages/analytics/PostNumbers'
import { ClientName } from '@/pages/content/ClientName'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { FormError, TextField, values } from '@/ui/Field'
import { Status } from '@/ui/Status'
import { toast } from '@/ui/toast'
import { useWhen, When } from './When'

export function PostState({ post }: { post: Post }) {
  const { tone, text } = postStatus(post)
  return <Status tone={tone}>{text}</Status>
}

/** The clock that counts for a client. */
export function useZone(clientId?: string): string {
  const { id, org } = useWorkspace()
  const client = useQuery({ ...clientQuery(id, clientId ?? ''), enabled: !!clientId }).data
  return client?.timezone ?? org.timezone
}

function Move({ post, zone, onDone }: { post: Post; zone: string; onDone: () => void }) {
  const when = useWhen(zone, post.at)
  const move = useMove(zone, onDone)
  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        e.preventDefault()
        if (!move.isPending) move.mutate({ post, at: when.iso() })
      }}
    >
      <When when={when} />
      <Button type="submit" busy={move.isPending} className="justify-self-start">Change the time</Button>
    </form>
  )
}

/** Only a person can say whether it is there: trying again could post it twice. */
function Look({ post, onDone }: { post: Post; onDone: () => void }) {
  const { id, can } = useWorkspace()
  const save = useMutation({
    mutationFn: (body: { posted: boolean; link?: string }) =>
      get(api.POST('/api/v1/orgs/{org_id}/posts/{post_id}/resolve', { params: { path: { org_id: id, post_id: post.id } }, body })),
    onSuccess: onDone,
    onSettled: () => contentChanged(id),
  })
  return (
    <div className="grid gap-4 rounded-control border border-warning/40 bg-warning/6 p-4">
      <p>The connection broke at the last step, and {PLATFORM[post.platform]} could not say whether the video is out. Look at the account, so that it isn't posted twice.</p>
      {can('posts.publish') && (
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault()
            if (!save.isPending) save.mutate({ posted: true, link: values(e.currentTarget).link || undefined })
          }}
        >
          <TextField label="Link to the post" name="link" type="url" optional placeholder="https://" />
          <FormError error={save.error} />
          <div className="flex flex-wrap gap-2">
            <Button type="submit" look="primary" busy={save.isPending && save.variables.posted}>It is there</Button>
            <Button busy={save.isPending && !save.variables.posted} onClick={() => save.mutate({ posted: false })}>It is not there</Button>
          </div>
        </form>
      )}
    </div>
  )
}

export function PostDetails({ post, onDone }: { post: Post; onDone: () => void }) {
  const { id, can } = useWorkspace()
  const zone = useZone(post.client_id)
  const [again, setAgain] = useState(false)
  const act = useMutation({
    mutationFn: async (what: 'cancel' | 'retry' | 'public') => {
      const params = { path: { org_id: id, post_id: post.id } }
      if (what === 'cancel') await get(api.POST('/api/v1/orgs/{org_id}/posts/{post_id}/cancel', { params }))
      else if (what === 'public') await get(api.POST('/api/v1/orgs/{org_id}/posts/{post_id}/public', { params }))
      else await get(api.POST('/api/v1/orgs/{org_id}/posts/{post_id}/retry', { params, body: { publish_at: null } }))
    },
    onSuccess: (_, what) => {
      toast.ok({ cancel: 'Cancelled. The clip can be scheduled again.', retry: 'It is being posted.', public: 'Everyone can see the video on YouTube now.' }[what])
      onDone()
    },
    onSettled: () => contentChanged(id),
  })
  const why = post.problem ?? post.error
  const may = can('posts.schedule')
  return (
    <div className="grid gap-5">
      <div className="grid gap-1.5">
        <PostState post={post} />
        {why && <p className={post.status === 'publishing' ? 'text-text-2' : 'text-danger'}>{why}{post.status === 'publishing' && ' It is tried again by itself.'}</p>}
      </div>
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-5 gap-y-1.5 [&_dt]:text-text-3">
        <dt>{PLATFORM[post.platform]}</dt>
        <dd className="break-words">{post.account}</dd>
        <dt>{post.status === 'published' ? 'Posted' : 'Time'}</dt>
        <dd>{dateTime(post.at, zone)} <span className="text-text-3">({zone})</span></dd>
        {post.visibility && (
          <>
            <dt>Who can see it</dt>
            <dd>{VISIBILITY[post.visibility] ?? post.visibility}</dd>
          </>
        )}
      </dl>
      {post.link && <a href={post.link} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 justify-self-start text-accent-text underline">Open the post <ExternalLink size={14} aria-hidden /></a>}
      {post.status === 'published' && can('analytics.view') && <PostNumbers postId={post.id} zone={zone} />}
      {post.status === 'needs_check' && <Look post={post} onDone={onDone} />}
      {post.status === 'scheduled' && may && <Move key={post.at} post={post} zone={zone} onDone={onDone} />}
      <FormError error={act.error} />
      {post.status === 'published' && post.platform === 'youtube' && (post.visibility === 'private' || post.visibility === 'unlisted') && can('posts.publish') && (
        <Button className="justify-self-start" busy={act.isPending} onClick={() => act.mutate('public')}>Make public on YouTube</Button>
      )}
      {may && (post.status === 'scheduled' || post.status === 'failed') && (
        <div className="flex flex-wrap gap-2">
          {post.status === 'failed' && can('posts.publish') && <Button look="primary" busy={act.isPending && act.variables === 'retry'} onClick={() => act.mutate('retry')}>Try again now</Button>}
          {again ? (
            <Button look="danger" busy={act.isPending && act.variables === 'cancel'} onClick={() => act.mutate('cancel')}>Yes, cancel this post</Button>
          ) : (
            <Button onClick={() => setAgain(true)}>Cancel this post</Button>
          )}
        </div>
      )}
    </div>
  )
}

export function PostDialog({ post, onClose }: { post: Post; onClose: () => void }) {
  const { slug } = useWorkspace()
  return (
    <Dialog title={post.title ?? 'Post'} onClose={onClose}>
      <div className="grid gap-5">
        <p className="flex flex-wrap gap-x-4 text-text-2">
          <ClientName clientId={post.client_id} />
          {post.clip_id ? <Link to="/w/$slug/library" params={{ slug }} search={{ clip: post.clip_id }} className="underline hover:text-text">Open the clip</Link> : 'The clip was deleted.'}
        </p>
        <PostDetails post={post} onDone={onClose} />
      </div>
    </Dialog>
  )
}
