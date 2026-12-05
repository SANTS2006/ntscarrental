// A 3D car on a turntable, built from code and drawn with plain WebGL: no model files, no 3D library.
// Drag to turn it. Falls back to the line drawing where WebGL is not available.
import { useEffect, useRef, useState } from 'react'
import { CarSilhouette } from './art'

type P2 = [number, number]
type P3 = [number, number, number]
const PAINT = 0, GLASS = 1, TYRE = 2, METAL = 3, HEADLIGHT = 4, TAILLIGHT = 5, FLOOR = 6, RING = 7

// ---------------------------------------------------------------- geometry

/** Ear clipping: turns a simple (possibly concave) outline into triangles. */
function triangulate(points: P2[]): [P2, P2, P2][] {
  const area = points.reduce((sum, [x, y], i) => { const [u, v] = points[(i + 1) % points.length]; return sum + x * v - u * y }, 0)
  const rest = area > 0 ? [...points] : [...points].reverse()
  const cross = (a: P2, b: P2, c: P2) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
  const out: [P2, P2, P2][] = []
  for (let guard = 0; rest.length > 3 && guard < 500; guard++) {
    const n = rest.length
    const i = rest.findIndex((b, k) => {
      const a = rest[(k + n - 1) % n], c = rest[(k + 1) % n]
      return cross(a, b, c) > 0 && !rest.some((p) => p !== a && p !== b && p !== c && cross(a, b, p) >= 0 && cross(b, c, p) >= 0 && cross(c, a, p) >= 0)
    })
    if (i < 0) break
    out.push([rest[(i + n - 1) % n], rest[i], rest[(i + 1) % n]])
    rest.splice(i, 1)
  }
  if (rest.length === 3) out.push([rest[0], rest[1], rest[2]])
  return out
}

