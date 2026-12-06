import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import './lib/theme'
import './lib/motion'
import App from './App.tsx'

// The server writes title and description tags into the page for search engines. The app now writes its own.
document.querySelectorAll('head [data-seo]').forEach((tag) => tag.remove())

// Lets the site be installed and keeps its own files for fast starts. Not used while developing.
if ('serviceWorker' in navigator && import.meta.env.PROD) {
  window.addEventListener('load', () => { navigator.serviceWorker.register('/sw.js').catch(() => undefined) })
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
