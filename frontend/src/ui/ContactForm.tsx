// The "write to us" form on the main website and on each company website.
import { Link } from 'react-router-dom'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { useMutation } from '@tanstack/react-query'
import { Mail, Phone, Send, UserRound } from 'lucide-react'
import { z } from 'zod'
import { api, ApiError, errorText } from '../lib/api'
import { Alert, Field, TextArea } from './kit'

// The same limits the server enforces.
const schema = z.object({
  name: z.string().trim().min(2, 'Enter your name').max(150, 'Use at most 150 characters'),
  email: z.string().trim().pipe(z.email('Enter a valid email address')),
  phone: z.string().trim().max(30, 'Use at most 30 characters'),
  subject: z.string().trim().min(2, 'Enter a subject').max(150, 'Use at most 150 characters'),
  message: z.string().trim().min(10, 'Write at least 10 characters').max(3000, 'Use at most 3000 characters'),
  company_website: z.string(),
  agree: z.literal(true, { error: 'Tick the box to agree before sending' }),
})
type Values = z.infer<typeof schema>
const EMPTY: Values = { name: '', email: '', phone: '', subject: '', message: '', company_website: '', agree: false as unknown as true }

/** `to` is the public endpoint of the website the visitor is on. */
export function ContactForm({ to, recipient, privacyPath }: { to: string; recipient: string; privacyPath: string }) {
  const { register, handleSubmit, reset, formState: { errors } } = useForm<Values>({ resolver: zodResolver(schema), defaultValues: EMPTY })
  const send = useMutation({
    mutationFn: ({ agree: _agree, ...values }: Values) => api<{ detail: string }>(to, { method: 'POST', json: values }),
    onSuccess: () => reset(EMPTY),
  })
  const failure = send.error instanceof ApiError && send.error.status === 429
    ? 'Too many messages were sent from your connection. Please try again later.'
    : errorText(send.error)

  return (
    <div className="card mx-auto max-w-2xl p-5 sm:p-8">
      <h2 className="display text-2xl text-strong">Send us a message</h2>
      <p className="mt-1 text-sm text-muted">Your message goes to {recipient}. The reply comes to your email.</p>
      {send.isSuccess ? (
        <div className="mt-5 space-y-4">
          <Alert tone="success" title="Message sent">{send.data.detail}</Alert>
          <button type="button" className="btn-secondary" onClick={() => send.reset()}>Send another message</button>
        </div>
      ) : (
        <form noValidate onSubmit={handleSubmit((values) => send.mutate(values))} className="mt-5 grid gap-4 sm:grid-cols-2">
          <Field label="Your name" required autoComplete="name" maxLength={150} icon={<UserRound size={16} />} placeholder="Enter your name" error={errors.name?.message} {...register('name')} />
          <Field label="Email" type="email" required autoComplete="email" icon={<Mail size={16} />} error={errors.email?.message} {...register('email')} />
          <Field label="Phone (optional)" type="tel" autoComplete="tel" maxLength={30} icon={<Phone size={16} />} error={errors.phone?.message} {...register('phone')} />
          <Field label="Subject" required maxLength={150} placeholder="What is this about?" error={errors.subject?.message} {...register('subject')} />
          <TextArea className="sm:col-span-2" label="Message" required rows={6} maxLength={3000} placeholder="Write your message" error={errors.message?.message} {...register('message')} />
          {/* Left empty by people; only automated programs fill it in. */}
          <div aria-hidden="true" className="absolute -left-[9999px] size-px overflow-hidden">
            <label>Leave this empty<input type="text" tabIndex={-1} autoComplete="off" {...register('company_website')} /></label>
          </div>
          <div className="sm:col-span-2">
            <label className="check"><input type="checkbox" aria-invalid={!!errors.agree} {...register('agree')} /><span>I agree that {recipient} may use my name, email and phone number to reply to this message. See the <Link className="link" to={privacyPath} target="_blank">Privacy Policy</Link>.</span></label>
            {errors.agree && <p role="alert" className="mt-1 text-xs text-red-600">{errors.agree.message}</p>}
          </div>
          {send.isError && <div className="sm:col-span-2"><Alert tone="error">{failure}</Alert></div>}
          <div className="sm:col-span-2">
            <button className="btn-primary w-full sm:w-auto" disabled={send.isPending}><Send size={16} />{send.isPending ? 'Sending…' : 'Send message'}</button>
          </div>
        </form>
      )}
    </div>
  )
}
