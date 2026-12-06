import { useState } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import { ConsentScreen, needsConsent } from './Consent'
import { getSession } from '../lib/auth'

export function RequireAuth({ role, children }: { role?: 'supervisor' | 'pm'; children: React.ReactNode }) {
  const loc = useLocation()
  const s = getSession()
  const [, rerender] = useState(0)
  if (!s) return <Navigate to={`/login?next=${encodeURIComponent(loc.pathname + loc.search)}`} replace />
  if (role && s.user.role !== role) {
    return (
      <div className="mx-auto flex min-h-full max-w-md flex-col justify-center gap-3 p-6 text-center">
        <div className="text-4xl">🔒</div>
        <div className="text-xl font-bold text-ink">This screen is for {role === 'pm' ? 'project managers' : 'supervisors'}</div>
        <div className="text-muted">You are logged in as {s.user.name} ({s.user.role === 'pm' ? 'project manager' : 'supervisor'}).</div>
        <a className="text-saffron-d underline" href={s.user.role === 'pm' ? '/pm' : '/site'}>Go to my screen</a>
      </div>
    )
  }
  if (needsConsent(s.user.id)) return <ConsentScreen uid={s.user.id} onDone={() => rerender((n) => n + 1)} />
  return <>{children}</>
}
