// WhatsApp links for the main website and the company websites.
import { MessageCircle } from 'lucide-react'

/** Digits only, as wa.me wants them; "" when the number is missing or too short to be real. */
export const waDigits = (number?: string | null) => {
  const d = (number ?? '').replace(/\D/g, '')
  return d.length >= 7 ? d : ''
}

/** A chat link that opens with a first message already written. */
export const whatsappUrl = (number: string, text: string) => `https://wa.me/${waDigits(number)}?text=${encodeURIComponent(text)}`

/** The round button fixed to the corner of a website. Shows nothing until a number is set. */
export function WhatsAppButton({ number, text }: { number?: string | null; text: string }) {
  if (!waDigits(number)) return null
  return (
    <a href={whatsappUrl(number!, text)} target="_blank" rel="noopener noreferrer" aria-label="Chat on WhatsApp"
       className="no-print fixed bottom-5 right-5 z-30 flex items-center gap-2 rounded-full bg-emerald-500 p-4 text-white shadow-lift transition hover:scale-105 sm:px-5">
      <MessageCircle size={22} /><span className="hidden text-sm font-semibold sm:inline">Chat with us</span>
    </a>
  )
}
