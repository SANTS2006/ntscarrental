// "Install app": shown only where the browser offers to install the site, and never once it is installed.
import { useEffect, useState } from 'react'
import { Download } from 'lucide-react'

interface InstallPrompt extends Event { prompt: () => Promise<void>; userChoice: Promise<{ outcome: string }> }

export function InstallApp({ className = 'btn-secondary btn-sm' }: { className?: string }) {
  const [offer, setOffer] = useState<InstallPrompt | null>(null)
  useEffect(() => {
    const ask = (e: Event) => { e.preventDefault(); setOffer(e as InstallPrompt) }
    const done = () => setOffer(null)
    window.addEventListener('beforeinstallprompt', ask)
    window.addEventListener('appinstalled', done)
    return () => { window.removeEventListener('beforeinstallprompt', ask); window.removeEventListener('appinstalled', done) }
  }, [])
  if (!offer) return null
  return <button type="button" className={className} onClick={async () => { await offer.prompt(); await offer.userChoice; setOffer(null) }}><Download size={16} />Install app</button>
}
