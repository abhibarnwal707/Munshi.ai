import { Link } from 'react-router-dom'

const roles = [
  { to: '/site?site=PNQ-B', title: 'Supervisor · Pune Tower B', sub: 'Hindi / Hinglish voice entry', icon: '🦺' },
  { to: '/site?site=MAA-C', title: 'Supervisor · Chennai Tower C', sub: 'Tamil / Tanglish voice entry', icon: '🦺' },
  { to: '/pm', title: 'Project manager', sub: 'Approve exceptions', icon: '✅' },
  { to: '/console', title: 'Ops Console', sub: 'Action log, latency, ledgers', icon: '📊' },
]

export default function Home() {
  return (
    <div className="mx-auto flex min-h-full max-w-md flex-col justify-center gap-6 p-6">
      <div>
        <div className="text-sm font-semibold uppercase tracking-[0.2em] text-saffron">AI Munshi</div>
        <h1 className="mt-1 text-3xl font-extrabold leading-tight text-ink">Speak it on site.<br />It's verified, posted and approved.</h1>
        <p className="mt-2 text-muted">Voice clerk for construction sites on Gemini Live. Pick a role.</p>
      </div>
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
