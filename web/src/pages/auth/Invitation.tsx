import { useMutation, useQuery } from '@tanstack/react-query'
import { useNavigate } from '@tanstack/react-router'
import { useEffect, useState } from 'react'
import { api, ApiFailure, get } from '@/api/client'
import { queryClient } from '@/lib/query'
import { meQuery, signedOut, workspaceQuery, workspacesQuery } from '@/lib/session'
import { useTitle } from '@/lib/title'
import { Button } from '@/ui/Button'
import { ButtonLink } from '@/ui/ButtonLink'
import { FormError } from '@/ui/Field'
import { useLinkToken, waitingInvitation } from './link'
import { BadLink } from './VerifyEmail'

export function AcceptInvitation() {
  useTitle('Invitation')
  const fromLink = useLinkToken()
  const [token] = useState(() => fromLink || waitingInvitation.get())
  const me = useQuery(meQuery).data
  const navigate = useNavigate()
  useEffect(() => {
    if (fromLink) waitingInvitation.keep(fromLink)
  }, [fromLink])

  const accept = useMutation({
    mutationFn: () => get(api.POST('/api/v1/invitations/accept', { body: { token } })),
    onSuccess: async (org) => {
      waitingInvitation.forget()
      await queryClient.invalidateQueries({ queryKey: workspacesQuery.queryKey })
      queryClient.setQueryData(workspaceQuery(org.slug).queryKey, org)
      await navigate({ to: '/w/$slug', params: { slug: org.slug } })
    },
    onError: (e) => {
      if (e instanceof ApiFailure && ['link_expired', 'already_member'].includes(e.code)) waitingInvitation.forget()
    },
  })
  const signOut = useMutation({ mutationFn: () => get(api.POST('/api/v1/auth/logout')), onSuccess: signedOut })

  if (!token) return <BadLink>Open it again from the invitation email, or ask for a new invitation.</BadLink>
  if (!me) {
    return (
      <div className="grid gap-5">
        <div>
          <h1 className="text-2xl">You are invited</h1>
          <p className="mt-1 text-text-2">
            Sign in, or create an account, with the email address that got the invitation. Then you can join the workspace.
          </p>
        </div>
        <ButtonLink to="/register" look="primary" className="h-10">
          Create an account
        </ButtonLink>
        <ButtonLink to="/sign-in" search={{ next: '/invitation' }} className="h-10">
          I have an account
        </ButtonLink>
      </div>
    )
  }
  return (
    <div className="grid gap-5">
      <div>
        <h1 className="text-2xl">Join the workspace</h1>
        <p className="mt-1 text-text-2">
          You are signed in as <strong className="font-medium text-text">{me.email}</strong>.
        </p>
      </div>
      <FormError error={accept.error ?? signOut.error} />
      <Button look="primary" busy={accept.isPending} onClick={() => accept.mutate()} className="h-10">
        Accept the invitation
      </Button>
      {accept.error instanceof ApiFailure && accept.error.code === 'wrong_account' ? (
        <Button busy={signOut.isPending} onClick={() => signOut.mutate()}>
          Use another account
        </Button>
      ) : (
        accept.error && <ButtonLink to="/">Go to ClipForge</ButtonLink>
      )}
    </div>
  )
}
