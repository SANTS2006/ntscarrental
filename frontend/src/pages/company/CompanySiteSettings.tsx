import { useFieldArray, useForm } from 'react-hook-form'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ExternalLink, Plus, Trash2 } from 'lucide-react'
import { api, errorText } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { Seo } from '../../lib/site'
import { Alert, Card, Field, PageHeader, TextArea } from '../../ui/kit'
import { Loader } from '../../ui/Loader'
import { useFeedback } from '../../ui/feedback'
import { ColorField } from '../../ui/ColorPicker'
import { LogoUpload } from '../../ui/LogoUpload'
import { POLICIES } from '../tenant/TenantSite'
import { PhoneController } from '../../ui/PhoneField'

interface Form {
  branding: { logo: string; name: string; primary_color: string; secondary_color: string; address: string; contact_email: string; contact_phone: string }
  site: {
    tagline: string; hero_title: string; hero_subtitle: string; about_text: string; whatsapp_number: string
    seo_title: string; seo_description: string; faqs: { q: string; a: string }[]; policies: Record<string, string>
  }
}

export function CompanySiteSettings() {
  const { user } = useAuth()
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const isAdmin = user?.role === 'company_admin'
  const q = useQuery({ queryKey: ['company-site'], queryFn: () => api<Form>('/company/site/'), enabled: isAdmin })
  const f = useForm<Form>({ values: q.data })
  const faqs = useFieldArray({ control: f.control, name: 'site.faqs' })
  const save = useMutation({
    mutationFn: (v: Form) => api<Form>('/company/site/', { method: 'PATCH', json: v }),
    onSuccess: () => { toast('Website settings saved.'); qc.invalidateQueries({ queryKey: ['public-tenant'] }) },
    onError: (e) => toast(errorText(e), 'error'),
  })
  if (!isAdmin) return <Alert tone="warning">Only company administrators can edit the website.</Alert>
  if (q.isError) return <Alert tone="error">{errorText(q.error)}</Alert>
  if (!q.data) return <Loader variant="page" />
  return (
    <>
      <Seo title="Website settings" noindex />
      <PageHeader title="Website and branding" description="What customers see on your public site."
                  actions={user?.tenant_slug && <a className="btn-secondary" href={`/rentals/${user.tenant_slug}`} target="_blank" rel="noopener noreferrer"><ExternalLink size={15} />View website</a>} />
      <div className="mb-5 max-w-3xl"><Card title="Logo"><LogoUpload logo={q.data.branding.logo} name={q.data.branding.name} /></Card></div>
      <form onSubmit={f.handleSubmit((v) => save.mutate(v))} className="max-w-3xl space-y-5">
        <Card title="Branding and contact">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Company name" placeholder="e.g. Freetown Car Hire" required {...f.register('branding.name', { required: true })} />
            <PhoneController control={f.control} name="branding.contact_phone" label="Phone" />
            <ColorField control={f.control} name="branding.primary_color" label="Primary colour" hint="Buttons, highlights and tints across your website and system." />
            <ColorField control={f.control} name="branding.secondary_color" label="Secondary colour" hint="Dark panels: sidebar, banners and footer." />
            <Field label="Contact email" type="email" {...f.register('branding.contact_email')} />
            <Field label="Address" placeholder="Street, area and town" {...f.register('branding.address')} />
          </div>
        </Card>
        <Card title="Homepage">
          <div className="grid gap-4">
            <Field label="Headline" placeholder="e.g. Reliable cars for every journey" {...f.register('site.hero_title')} />
            <Field label="Sub-headline" placeholder="One sentence about your service" {...f.register('site.hero_subtitle')} />
            <TextArea label="About us" placeholder="Tell customers who you are" rows={5} {...f.register('site.about_text')} />
            <PhoneController control={f.control} name="site.whatsapp_number" label="WhatsApp number" />
            <Field label="Search engine title" placeholder="Title shown in search results" maxLength={70} {...f.register('site.seo_title')} />
            <Field label="Search engine description" placeholder="One or two sentences for search results" maxLength={160} {...f.register('site.seo_description')} />
          </div>
        </Card>
        <Card title="Frequently asked questions">
          <div className="space-y-3">
            {faqs.fields.map((fl, i) => (
              <div key={fl.id} className="space-y-3 rounded-xl border border-line p-4">
                <Field label={`Question ${i + 1}`} {...f.register(`site.faqs.${i}.q`, { required: true })} />
                <TextArea label="Answer" placeholder="Write the answer" rows={2} {...f.register(`site.faqs.${i}.a`, { required: true })} />
                <button type="button" onClick={() => faqs.remove(i)} className="btn-ghost btn-sm"><Trash2 size={14} />Remove</button>
              </div>
            ))}
            <button type="button" onClick={() => faqs.append({ q: '', a: '' })} className="btn-secondary btn-sm"><Plus size={14} />Add question</button>
          </div>
        </Card>
        <Card title="Policies" description="Write your own text and have it reviewed by a legal professional. Plain text only.">
          <div className="grid gap-4">{POLICIES.map(([k, title]) => <TextArea key={k} label={title} rows={4} {...f.register(`site.policies.${k}`)} />)}</div>
        </Card>
        <div className="sticky bottom-3 flex justify-end"><button disabled={save.isPending} className="btn-primary shadow-lift">{save.isPending ? 'Saving…' : 'Save changes'}</button></div>
      </form>
    </>
  )
}
