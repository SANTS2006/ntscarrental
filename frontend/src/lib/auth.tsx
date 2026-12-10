import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api, ApiError, renewSession, SESSION_HEADERS, setAccessToken } from './api'
import { Loader, SigningOut } from '../ui/Loader'

export interface User {
  id: string
  email: string
  full_name: string
  avatar_url?: string
  role: string
  tenant_slug: string | null
  is_email_verified: boolean
  must_change_password: boolean
  /** Suspended for an unpaid plan: only the billing page works until it is paid. */
  billing_only?: boolean
  permissions: string[] // UI hints only; the server enforces every permission
  can_manage_backups: boolean
  /** Every role held, the one in use first. Empty for customers and the platform administrator. */
  roles?: { role: string; branch_name: string | null; active: boolean }[]
}
interface Session {
  access: string
  user: User
}
interface AuthState {
  user: User | null
  /** `company` says which account is meant when one email has several. */
  login: (email: string, password: string, company?: string, otp?: string) => Promise<User>
  google: (idToken: string, acceptTerms: boolean, otp?: string) => Promise<User>
  /** Rejects, leaving the person signed in, when the server could not end the session. */
  logout: () => Promise<void>
  /** Shows the signing-out screen until `work` has finished. */
  whileSigningOut: (work: () => Promise<void>) => Promise<void>
  refreshUser: () => Promise<User>
  /** Use another held role. The server then grants only what that role allows. */
  switchRole: (role: string) => Promise<User>
}

const AuthContext = createContext<AuthState | null>(null)

/** The website a person belongs to: their company's, or the main one for the platform administrator. */
const LAST_COMPANY = 'last-company'
/** Where a signed-out person goes to sign in again: their own company's page, never another company's or the platform's. */
export const signInPath = () => {
  const slug = localStorage.getItem(LAST_COMPANY)
  return slug && /^[-\w]+$/.test(slug) ? `/rentals/${slug}/login` : '/login'
}

export const websiteOf = (user: User | null) => (user?.tenant_slug ? `/rentals/${user.tenant_slug}` : '/')

/** Load `path` afresh once the session has ended, so nothing from it stays in memory. Never resolves: the page is
 *  being replaced, and whatever covers it should stay until then. */
export function leaveFor(path: string): Promise<never> {
  setAccessToken(null)
  window.location.replace(path)
  return new Promise(() => undefined)
}

// A page brought back by the Back button after leaving must start again, not show what it showed before.
window.addEventListener('pageshow', (e) => { if (e.persisted) window.location.reload() })
// Ask the server to keep the refresh token in an httpOnly cookie instead of returning it to scripts.
const COOKIE_SESSION = { 'X-Session-Cookie': '1' }

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [restoring, setRestoring] = useState(true)
  const [signingOut, setSigningOut] = useState(false)
  const queries = useQueryClient()

  useEffect(() => {
    renewSession<Session>().then((s) => {
      if (s) setUser(s.user)
      setRestoring(false)
    })
  }, [])

  // A role can change elsewhere (another tab, an administrator). Check again when the person comes back to this one.
  const staffId = user && !['customer', 'platform_admin'].includes(user.role) ? user.id : null
  const roleNow = user?.role
  useEffect(() => {
    if (!staffId) return
    const check = () => {
      if (document.visibilityState !== 'visible') return
      api<User>('/auth/me/').then((me) => {
        if (me.role !== roleNow) queries.clear() // nothing loaded under the old role stays on screen
        setUser(me)
      }).catch(() => undefined)
    }
    document.addEventListener('visibilitychange', check)
    window.addEventListener('focus', check)
    return () => {
      document.removeEventListener('visibilitychange', check)
      window.removeEventListener('focus', check)
    }
  }, [staffId, roleNow, queries])

  useEffect(() => {
    if (!user) return
    if (user.tenant_slug) localStorage.setItem(LAST_COMPANY, user.tenant_slug)
    else localStorage.removeItem(LAST_COMPANY)
  }, [user])

  const start = (s: Session) => {
    setAccessToken(s.access)
    setUser(s.user)
    return s.user
  }

  const whileSigningOut = async (work: () => Promise<void>) => {
    setSigningOut(true)
    try {
      await work()
    } finally {
      setSigningOut(false)
    }
  }

  const value: AuthState = {
    user,
    login: async (email, password, company, otp) =>
      start(await api<Session>('/auth/login/', { method: 'POST', headers: company ? { ...COOKIE_SESSION, 'X-Tenant-Slug': company } : COOKIE_SESSION, json: { email, password, otp } })),
    google: async (id_token, accept_terms, otp) =>
      start(await api<Session>('/auth/google/', { method: 'POST', headers: COOKIE_SESSION, json: { id_token, accept_terms, otp } })),
    refreshUser: async () => {
      const me = await api<User>('/auth/me/')
      setUser(me)
      return me
    },
    switchRole: async (role) => {
      const me = await api<User>('/auth/switch-role/', { method: 'POST', json: { role } })
      queries.clear()
      setUser(me)
      return me
    },
    whileSigningOut,
    logout: () => whileSigningOut(async () => {
      try {
        await api('/auth/session/logout/', { method: 'POST', headers: SESSION_HEADERS })
      } catch (e) {
        if (!(e instanceof ApiError && e.status === 401)) throw e // the session cookie is still there
      }
      await leaveFor(websiteOf(user))
    }),
  }
  // Wait for the restore attempt so protected pages do not bounce a signed-in user to the login screen.
  if (restoring) return <Loader variant="full" />
  return <AuthContext.Provider value={value}>{children}{signingOut && <SigningOut />}</AuthContext.Provider>
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider')
  return ctx
}
