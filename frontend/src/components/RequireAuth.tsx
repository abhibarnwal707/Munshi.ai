import { useState } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import { ConsentScreen, needsConsent } from './Consent'
import { getSession } from '../lib/auth'
import { Icon } from './ui'

export function RequireAuth({ role, children }: { role?: 'supervisor' | 'pm'; children: React.ReactNode }) {
  const loc = useLocation()
  const s = getSession()
  const [, rerender] = useState(0)
  if (!s) return <Navigate to={`/login?next=${encodeURIComponent(loc.pathname + loc.search)}`} replace />
  if (role && s.user.role !== role) {
    return (
      <div className="mx-auto flex min-h-full max-w-md flex-col justify-center gap-3 p-6">
        <span className="grid h-12 w-12 place-items-center rounded-[3px] bg-surface"><Icon name="lock" size={22} /></span>
        <h1 className="text-[22px] font-semibold leading-tight">This screen is for {role === 'pm' ? 'project managers' : 'supervisors'}</h1>
        <p className="text-[15px] text-muted">You are logged in as {s.user.name} ({s.user.role === 'pm' ? 'project manager' : 'supervisor'}).</p>
        <a className="press mt-2 inline-flex h-12 items-center justify-center gap-2 rounded-[3px] bg-ink px-5 font-semibold text-white" href={s.user.role === 'pm' ? '/pm' : '/site'}>Go to my screen <Icon name="chevron" size={18} /></a>
      </div>
    )
  }
  if (needsConsent(s.user.id)) return <ConsentScreen uid={s.user.id} onDone={() => rerender((n) => n + 1)} />
  return <>{children}</>
}
