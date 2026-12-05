// The signed-in person's picture, and the dialog to add, adjust or remove it.
import { useEffect, useRef, useState, type PointerEvent } from 'react'
import { useMutation } from '@tanstack/react-query'
import { Camera, ImageUp, Trash2 } from 'lucide-react'
import { api, errorText } from '../lib/api'
import { useAuth } from '../lib/auth'
import { useFeedback, Modal } from './feedback'
import { initials } from './format'

export function Avatar({ name, src, className = 'size-9 text-xs' }: { name: string; src?: string; className?: string }) {
  const [failed, setFailed] = useState('')
  return (
    <span className={`grid shrink-0 place-items-center overflow-hidden rounded-full font-bold ${className}`} style={{ background: 'var(--accent)', color: 'var(--accent-ink)' }}>
      {src && failed !== src ? <img src={src} alt="" onError={() => setFailed(src)} className="size-full object-cover" /> : initials(name)}
    </span>
  )
}

const VIEW = 256 // on-screen crop square
const OUTPUT = 512 // uploaded square
const MAX_SOURCE_BYTES = 10 * 1024 * 1024
const TYPES = ['image/jpeg', 'image/png', 'image/webp']

interface Picked { image: HTMLImageElement; url: string }

/** Drag to position and zoom, then the visible square is what gets uploaded. */
function Cropper({ picked, onReady, busy }: { picked: Picked; onReady: (blob: Blob) => void; busy: boolean }) {
  const { image, url } = picked
  const [zoom, setZoom] = useState(1)
  const [offset, setOffset] = useState({ x: 0, y: 0 })
  const drag = useRef<{ x: number; y: number } | null>(null)
  const scale = (VIEW / Math.min(image.width, image.height)) * zoom
  const width = image.width * scale
  const height = image.height * scale
  // The picture must always cover the square.
  const clamp = (value: number, size: number) => Math.max(-(size - VIEW) / 2, Math.min((size - VIEW) / 2, value))
  const x = clamp(offset.x, width)
  const y = clamp(offset.y, height)

  const move = (dx: number, dy: number) => setOffset({ x: clamp(x + dx, width), y: clamp(y + dy, height) })
  const onMove = (e: PointerEvent) => {
    if (!drag.current) return
    move(e.clientX - drag.current.x, e.clientY - drag.current.y)
    drag.current = { x: e.clientX, y: e.clientY }
  }
  const save = () => {
    const canvas = document.createElement('canvas')
    canvas.width = canvas.height = OUTPUT
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    const k = OUTPUT / VIEW
    ctx.fillStyle = '#fff'
    ctx.fillRect(0, 0, OUTPUT, OUTPUT)
    ctx.drawImage(image, ((VIEW - width) / 2 + x) * k, ((VIEW - height) / 2 + y) * k, width * k, height * k)
    canvas.toBlob((blob) => { if (blob) onReady(blob) }, 'image/jpeg', 0.9)
  }
  return (
    <div className="flex flex-col items-center gap-4">
      <div
        role="application" aria-label="Position your picture. Drag it, or use the arrow keys." tabIndex={0}
        className="relative cursor-grab touch-none overflow-hidden rounded-full ring-4 ring-line active:cursor-grabbing"
        style={{ width: VIEW, height: VIEW }}
        onPointerDown={(e) => { drag.current = { x: e.clientX, y: e.clientY }; e.currentTarget.setPointerCapture(e.pointerId) }}
        onPointerMove={onMove}
        onPointerUp={() => { drag.current = null }}
        onKeyDown={(e) => {
          const step: Record<string, [number, number]> = { ArrowLeft: [-8, 0], ArrowRight: [8, 0], ArrowUp: [0, -8], ArrowDown: [0, 8] }
          if (step[e.key]) { e.preventDefault(); move(...step[e.key]) }
        }}
      >
        <img src={url} alt="" draggable={false} className="pointer-events-none absolute max-w-none select-none"
             style={{ width, height, left: (VIEW - width) / 2 + x, top: (VIEW - height) / 2 + y }} />
      </div>
      <label className="flex w-full max-w-64 items-center gap-3 text-xs font-semibold text-muted">
        Zoom
        <input type="range" min={1} max={3} step={0.05} value={zoom} onChange={(e) => setZoom(Number(e.target.value))} className="flex-1" />
      </label>
      <button type="button" className="btn-primary w-full" onClick={save} disabled={busy}>{busy ? 'Uploading…' : 'Save picture'}</button>
    </div>
  )
}

