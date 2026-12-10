// What a visitor sees when a company's website is suspended or deleted: no raw errors, no private reasons.
import { Link } from 'react-router-dom'
import { CarFront, Trash2, PauseCircle } from 'lucide-react'
import { Seo } from '../lib/site'

export function UnavailablePage({ kind }: { kind: 'suspended' | 'deleted' }) {
  const deleted = kind === 'deleted'
  return (
    <main className="grid min-h-screen place-items-center bg-ink-950 px-4 py-12">
      <Seo title={deleted ? 'No longer available' : 'Temporarily unavailable'} noindex />
      <section className="rise w-full max-w-lg rounded-[2rem] bg-surface p-8 text-center shadow-lift sm:p-12" role="alert">
        <span className={`mx-auto grid size-20 place-items-center rounded-3xl ${deleted ? 'bg-red-500/10 text-red-500' : 'bg-amber-500/10 text-amber-500'}`}>
          {deleted ? <Trash2 size={36} /> : <PauseCircle size={36} />}
        </span>
        <div className="mx-auto mt-4 grid size-9 place-items-center rounded-xl bg-mist text-muted"><CarFront size={18} /></div>
        <h1 className="display mt-4 text-2xl text-strong sm:text-3xl">
          {deleted ? 'This Car Rental Website Is No Longer Available' : 'This Car Rental Company Is Temporarily Unavailable'}
        </h1>
        <p className="mt-4 text-muted">
          {deleted
            ? 'The website or service you are trying to access is no longer available. Please contact the business directly if you need further assistance.'
            : "We're sorry, but this company's online system is currently unavailable. Please contact the business administrator for further information."}
        </p>
        <Link to="/" className="btn-primary mt-8 inline-flex">Go to the main website</Link>
      </section>
    </main>
  )
}
