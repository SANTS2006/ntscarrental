import { Component, type ReactNode } from 'react'

/** If a screen cannot be loaded or drawn (offline, a new release, or a bug), offer a reload
 *  instead of leaving a blank page. */
export class LoadError extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() {
    return { failed: true }
  }
  render() {
    if (!this.state.failed) return this.props.children
    return (
      <main role="alert" className="grid min-h-screen place-items-center bg-mist p-6">
        <div className="card max-w-md p-8 text-center">
          <h1 className="display text-2xl">This page could not be shown</h1>
          <p className="mb-6 mt-2 text-muted">Check your connection. A new version may also be available.</p>
          <button type="button" onClick={() => window.location.reload()} className="btn-primary">Reload</button>
        </div>
      </main>
    )
  }
}
