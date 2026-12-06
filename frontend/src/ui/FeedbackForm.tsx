// "Tell us what you think" for the main website and for each company website.
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { useMutation } from '@tanstack/react-query'
import { Send, Star } from 'lucide-react'
import { z } from 'zod'
import { api, ApiError, errorText } from '../lib/api'
import { Alert, Field, TextArea } from './kit'

const schema = z.object({
  name: z.string().trim().max(150, 'Use at most 150 characters'),
  email: z.string().trim().refine((v) => !v || z.email().safeParse(v).success, 'Enter a valid email address'),
  message: z.string().trim().min(5, 'Write at least 5 characters').max(2000, 'Use at most 2000 characters'),
  company_website: z.string(),
  agree: z.literal(true, { error: 'Tick the box to agree before sending' }),
})
type Values = z.infer<typeof schema>
const EMPTY = { name: '', email: '', message: '', company_website: '', agree: false } as unknown as Values

/** `to` is the public endpoint of the website the visitor is on; `privacyPath` is that website's privacy policy. */
export function FeedbackForm({ to, recipient, privacyPath }: { to: string; recipient: string; privacyPath: string }) {
  const [rating, setRating] = useState(0)
  const [ratingError, setRatingError] = useState(false)
  const { register, handleSubmit, reset, formState: { errors } } = useForm<Values>({ resolver: zodResolver(schema), defaultValues: EMPTY })
  const send = useMutation({
    mutationFn: ({ agree: _agree, ...values }: Values) => api<{ detail: string }>(to, { method: 'POST', json: { ...values, rating } }),
    onSuccess: () => { reset(EMPTY); setRating(0) },
  })
  const failure = send.error instanceof ApiError && send.error.status === 429
    ? 'Too much feedback was sent from your connection. Please try again later.'
    : errorText(send.error)

  return (
    <div className="card mx-auto max-w-2xl p-5 sm:p-8">
      <h2 className="display text-2xl text-strong">Share your feedback</h2>
      <p className="mt-1 text-sm text-muted">Your feedback goes to {recipient}. You do not need an account.</p>
      {send.isSuccess ? (
        <div className="mt-5 space-y-4">
          <Alert tone="success" title="Feedback sent">{send.data.detail}</Alert>
          <button type="button" className="btn-secondary" onClick={() => send.reset()}>Send more feedback</button>
        </div>
      ) : (
        <form noValidate onSubmit={handleSubmit((v) => { if (!rating) return setRatingError(true); send.mutate(v) })} className="mt-5 grid gap-4 sm:grid-cols-2">
          <fieldset className="sm:col-span-2">
            <legend className="mb-1.5 text-sm font-medium text-strong">How was your experience?</legend>
            <div className="flex gap-1" role="radiogroup" aria-label="Rating">
              {[1, 2, 3, 4, 5].map((n) => (
                <button key={n} type="button" role="radio" aria-checked={rating === n} aria-label={`${n} out of 5`}
                        onClick={() => { setRating(n); setRatingError(false) }} className="rounded-lg p-1 transition hover:scale-110">
                  <Star size={30} className={n <= rating ? 'fill-amber-400 text-amber-400' : 'text-slate-300'} />
                </button>
              ))}
            </div>
            {ratingError && <p role="alert" className="mt-1 text-xs text-red-600">Choose a rating from 1 to 5 stars</p>}
          </fieldset>
          <Field label="Your name (optional)" autoComplete="name" maxLength={150} placeholder="Enter your name" error={errors.name?.message} {...register('name')} />
          <Field label="Email (optional)" type="email" autoComplete="email" error={errors.email?.message} {...register('email')} />
          <TextArea className="sm:col-span-2" label="Your feedback" required rows={5} maxLength={2000} placeholder="What went well? What could be better?" error={errors.message?.message} {...register('message')} />
          <div aria-hidden="true" className="absolute -left-[9999px] size-px overflow-hidden">
            <label>Leave this empty<input type="text" tabIndex={-1} autoComplete="off" {...register('company_website')} /></label>
          </div>
          <div className="sm:col-span-2">
            <label className="check"><input type="checkbox" aria-invalid={!!errors.agree} {...register('agree')} /><span>I agree that {recipient} may read this feedback and use my name and email, if given, to reply. See the <Link className="link" to={privacyPath} target="_blank">Privacy Policy</Link>.</span></label>
            {errors.agree && <p role="alert" className="mt-1 text-xs text-red-600">{errors.agree.message}</p>}
          </div>
          {send.isError && <div className="sm:col-span-2"><Alert tone="error">{failure}</Alert></div>}
          <div className="sm:col-span-2">
            <button className="btn-primary w-full sm:w-auto" disabled={send.isPending}><Send size={16} />{send.isPending ? 'Sending…' : 'Send feedback'}</button>
          </div>
        </form>
      )}
    </div>
  )
}
