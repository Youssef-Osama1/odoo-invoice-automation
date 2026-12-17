import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'

import type { User } from '@/types'

const storageKey = 'invoice-token'
const baseUrl = (import.meta.env.VITE_API_URL as string | undefined) ?? ''

let currentToken: string | null = localStorage.getItem(storageKey)
let onExpired: (() => void) | null = null

export function getToken() {
  return currentToken
}

export function sessionExpired() {
  onExpired?.()
}

function storeToken(token: string | null) {
  currentToken = token
  if (token) localStorage.setItem(storageKey, token)
  else localStorage.removeItem(storageKey)
}

interface AuthState {
  ready: boolean
  user: User | null
  isManager: boolean
  signIn: (email: string, password: string) => Promise<string | null>
  signOut: () => void
}

const AuthContext = createContext<AuthState | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [ready, setReady] = useState(!currentToken)
  const [user, setUser] = useState<User | null>(null)

  function signOut() {
    storeToken(null)
    setUser(null)
  }

  useEffect(() => {
    onExpired = signOut
    if (!currentToken) return
    fetch(`${baseUrl}/api/auth/me`, { headers: { Authorization: `Bearer ${currentToken}` } })
      .then(async (response) => {
        if (response.ok) setUser((await response.json()) as User)
        else if (response.status === 401) storeToken(null)
      })
      .catch(() => undefined)
      .finally(() => setReady(true))
    return () => {
      onExpired = null
    }
  }, [])

  async function signIn(email: string, password: string) {
    try {
      const response = await fetch(`${baseUrl}/api/auth/login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email, password }),
      })
      const body = await response.json().catch(() => null)
      if (!response.ok) {
        return typeof body?.detail === 'string' ? body.detail : 'Could not sign in'
      }
      storeToken(body.access_token)
      setUser(body.user)
      return null
    } catch {
      return 'Could not reach the server. Check that the API is running.'
    }
  }

  return (
    <AuthContext.Provider
      value={{ ready, user, isManager: user?.role === 'manager', signIn, signOut }}
    >
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  const state = useContext(AuthContext)
  if (!state) throw new Error('useAuth must be used inside AuthProvider')
  return state
}