function build(): Float32Array {
  const data: number[] = []
  const triangle = (a: P3, b: P3, c: P3, material: number) => {
    const u = [b[0] - a[0], b[1] - a[1], b[2] - a[2]], v = [c[0] - a[0], c[1] - a[1], c[2] - a[2]]
    const n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
    const length = Math.hypot(n[0], n[1], n[2]) || 1
    // Point every normal away from the car's middle so lighting is consistent whatever the winding.
    const out = n[0] * (a[0] + b[0] + c[0]) / 3 + n[1] * ((a[1] + b[1] + c[1]) / 3 - 0.8) + n[2] * (a[2] + b[2] + c[2]) / 3 < 0 ? -1 : 1
    for (const p of [a, b, c]) data.push(p[0], p[1], p[2], (n[0] / length) * out, (n[1] / length) * out, (n[2] / length) * out, material)
  }
  const quad = (a: P3, b: P3, c: P3, d: P3, material: number) => { triangle(a, b, c, material); triangle(a, c, d, material) }

  /** Extrude a side outline across the car's width with a rounded-off edge. */
  const extrude = (outline: P2[], half: number, material: number, bevel = 0.1) => {
    const cx = outline.reduce((s, p) => s + p[0], 0) / outline.length
    const cy = outline.reduce((s, p) => s + p[1], 0) / outline.length
    const inset = outline.map(([x, y]): P2 => [cx + (x - cx) * 0.965, cy + (y - cy) * 0.94])
    for (const side of [1, -1]) {
      for (const [a, b, c] of triangulate(inset)) triangle([a[0], a[1], half * side], [b[0], b[1], half * side], [c[0], c[1], half * side], material)
    }
    outline.forEach((p, i) => {
      const j = (i + 1) % outline.length, q = outline[j], w = half - bevel
      quad([p[0], p[1], w], [q[0], q[1], w], [q[0], q[1], -w], [p[0], p[1], -w], material)
      for (const side of [1, -1]) quad([p[0], p[1], w * side], [q[0], q[1], w * side], [inset[j][0], inset[j][1], half * side], [inset[i][0], inset[i][1], half * side], material)
    })
  }

  /** A short cylinder lying along the width: tyres, rims and hubs. */
  const disc = (x: number, y: number, z: number, radius: number, width: number, material: number, segments = 32) => {
    for (let i = 0; i < segments; i++) {
      const a = (i / segments) * Math.PI * 2, b = ((i + 1) / segments) * Math.PI * 2
      const p: P2 = [x + Math.cos(a) * radius, y + Math.sin(a) * radius], q: P2 = [x + Math.cos(b) * radius, y + Math.sin(b) * radius]
      quad([p[0], p[1], z - width / 2], [q[0], q[1], z - width / 2], [q[0], q[1], z + width / 2], [p[0], p[1], z + width / 2], material)
      for (const face of [z - width / 2, z + width / 2]) triangle([x, y, face], [p[0], p[1], face], [q[0], q[1], face], material)
    }
  }

  const arch = (centre: number): P2[] => Array.from({ length: 11 }, (_, i): P2 => {
    const a = (i / 10) * Math.PI
    return [centre + Math.cos(a) * 0.5, 0.36 + Math.sin(a) * 0.5]
  })
  extrude([[-2.14, 0.36], [-2.2, 0.8], [-1.98, 0.98], [-1.45, 1.05], [0.9, 1.0], [1.7, 0.89], [2.1, 0.74], [2.22, 0.55], [2.16, 0.34], ...arch(1.36), ...arch(-1.36)], 0.9, PAINT)
  extrude([[-1.45, 1.0], [-0.92, 1.47], [0.22, 1.5], [1.04, 0.97]], 0.76, GLASS, 0.07)
  extrude([[-0.98, 1.43], [-0.82, 1.55], [0.14, 1.57], [0.36, 1.46]], 0.76, PAINT, 0.08)
  extrude([[-0.3, 1.0], [-0.18, 1.0], [-0.22, 1.5], [-0.34, 1.5]], 0.775, PAINT, 0.02)

  for (const x of [-1.36, 1.36]) {
    for (const side of [1, -1]) {
      disc(x, 0.42, 0.82 * side, 0.42, 0.3, TYRE)
      disc(x, 0.42, 0.975 * side, 0.27, 0.02, TYRE)
      for (let s = 0; s < 5; s++) {
        const a = (s / 5) * Math.PI * 2, dx = Math.cos(a), dy = Math.sin(a), z = 0.992 * side
        const at = (r: number, off: number): P3 => [x + dx * r - dy * off, 0.42 + dy * r + dx * off, z]
        quad(at(0.05, 0.035), at(0.26, 0.025), at(0.26, -0.025), at(0.05, -0.035), METAL)
      }
      for (let s = 0; s < 32; s++) {
        const a = (s / 32) * Math.PI * 2, b = ((s + 1) / 32) * Math.PI * 2, z = 0.99 * side
        const at = (r: number, t: number): P3 => [x + Math.cos(t) * r, 0.42 + Math.sin(t) * r, z]
        quad(at(0.245, a), at(0.285, a), at(0.285, b), at(0.245, b), METAL)
      }
      disc(x, 0.42, 0.995 * side, 0.07, 0.03, METAL, 16)
    }
  }

  const box = (x: number, y: number, w: number, h: number, d: number, material: number) =>
    extrude([[x - w / 2, y - h / 2], [x + w / 2, y - h / 2], [x + w / 2, y + h / 2], [x - w / 2, y + h / 2]], d / 2, material, 0.01)
  // Lamps and mirrors are built around z = 0 and then shifted to each side.
  const shifted = (z: number, draw: () => void) => {
    const start = data.length
    draw()
    for (let i = start; i < data.length; i += 7) data[i + 2] += z
  }
  for (const side of [1, -1]) {
    shifted(0.58 * side, () => box(2.17, 0.66, 0.09, 0.11, 0.38, HEADLIGHT))
    shifted(0.58 * side, () => box(-2.18, 0.76, 0.09, 0.1, 0.42, TAILLIGHT))
    shifted(0.97 * side, () => box(0.82, 1.1, 0.2, 0.13, 0.16, PAINT))
  }

  // Turntable
  const ring = (inner: number, outer: number, y: number, material: number) => {
    for (let i = 0; i < 72; i++) {
      const a = (i / 72) * Math.PI * 2, b = ((i + 1) / 72) * Math.PI * 2
      const at = (r: number, t: number): P3 => [Math.cos(t) * r, y, Math.sin(t) * r]
      quad(at(inner, a), at(outer, a), at(outer, b), at(inner, b), material)
    }
  }
  ring(0, 2.9, -0.02, FLOOR)
  ring(2.78, 2.84, -0.01, RING)
  return new Float32Array(data)
}

// ---------------------------------------------------------------- shaders

