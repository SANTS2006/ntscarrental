// "Install app". Android and desktop browsers offer a real install prompt. iPhones and iPads cannot be asked, so
// they get the two steps to follow instead. Nothing shows once the app is installed.
import { useEffect, useState } from 'react'
import { Download, Share, SquarePlus } from 'lucide-react'
import { Modal } from './feedback'

interface InstallPrompt extends Event { prompt: () => Promise<void>; userChoice: Promise<{ outcome: string }> }

const installed = () => window.matchMedia('(display-mode: standalone)').matches || (navigator as Navigator & { standalone?: boolean }).standalone === true
const onApple = () => /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1)

export function InstallApp({ className = 'btn-secondary btn-sm' }: { className?: string }) {
  const [offer, setOffer] = useState<InstallPrompt | null>(null)
  const [steps, setSteps] = useState(false)
  const [done, setDone] = useState(installed)
  useEffect(() => {
    const ask = (e: Event) => { e.preventDefault(); setOffer(e as InstallPrompt) }
    const finished = () => { setOffer(null); setDone(true) }
    window.addEventListener('beforeinstallprompt', ask)
    window.addEventListener('appinstalled', finished)
    return () => { window.removeEventListener('beforeinstallprompt', ask); window.removeEventListener('appinstalled', finished) }
  }, [])
  if (done || (!offer && !onApple())) return null
  return (
    <>
      <button type="button" className={className} onClick={async () => { if (offer) { await offer.prompt(); await offer.userChoice; setOffer(null) } else setSteps(true) }}><Download size={16} />Install app</button>
      {steps && (
        <Modal title="Install on your iPhone or iPad" onClose={() => setSteps(false)}>
          <ol className="space-y-3 text-sm text-body">
            <li className="flex items-start gap-3"><Share size={20} className="mt-0.5 shrink-0 accent-text" /><span>In Safari, tap the <b>Share</b> button at the bottom of the screen.</span></li>
            <li className="flex items-start gap-3"><SquarePlus size={20} className="mt-0.5 shrink-0 accent-text" /><span>Scroll down and tap <b>Add to Home Screen</b>, then tap <b>Add</b>.</span></li>
          </ol>
          <p className="mt-4 text-xs text-muted">This works only in Safari. The app then opens full screen from your home screen.</p>
        </Modal>
      )}
    </>
  )
}
