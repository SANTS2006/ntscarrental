// "Sign in with Google" for customers. Google's script gives us a signed token; the server verifies it and
// decides who may sign in. Shown only when the server has a Google client ID.
import { useEffect, useRef, useState } from 'react'
import { usePlatformPublic } from '../lib/site'
import { Alert } from './kit'

interface GoogleId {
  initialize: (options: { client_id: string; callback: (response: { credential: string }) => void }) => void
  renderButton: (element: HTMLElement, options: Record<string, string | number>) => void
}
declare global {
  interface Window { google?: { accounts: { id: GoogleId } } }
}

const SRC = 'https://accounts.google.com/gsi/client'

function loadScript(): Promise<void> {
  return new Promise((resolve, reject) => {
    if (window.google) return resolve()
    const script = document.createElement('script')
    script.src = SRC
    script.async = true
    script.onload = () => resolve()
    script.onerror = () => { script.remove(); reject(new Error('blocked')) }
    document.head.appendChild(script)
  })
}

export function GoogleButton({ onToken, text, divider }: { onToken: (idToken: string) => void; text: 'signin_with' | 'signup_with' | 'continue_with'; divider: string }) {
  const clientId = usePlatformPublic().data?.google_client_id
  const box = useRef<HTMLDivElement>(null)
  const handler = useRef(onToken)
  const [failed, setFailed] = useState(false)
  useEffect(() => { handler.current = onToken }, [onToken])
  useEffect(() => {
    if (!clientId) return
    let live = true
    loadScript().then(() => {
      if (!live || !box.current || !window.google) return
      window.google.accounts.id.initialize({ client_id: clientId, callback: (r) => handler.current(r.credential) })
      window.google.accounts.id.renderButton(box.current, { type: 'standard', theme: 'outline', size: 'large', shape: 'pill', logo_alignment: 'center', text, width: Math.min(box.current.clientWidth, 340) })
    }).catch(() => { if (live) setFailed(true) })
    return () => { live = false }
  }, [clientId, text])
  if (!clientId) return null
  return (
    <div className="mb-5">
      <div className="google-wrap"><div ref={box} className="min-h-10 w-[340px] max-w-full" /></div>
      {failed && <Alert tone="warning">Google sign-in could not be loaded. Use your email and password.</Alert>}
      <p className="mt-5 flex items-center gap-3 text-xs text-muted before:h-px before:flex-1 before:bg-line after:h-px after:flex-1 after:bg-line">{divider}</p>
    </div>
  )
}
