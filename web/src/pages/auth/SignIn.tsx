import { useMutation } from '@tanstack/react-query'
import { Link, useRouter, useSearch } from '@tanstack/react-router'
import { api, get } from '@/api/client'
import { signedIn } from '@/lib/session'
import { useTitle } from '@/lib/title'
import { Button } from '@/ui/Button'
import { FormError, TextField, values } from '@/ui/Field'
import { waitingInvitation } from './link'

export function SignIn() {
  useTitle('Sign in')
  const router = useRouter()
  const { next } = useSearch({ from: '/door/sign-in' })
  const signIn = useMutation({
    mutationFn: (v: Record<string, string>) =>
      get(api.POST('/api/v1/auth/login', { body: { email: v.email!, password: v.password! } })),
    onSuccess: (answer) => {
      signedIn(answer)
      router.history.push(next ?? (waitingInvitation.get() ? '/invitation' : '/'))
    },
  })
  return (
    <form
      className="grid gap-5"
      onSubmit={(e) => {
        e.preventDefault()
        signIn.mutate(values(e.currentTarget))
      }}
    >
      <h1 className="text-2xl">Sign in</h1>
      <TextField label="Email" name="email" type="email" autoComplete="username" required />
      <div className="grid gap-2">
        <TextField label="Password" name="password" type="password" autoComplete="current-password" required />
        <Link to="/forgot-password" className="justify-self-start text-sm text-accent-text hover:underline">
          Forgot password?
        </Link>
      </div>
      <FormError error={signIn.error} />
      <Button type="submit" look="primary" busy={signIn.isPending} className="h-10">
        Sign in
      </Button>
      <p className="text-text-2">
        New here?{' '}
        <Link to="/register" className="text-accent-text hover:underline">
          Create an account
        </Link>
      </p>
    </form>
  )
}
