import { useEffect, useRef, type MouseEvent } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from './api'
import { paintBrand, rememberSlug, setBrandState, useBrandState } from './brandStore'

export interface PlatformPublic {
  platform_name: string
  whatsapp_number: string
  contact_email: string
  contact_phone: string
  maintenance_mode: boolean
  google_client_id: string
}
export interface Plan {
  name: string
  code: string
  billing_period: string
  price: string
  currency: string
  trial_days: number
  max_vehicles: number | null
  max_branches: number | null
  max_staff: number | null
}
export interface TenantSiteData {
  name: string
  slug: string
  logo: string
  icon: string
  primary_color: string
  secondary_color: string
  country: string
  address: string
  contact_email: string
  contact_phone: string
  site: {
    tagline: string
    hero_title: string
    hero_subtitle: string
    about_text: string
    faqs: { q: string; a: string }[]
    policies: Record<string, string>
    whatsapp_number: string
    seo_title: string
    seo_description: string
  }
}

export const usePlatformPublic = () =>
  useQuery({ queryKey: ['public-platform'], queryFn: () => api<PlatformPublic>('/public/platform/'), staleTime: 300_000 })
export const usePublicPlans = () =>
  useQuery({ queryKey: ['public-plans'], queryFn: () => api<Plan[]>('/public/plans/'), staleTime: 300_000 })
export const useTenantSite = (slug: string | undefined) =>
  useQuery({
    queryKey: ['public-tenant', slug],
    queryFn: () => api<TenantSiteData>(`/public/tenants/${slug}/`),
    enabled: !!slug,
    retry: false,
    staleTime: 300_000,
  })

/** Paints the page in a company's own name, logo and colours for as long as the calling screen is shown. */
export function useCompanyBrand(slug: string | null | undefined) {
  const site = useTenantSite(slug ?? undefined).data
  useEffect(() => {
    if (!slug) return
    if (!site) { setBrandState({ company: true, brand: null }); return () => setBrandState(null) }
    rememberSlug(slug)
    const brand = { name: site.name, logo: site.logo, icon: site.icon, primary: site.primary_color, secondary: site.secondary_color }
    const undo = paintBrand(brand)
    setBrandState({ company: true, brand })
    return () => { undo(); setBrandState(null) }
  }, [slug, site])
}

/** SEO head tags. React 19 hoists <title>/<meta>/<link> into <head> automatically. */
export function Seo({ title, description, path, noindex }: { title: string; description?: string; path?: string; noindex?: boolean }) {
  const url = path ? `${window.location.origin}${path}` : undefined
  const company = useBrandState()
  const siteName = company ? (company.brand?.name ?? '') : 'NTS Car Rental System'
  const image = company ? (company.brand?.logo ?? '') : `${window.location.origin}/og-image.jpg`
  return (
    <>
      <title>{title}</title>
      {description && <meta name="description" content={description} />}
      {description && <meta property="og:description" content={description} />}
      <meta property="og:title" content={title} />
      <meta property="og:type" content="website" />
      {siteName && <meta property="og:site_name" content={siteName} />}
      {image && <meta property="og:image" content={image} />}
      <meta name="twitter:card" content="summary_large_image" />
      <meta name="twitter:title" content={title} />
      {description && <meta name="twitter:description" content={description} />}
      {url && <link rel="canonical" href={url} />}
      {url && <meta property="og:url" content={url} />}
      {noindex && <meta name="robots" content="noindex,nofollow" />}
    </>
  )
}

/** Anything that does something, shows a picture or holds its own text is not empty space. */
const isEmptySpace = (el: Element) =>
  !el.closest('a,button,input,select,textarea,label,summary,canvas,img,svg') &&
  ![...el.childNodes].some((n) => n.nodeType === Node.TEXT_NODE && n.textContent?.trim())

/**
 * Hidden console gesture: five quick clicks on the same patch of empty space in the main website's navigation bar.
 * Clicking anything else, moving elsewhere or pausing starts the count again, so browsing never triggers it.
 * It only hides the link; the sign-in page itself is protected by the password and rate limits.
 */
export function useSecretClicks(onTrigger: () => void, required = 5, windowMs = 2500, radius = 60) {
  const state = useRef({ count: 0, time: 0, x: 0, y: 0 })
  return (e: MouseEvent) => {
    const s = state.current
    if (!isEmptySpace(e.target as Element)) {
      s.count = 0
      return
    }
    const now = Date.now()
    const together = now - s.time <= windowMs && Math.hypot(e.clientX - s.x, e.clientY - s.y) <= radius
    state.current = { count: together ? s.count + 1 : 1, time: now, x: e.clientX, y: e.clientY }
    if (state.current.count >= required) {
      state.current.count = 0
      onTrigger()
    }
  }
}
