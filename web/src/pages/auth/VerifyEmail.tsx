import { useMutation } from '@tanstack/react-query'
import { Link, useRouter } from '@tanstack/react-router'
import { api, get } from '@/api/client'
import { signedIn } from '@/lib/session'
import { useTitle } from '@/lib/title'
import { Button } from '@/ui/Button'
import { FormError, TextField, values } from '@/ui/Field'
import { useLinkToken, waitingInvitation } from './link'

export function BadLink({ children }: { children: string }) {
  return (
    <div className="grid gap-4">
      <h1 className="text-2xl">This link is not complete</h1>
      <p className="text-text-2">{children}</p>
      <Link to="/sign-in" className="justify-self-start text-accent-text hover:underline">
        Go to sign-in
      </Link>
    </div>
  )
}

export function VerifyEmail() {
  useTitle('Confirm your email')
  const token = useLinkToken()
  const router = useRouter()
  const verify = useMutation({
    mutationFn: (v: Record<string, string>) =>
      get(api.POST('/api/v1/auth/verify-email', { body: { token, password: v.password! } })),
    onSuccess: (answer) => {
      signedIn(answer)
      router.history.push(waitingInvitation.get() ? '/invitation' : '/')
    },
  })
  if (!token) return <BadLink>Open it again from the email. If that does not help, sign in and we send you a new one.</BadLink>
  return (
    <form
      className="grid gap-5"
      onSubmit={(e) => {
        e.preventDefault()
        verify.mutate(values(e.currentTarget))
      }}
    >
      <div>
        <h1 className="text-2xl">Confirm your email</h1>
        <p className="mt-1 text-text-2">Enter the password you chose, and you are in.</p>
      </div>
      <TextField label="Password" name="password" type="password" autoComplete="current-password" required />
      <FormError error={verify.error} />
      <Button type="submit" look="primary" busy={verify.isPending} className="h-10">
        Confirm and sign in
      </Button>
    </form>
  )
}
