/**
 * The platform console lives under a secret 32-character prefix chosen by the server (`/<secret>/login`).
 * It is read from the address once, when the page loads, and never stored, logged or kept in state.
 */
const match = /^\/([A-Za-z0-9]{32})(?=\/|$)/.exec(window.location.pathname)
export const GATE: string | null = match ? match[1] : null
/** The router's base path: under the secret every link and page keeps the prefix without any page knowing it. */
export const BASENAME: string | undefined = GATE ? `/${GATE}` : undefined
export const gateHeaders = (): Record<string, string> => (GATE ? { 'X-Platform-Gate': GATE } : {})

/** Ask the server for a fresh secret and open the console's sign-in page under it. */
export async function openConsole(): Promise<void> {
  const r = await fetch('/api/v1/gate/open/', { method: 'POST', headers: { 'X-Requested-With': 'rental-app' } })
  if (!r.ok) return // throttled or refused: nothing to show a visitor
  const { secret } = (await r.json()) as { secret: string }
  window.location.assign(`/${secret}/login`)
}
