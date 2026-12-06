// Shows that a button is working. The button that was just pressed is marked busy for as long as the request it
// started is running, so every button in the system shows activity without each one having to ask.
let last: { el: HTMLElement; at: number } | null = null
const counts = new WeakMap<HTMLElement, number>()

document.addEventListener('click', (e) => {
  const el = (e.target as Element | null)?.closest?.('button, input[type="submit"], a.btn') as HTMLElement | null
  if (el) last = { el, at: Date.now() }
}, true)

/** Call when a change (not a read) starts; call the result when it ends. */
export function markBusy(): () => void {
  const target = last && Date.now() - last.at < 1500 && last.el.isConnected ? last.el : null
  last = null // one press marks one button
  if (!target) return () => undefined
  counts.set(target, (counts.get(target) ?? 0) + 1)
  target.setAttribute('aria-busy', 'true')
  return () => {
    const n = (counts.get(target) ?? 1) - 1
    counts.set(target, n)
    if (n <= 0) target.removeAttribute('aria-busy')
  }
}
