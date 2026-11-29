import { Link } from 'react-router-dom'
import { getSession, logout } from '../lib/auth'

const roles = [
  { to: '/site', title: 'Supervisor', sub: 'Voice entry: Hindi, Tamil, English and mixes', icon: '🦺' },
  { to: '/pm', title: 'Project manager', sub: 'Approve exceptions, decision history', icon: '✅' },
  { to: '/console', title: 'Ops Console', sub: 'Action log, latency, ledgers', icon: '📊' },
]

export default function Home() {
  return (
    <div className="mx-auto flex min-h-full max-w-md flex-col justify-center gap-6 p-6">
      <div>
        <div className="text-sm font-semibold uppercase tracking-[0.2em] text-saffron">AI Munshi</div>
        <h1 className="mt-1 text-3xl font-extrabold leading-tight text-ink">Speak it on site.<br />It's verified, posted and approved.</h1>
        <p className="mt-2 text-muted">Voice clerk for construction sites on Gemini Live.</p>
      </div>
      {getSession() ? (
        <div className="flex items-center justify-between rounded-xl bg-card px-4 py-3 text-sm shadow-sm">
          <span>Logged in as <b>{getSession()!.user.name}</b> ({getSession()!.user.role === 'pm' ? 'project manager' : 'supervisor'})</span>
          <button className="text-saffron-d" onClick={logout}>log out</button>
        </div>
      ) : (
        <div className="grid grid-cols-2 gap-3">
          <Link to="/login" className="rounded-xl bg-ink py-3 text-center font-bold text-white">Log in</Link>
          <Link to="/login?mode=signup" className="rounded-xl border-2 border-ink py-3 text-center font-bold text-ink">Create account</Link>
        </div>
      )}
      <div className="space-y-3">
        {roles.map((r) => (
          <Link key={r.to} to={r.to} className="flex items-center gap-4 rounded-2xl bg-card p-4 shadow-sm transition hover:shadow-md">
            <span className="text-3xl">{r.icon}</span>
            <span><span className="block text-lg font-bold text-ink">{r.title}</span><span className="text-sm text-muted">{r.sub}</span></span>
          </Link>
        ))}
      </div>
    </div>
  )
}
