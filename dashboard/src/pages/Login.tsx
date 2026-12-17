import { useState, type FormEvent } from 'react'
import { Navigate } from 'react-router'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/field'
import { useAuth } from '@/lib/auth'

export function Login() {
  const { user, signIn } = useAuth()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  if (user) return <Navigate to="/invoices" replace />

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(await signIn(email, password))
    setBusy(false)
  }

  return (
    <div className="grid min-h-dvh place-items-center bg-ink px-5">
      <div className="w-full max-w-sm">
        <p className="wordmark text-5xl text-paper">GenZ's</p>
        <p className="mt-1 text-paper/60">Supplier invoices</p>
        <form onSubmit={submit} className="mt-10 space-y-4 rounded-lg bg-paper p-6">
          <label className="block space-y-1.5 text-sm font-medium">
            <span>Email</span>
            <Input
              type="email"
              autoComplete="email"
              required
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          </label>
          <label className="block space-y-1.5 text-sm font-medium">
            <span>Password</span>
            <Input
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          </label>
          {error && (
            <p role="alert" className="text-sm text-alarm">
              {error}
            </p>
          )}
          <Button type="submit" className="w-full" disabled={busy}>
            {busy ? 'Signing in' : 'Sign in'}
          </Button>
        </form>
      </div>
    </div>
  )
}
