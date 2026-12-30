import { useMutation } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { MailCheck } from 'lucide-react'
import { api, get } from '@/api/client'
import { useTitle } from '@/lib/title'
import { Button } from '@/ui/Button'
import { Checkbox, fieldError, FormError, TextField, values } from '@/ui/Field'

export function MailSent({ to, children }: { to: string; children: string }) {
  return (
    <div role="status" className="grid gap-3">
      <MailCheck size={28} className="text-success" aria-hidden />
      <h1 className="text-2xl">Check your email</h1>
      <p className="text-text-2">
        {children} <strong className="font-medium break-all text-text">{to}</strong>. If nothing arrives in a few minutes, look
        in spam.
      </p>
    </div>
  )
}

const Page = ({ to, children }: { to: string; children: string }) => (
  <a href={to} target="_blank" rel="noopener noreferrer" className="text-accent-text underline underline-offset-2">
    {children}
  </a>
)

export function Register() {
  useTitle('Create an account')
  const register = useMutation({
    mutationFn: (v: Record<string, string>) =>
      get(api.POST('/api/v1/auth/register', { body: { name: v.name!, email: v.email!, password: v.password!, accept_terms: true } })),
  })
  const { error } = register
  if (register.isSuccess) {
    return (
      <div className="grid gap-6">
        <MailSent to={register.variables.email!}>Open the link we sent to</MailSent>
        <button type="button" onClick={() => register.reset()} className="justify-self-start text-accent-text hover:underline">
          Use another address, or send it again
        </button>
      </div>
    )
  }
  return (
    <form
      className="grid gap-5"
      onSubmit={(e) => {
        e.preventDefault()
        register.mutate(values(e.currentTarget))
      }}
    >
      <h1 className="text-2xl">Create your account</h1>
      <TextField label="Your name" name="name" autoComplete="name" maxLength={100} required error={fieldError(error, 'name')} />
      <TextField label="Work email" name="email" type="email" autoComplete="username" required error={fieldError(error, 'email')} />
      <TextField
        label="Password"
        name="password"
        type="password"
        autoComplete="new-password"
        minLength={12}
        required
        hint="At least 12 characters. A few random words work well."
        error={fieldError(error, 'password')}
      />
      <Checkbox
        name="accept"
        required
        label={
          <>
            I accept the <Page to="/terms">terms</Page> and have read the <Page to="/privacy">privacy page</Page>
          </>
        }
      />
      <FormError error={error} shown={['name', 'email', 'password']} />
      <Button type="submit" look="primary" busy={register.isPending} className="h-10">
        Create account
      </Button>
      <p className="text-text-2">
        Already have an account?{' '}
        <Link to="/sign-in" className="text-accent-text hover:underline">
          Sign in
        </Link>
      </p>
    </form>
  )
}