const VERTEX = `
attribute vec3 position; attribute vec3 normal; attribute float material;
uniform float angle; uniform float pitch; uniform float aspect; uniform float distance;
varying vec3 vNormal; varying vec3 vView; varying float vMaterial; varying vec3 vLocal;
vec3 turn(vec3 p) {
  float c = cos(angle), s = sin(angle);
  vec3 r = vec3(c * p.x + s * p.z, p.y, -s * p.x + c * p.z);
  float cp = cos(pitch), sp = sin(pitch);
  return vec3(r.x, cp * r.y - sp * r.z, sp * r.y + cp * r.z);
}
void main() {
  vec3 view = turn(position - vec3(0.0, 0.7, 0.0)) - vec3(0.0, 0.0, distance);
  vNormal = turn(normal); vView = view; vMaterial = material; vLocal = position;
  float f = 3.1;
  gl_Position = vec4(view.x * f / aspect, view.y * f, -view.z * 1.02 - 0.4, -view.z);
}`

const FRAGMENT = `
precision mediump float;
uniform vec3 accent;
varying vec3 vNormal; varying vec3 vView; varying float vMaterial; varying vec3 vLocal;
void main() {
  int m = int(vMaterial + 0.5);
  if (m == 6) {
    float r = length(vLocal.xz);
    float shadow = 1.0 - smoothstep(0.6, 2.4, length(vLocal.xz * vec2(0.9, 1.9)));
    float a = 0.16 * (1.0 - smoothstep(1.2, 2.9, r)) + 0.55 * shadow;
    gl_FragColor = vec4(mix(vec3(0.55, 0.65, 0.9), vec3(0.0), shadow) * a, a);
    return;
  }
  if (m == 7) { gl_FragColor = vec4(accent * 0.85, 0.85); return; }
  vec3 n = normalize(vNormal), v = normalize(-vView);
  if (dot(n, v) < 0.0) n = -n;
  vec3 base = accent; float shine = 60.0, gloss = 0.65;
  if (m == 1) { base = vec3(0.07, 0.11, 0.19); shine = 140.0; gloss = 0.9; }
  if (m == 2) { base = vec3(0.055, 0.058, 0.068); shine = 8.0; gloss = 0.08; }
  if (m == 3) { base = vec3(0.72, 0.76, 0.83); shine = 40.0; gloss = 0.8; }
  if (m == 4) { gl_FragColor = vec4(1.0, 0.97, 0.86, 1.0); return; }
  if (m == 5) { gl_FragColor = vec4(1.0, 0.2, 0.18, 1.0); return; }
  vec3 key = normalize(vec3(0.5, 0.8, 0.6)), fill = normalize(vec3(-0.7, 0.35, 0.2));
  float diffuse = max(dot(n, key), 0.0) * 0.75 + max(dot(n, fill), 0.0) * 0.3;
  float spec = pow(max(dot(n, normalize(key + v)), 0.0), shine) + 0.5 * pow(max(dot(n, normalize(fill + v)), 0.0), shine);
  float rim = pow(1.0 - max(dot(n, v), 0.0), 3.0);
  vec3 colour = base * (0.26 + diffuse) + vec3(spec * gloss) + rim * gloss * vec3(0.35, 0.45, 0.7);
  gl_FragColor = vec4(colour, 1.0);
}`

// ---------------------------------------------------------------- component

/** Any CSS colour as 0..1 numbers, by letting the browser paint it. */
function rgb(colour: string): P3 {
  const ctx = document.createElement('canvas').getContext('2d')
  if (!ctx) return [0.18, 0.36, 0.96]
  ctx.fillStyle = '#2f5bf6'
  ctx.fillStyle = colour.trim()
  ctx.fillRect(0, 0, 1, 1)
  const [r, g, b] = ctx.getImageData(0, 0, 1, 1).data
  return [r / 255, g / 255, b / 255]
}

