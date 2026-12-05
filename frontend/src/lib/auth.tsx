import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { api, renewSession, SESSION_HEADERS, setAccessToken } from './api'

export interface User {
  id: string
  email: string
  full_name: string
  avatar_url?: string
  role: string
  tenant_slug: string | null
  is_email_verified: boolean
  must_change_password: boolean
  permissions: string[] // UI hints only; the server enforces every permission
  can_manage_backups: boolean
}
interface Session {
  access: string
  user: User
}
interface AuthState {
  user: User | null
  login: (email: string, password: string) => Promise<User>
  google: (idToken: string, acceptTerms: boolean) => Promise<User>
  logout: () => Promise<void>
  refreshUser: () => Promise<User>
}

const AuthContext = createContext<AuthState | null>(null)
// Ask the server to keep the refresh token in an httpOnly cookie instead of returning it to scripts.
const COOKIE_SESSION = { 'X-Session-Cookie': '1' }

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [restoring, setRestoring] = useState(true)

  useEffect(() => {
    renewSession<Session>().then((s) => {
      if (s) setUser(s.user)
      setRestoring(false)
    })
  }, [])

  const start = (s: Session) => {
    setAccessToken(s.access)
    setUser(s.user)
    return s.user
  }

  const value: AuthState = {
    user,
    login: async (email, password) =>
      start(await api<Session>('/auth/login/', { method: 'POST', headers: COOKIE_SESSION, json: { email, password } })),
    google: async (id_token, accept_terms) =>
      start(await api<Session>('/auth/google/', { method: 'POST', headers: COOKIE_SESSION, json: { id_token, accept_terms } })),
    refreshUser: async () => {
      const me = await api<User>('/auth/me/')
      setUser(me)
      return me
    },
    logout: async () => {
      await api('/auth/session/logout/', { method: 'POST', headers: SESSION_HEADERS }).catch(() => undefined)
      setAccessToken(null)
      setUser(null)
    },
  }
  // Wait for the restore attempt so protected pages do not bounce a signed-in user to the login screen.
  if (restoring) return <p className="p-8 text-muted">Loading…</p>
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider')
  return ctx
}
