// Any element with the "tilt" class leans toward the mouse and shows a soft highlight under it.
// One listener serves the whole app. Skipped for touch screens and for people who ask for less motion.
const wanted = window.matchMedia('(hover: hover) and (pointer: fine) and (prefers-reduced-motion: no-preference)')
const MAX_DEGREES = 4
let active: HTMLElement | null = null

function reset() {
  for (const name of ['--rx', '--ry', '--mx', '--my']) active?.style.removeProperty(name)
  active = null
}

document.addEventListener('pointermove', (e) => {
  if (!wanted.matches) return
  const card = (e.target as Element | null)?.closest?.<HTMLElement>('.tilt') ?? null
  if (card !== active) reset()
  if (!card) return
  active = card
  const box = card.getBoundingClientRect()
  const x = (e.clientX - box.left) / box.width
  const y = (e.clientY - box.top) / box.height
  card.style.setProperty('--rx', `${((0.5 - y) * MAX_DEGREES).toFixed(2)}deg`)
  card.style.setProperty('--ry', `${((x - 0.5) * MAX_DEGREES).toFixed(2)}deg`)
  card.style.setProperty('--mx', `${(x * 100).toFixed(1)}%`)
  card.style.setProperty('--my', `${(y * 100).toFixed(1)}%`)
})
document.addEventListener('pointerleave', reset)