export function Car3D({ className = '' }: { className?: string }) {
  const ref = useRef<HTMLCanvasElement>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    const canvas = ref.current
    if (!canvas) return
    const gl = canvas.getContext('webgl', { antialias: true, alpha: true })
    if (!gl) { queueMicrotask(() => setFailed(true)); return }

    const shaders = ([[gl.VERTEX_SHADER, VERTEX], [gl.FRAGMENT_SHADER, FRAGMENT]] as const).map(([type, source]) => {
      const shader = gl.createShader(type)!
      gl.shaderSource(shader, source)
      gl.compileShader(shader)
      return shader
    })
    const program = gl.createProgram()!
    shaders.forEach((s) => gl.attachShader(program, s))
    gl.linkProgram(program)
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) { queueMicrotask(() => setFailed(true)); return }
    gl.useProgram(program)

    const vertices = build()
    const buffer = gl.createBuffer()
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer)
    gl.bufferData(gl.ARRAY_BUFFER, vertices, gl.STATIC_DRAW)
    ;([['position', 3, 0], ['normal', 3, 12], ['material', 1, 24]] as const).forEach(([name, size, offset]) => {
      const at = gl.getAttribLocation(program, name)
      gl.enableVertexAttribArray(at)
      gl.vertexAttribPointer(at, size, gl.FLOAT, false, 28, offset)
    })
    const uniform = (name: string) => gl.getUniformLocation(program, name)
    const angleAt = uniform('angle'), aspectAt = uniform('aspect'), distanceAt = uniform('distance')
    gl.uniform1f(uniform('pitch'), 0.24)
    gl.uniform3fv(uniform('accent'), rgb(getComputedStyle(canvas).getPropertyValue('--accent')))
    gl.enable(gl.DEPTH_TEST)
    gl.depthFunc(gl.LEQUAL)
    gl.enable(gl.BLEND)
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA)

    const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    let angle = -0.65, speed = 0, frame = 0, visible = true, last = 0
    let drag: number | null = null

    const draw = () => {
      const ratio = Math.min(window.devicePixelRatio || 1, 2)
      const width = Math.round(canvas.clientWidth * ratio), height = Math.round(canvas.clientHeight * ratio)
      if (!width || !height) return
      if (canvas.width !== width || canvas.height !== height) { canvas.width = width; canvas.height = height }
      gl.viewport(0, 0, width, height)
      gl.clearColor(0, 0, 0, 0)
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT)
      const aspect = width / height
      gl.uniform1f(aspectAt, aspect)
      gl.uniform1f(distanceAt, Math.max(7.4, 12.4 / aspect)) // keep the whole car in frame on narrow screens
      gl.uniform1f(angleAt, angle)
      gl.drawArrays(gl.TRIANGLES, 0, vertices.length / 7)
    }
    const loop = (time: number) => {
      const step = Math.min((time - last) / 1000, 0.05)
      last = time
      if (drag === null) { angle += (0.32 + speed) * step; speed *= 0.94 }
      draw()
      frame = visible && !still ? requestAnimationFrame(loop) : 0
    }
    const start = () => { if (!frame && !still) frame = requestAnimationFrame((t) => { last = t; loop(t) }) }

    const down = (e: PointerEvent) => { drag = e.clientX; speed = 0; canvas.setPointerCapture(e.pointerId) }
    const move = (e: PointerEvent) => {
      if (drag === null) return
      const delta = (e.clientX - drag) * 0.01
      angle += delta
      speed = delta * 12
      drag = e.clientX
      if (still) draw()
    }
    const up = () => { drag = null }
    canvas.addEventListener('pointerdown', down)
    canvas.addEventListener('pointermove', move)
    canvas.addEventListener('pointerup', up)
    canvas.addEventListener('pointercancel', up)
    const lost = () => setFailed(true)
    canvas.addEventListener('webglcontextlost', lost)
    const seen = new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; if (visible) start() })
    seen.observe(canvas)
    const resized = new ResizeObserver(draw)
    resized.observe(canvas)
    draw()
    start()

    return () => {
      cancelAnimationFrame(frame)
      seen.disconnect()
      resized.disconnect()
      canvas.removeEventListener('pointerdown', down)
      canvas.removeEventListener('pointermove', move)
      canvas.removeEventListener('pointerup', up)
      canvas.removeEventListener('pointercancel', up)
      canvas.removeEventListener('webglcontextlost', lost)
      gl.deleteBuffer(buffer)
      gl.deleteProgram(program)
      shaders.forEach((s) => gl.deleteShader(s))
    }
  }, [])

  if (failed) return <CarSilhouette className={`w-full ${className}`} />
  return <canvas ref={ref} role="img" aria-label="A 3D car you can turn by dragging" className={`block aspect-[16/10] w-full cursor-grab touch-pan-y select-none active:cursor-grabbing ${className}`} />
}
