import { Link, useNavigate } from 'react-router-dom'
import { Seo } from '../lib/site'
import { CarSilhouette } from '../ui/art'

export function NotFound() {
  const navigate = useNavigate()
  return (
    <main className="night grid min-h-screen place-items-center px-6 text-center text-white">
      <Seo title="Page not found" noindex />
      <div>
        <CarSilhouette className="mx-auto w-64 text-white/30" />
        <p className="eyebrow mt-6 !text-slate-400">Error 404</p>
        <h1 className="display mt-2 text-4xl">This road ends here</h1>
        <p className="mt-3 text-slate-300">The page you asked for does not exist or has moved.</p>
        <div className="mt-8 flex justify-center gap-3">
          <button type="button" className="btn-secondary" onClick={() => navigate(-1)}>Go back</button>
          <Link to="/" className="btn-primary">Home</Link>
        </div>
      </div>
    </main>
  )
}
