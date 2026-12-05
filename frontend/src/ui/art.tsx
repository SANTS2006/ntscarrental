// Original artwork, used where a company has not uploaded a photograph.

/** A side profile of a car drawn in lines, in the current accent colour. */
export function CarSilhouette({ className = '' }: { className?: string }) {
  return (
    <svg viewBox="0 0 640 240" className={className} fill="none" aria-hidden="true">
      <ellipse cx="322" cy="198" rx="280" ry="9" fill="currentColor" opacity="0.1" />
      <path d="M38 168c-4-30 8-46 38-54l76-12c40-34 88-56 150-58 76-3 128 18 178 58l82 14c32 6 46 26 44 52l-6 14h-62a52 52 0 0 0-104 0H206a52 52 0 0 0-104 0H48z"
            fill="currentColor" opacity="0.12" />
      <path d="M44 172c-10-34 2-50 32-58l76-12c40-34 88-56 150-58 76-3 128 18 178 58l82 14c32 6 46 26 42 54-1 8-8 12-16 12h-48M102 182H58c-8 0-12-4-14-10M206 182h228"
            stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M188 104c32-28 70-43 114-44l6 42zM326 59c50 0 92 15 128 46l-122-2z" stroke="currentColor" strokeWidth="2.5" strokeLinejoin="round" />
      <path d="M66 130h40M556 134h42" stroke="var(--accent)" strokeWidth="6" strokeLinecap="round" />
      {[154, 486].map((x) => (
        <g key={x}>
          <circle cx={x} cy="182" r="42" stroke="currentColor" strokeWidth="5" />
          <circle cx={x} cy="182" r="25" stroke="currentColor" strokeWidth="2" />
          <circle cx={x} cy="182" r="6" fill="var(--accent)" />
          {[0, 72, 144, 216, 288].map((a) => <line key={a} x1={x} y1="182" x2={x + 25 * Math.cos((a * Math.PI) / 180)} y2={182 + 25 * Math.sin((a * Math.PI) / 180)} stroke="currentColor" strokeWidth="2" />)}
        </g>
      ))}
    </svg>
  )
}

export function VehiclePhoto({ src, alt, className = '' }: { src?: string; alt: string; className?: string }) {
  return (
    <div className={`relative overflow-hidden bg-gradient-to-b from-mist to-hover ${className}`}>
      {src
        ? <img src={src} alt={alt} loading="lazy" className="absolute inset-0 size-full object-cover transition duration-500 group-hover:scale-[1.04]" />
        : <div role="img" aria-label={`No photo of ${alt} yet`} className="absolute inset-0 grid place-items-center p-3 text-muted"><CarSilhouette className="w-full max-w-xs" /></div>}
    </div>
  )
}

/** The system's logo, on a white tile so it stays clear on dark headers and sidebars. */
export function Mark({ className = '' }: { className?: string }) {
  return (
    <span className={`inline-grid shrink-0 place-items-center overflow-hidden rounded-lg bg-white p-px ${className}`}>
      <img src="/logo-160.webp" alt="" width="160" height="160" className="size-full object-contain" />
    </span>
  )
}
