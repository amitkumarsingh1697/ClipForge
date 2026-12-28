import { useMutation } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { api, get } from '@/api/client'
import { useTitle } from '@/lib/title'
import { Button } from '@/ui/Button'
import { ButtonLink } from '@/ui/ButtonLink'
import { fieldError, FormError, TextField, values } from '@/ui/Field'
import { useLinkToken } from './link'
import { MailSent } from './Register'
import { BadLink } from './VerifyEmail'

export function ForgotPassword() {
  useTitle('Forgot password')
  const ask = useMutation({
    mutationFn: (email: string) => get(api.POST('/api/v1/auth/password/forgot', { body: { email } })),
  })
  if (ask.isSuccess) return <MailSent to={ask.variables}>If this address has an account, a link is on its way to</MailSent>
  return (
    <form
      className="grid gap-5"
      onSubmit={(e) => {
        e.preventDefault()
        ask.mutate(values(e.currentTarget).email!)
      }}
    >
      <div>
        <h1 className="text-2xl">Forgot your password?</h1>
        <p className="mt-1 text-text-2">We email you a link to choose a new one.</p>
      </div>
      <TextField label="Email" name="email" type="email" autoComplete="username" required />
      <FormError error={ask.error} />
      <Button type="submit" look="primary" busy={ask.isPending} className="h-10">
        Send the link
      </Button>
      <Link to="/sign-in" className="justify-self-start text-accent-text hover:underline">
        Back to sign-in
      </Link>
    </form>
  )
}

export function ResetPassword() {
  useTitle('Choose a new password')
  const token = useLinkToken()
  const reset = useMutation({
    mutationFn: (password: string) => get(api.POST('/api/v1/auth/password/reset', { body: { token, password } })),
  })
  if (!token) return <BadLink>Open it again from the email, or ask for a new one with "Forgot password".</BadLink>
  if (reset.isSuccess) {
    return (
      <div role="status" className="grid gap-4">
        <h1 className="text-2xl">Your password was changed</h1>
        <p className="text-text-2">All devices were signed out. Sign in with the new password.</p>
        <ButtonLink to="/sign-in" look="primary">
          Sign in
        </ButtonLink>
      </div>
    )
  }
  return (
    <form
      className="grid gap-5"
      onSubmit={(e) => {
        e.preventDefault()
        reset.mutate(values(e.currentTarget).password!)
      }}
    >
      <h1 className="text-2xl">Choose a new password</h1>
      <TextField
        label="New password"
        name="password"
        type="password"
        autoComplete="new-password"
        minLength={12}
        required
        hint="At least 12 characters."
        error={fieldError(reset.error, 'password')}
      />
      <FormError error={reset.error} shown={['password']} />
      <Button type="submit" look="primary" busy={reset.isPending} className="h-10">
        Save password
      </Button>
    </form>
  )
}