function AvatarEditor({ onClose }: { onClose: () => void }) {
  const { user, refreshUser } = useAuth()
  const { ask, toast } = useFeedback()
  const [picked, setPicked] = useState<Picked | null>(null)
  useEffect(() => () => { if (picked) URL.revokeObjectURL(picked.url) }, [picked])

  const done = async (message: string) => {
    await refreshUser()
    toast(message)
    onClose()
  }
  const upload = useMutation({
    mutationFn: (blob: Blob) => {
      const body = new FormData()
      body.append('file', blob, 'avatar.jpg')
      return api('/auth/me/avatar/', { method: 'POST', body })
    },
    onSuccess: () => done('Profile picture updated.'),
    onError: (e) => toast(errorText(e), 'error'),
  })
  const remove = useMutation({
    mutationFn: () => api('/auth/me/avatar/', { method: 'DELETE' }),
    onSuccess: () => done('Profile picture removed.'),
    onError: (e) => toast(errorText(e), 'error'),
  })

  const pick = (file: File | undefined) => {
    if (!file) return
    if (!TYPES.includes(file.type)) return toast('Choose a JPEG, PNG or WebP image.', 'error')
    if (file.size > MAX_SOURCE_BYTES) return toast('Choose an image smaller than 10 MB.', 'error')
    const url = URL.createObjectURL(file)
    const image = new Image()
    image.onload = () => setPicked({ image, url })
    image.onerror = () => { URL.revokeObjectURL(url); toast('That file could not be read as an image.', 'error') }
    image.src = url
  }
  if (!user) return null
  return (
    <Modal title="Profile picture" description="Shown on your profile icon." onClose={onClose}>
      <div className="space-y-4">
        {picked
          ? <Cropper key={picked.url} picked={picked} onReady={(blob) => upload.mutate(blob)} busy={upload.isPending} />
          : <div className="flex justify-center"><Avatar name={user.full_name} src={user.avatar_url} className="size-40 text-4xl ring-4 ring-line" /></div>}
        <div className="flex flex-wrap justify-center gap-2">
          <label className="btn-secondary cursor-pointer focus-within:outline-2">
            <ImageUp size={16} />{picked ? 'Choose another' : user.avatar_url ? 'Change picture' : 'Upload picture'}
            <input type="file" accept={TYPES.join(',')} className="sr-only" onChange={(e) => { pick(e.target.files?.[0]); e.target.value = '' }} />
          </label>
          {user.avatar_url && !picked && (
            <button type="button" className="btn-ghost !text-red-600" disabled={remove.isPending}
                    onClick={async () => { if (await ask({ title: 'Remove your profile picture?', danger: true, confirmLabel: 'Remove' })) remove.mutate() }}>
              <Trash2 size={16} />{remove.isPending ? 'Removing…' : 'Remove'}
            </button>
          )}
        </div>
      </div>
    </Modal>
  )
}

/** The picture with a camera badge; selecting it opens the editor. */
export function EditableAvatar({ className = 'size-11 text-sm' }: { className?: string }) {
  const { user } = useAuth()
  const [open, setOpen] = useState(false)
  if (!user) return null
  return (
    <>
      <button type="button" onClick={() => setOpen(true)} aria-label="Edit profile picture" title="Edit profile picture" className="group relative shrink-0 rounded-full">
        <Avatar name={user.full_name} src={user.avatar_url} className={className} />
        <span className="absolute -bottom-1 -right-1 grid size-5 place-items-center rounded-full border border-line bg-surface text-soft shadow-sm transition group-hover:scale-110"><Camera size={11} /></span>
      </button>
      {open && <div className="text-body normal-case"><AvatarEditor onClose={() => setOpen(false)} /></div>}
    </>
  )
}
