import { useEffect, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../lib/api'
import { getSession, setSession, type Session } from '../lib/auth'

type Site = { code: string; name: string; city: string }

export default function Login() {
  const nav = useNavigate()
  const [params] = useSearchParams()
  const [mode, setMode] = useState<'login' | 'signup'>(params.get('mode') === 'signup' ? 'signup' : 'login')
  const [sites, setSites] = useState<Site[]>([])
  const [f, setF] = useState({ name: '', email: '', password: '', role: 'supervisor', site: 'PNQ-B', pm_code: '', invite_code: '' })
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => { fetch('/api/sites').then((r) => r.json()).then(setSites) }, [])
  useEffect(() => { const s = getSession(); if (s) nav(s.user.role === 'pm' ? '/pm' : '/site', { replace: true }) }, [nav])

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    setErr(null); setBusy(true)
    try {
      const s = mode === 'login'
        ? await api<Session>('/api/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ email: f.email, password: f.password }) })
        : await api<Session>('/api/auth/signup', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(f) })
      setSession(s)
      nav(params.get('next') || (s.user.role === 'pm' ? '/pm' : '/site'), { replace: true })
    } catch (ex) { setErr((ex as Error).message) } finally { setBusy(false) }
  }

  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value })
  const input = 'w-full rounded-xl border border-line bg-card px-4 py-3 text-base outline-none focus:border-saffron'
  return (
    <div className="mx-auto flex min-h-full max-w-md flex-col justify-center gap-5 p-6">
      <div>
        <div className="text-sm font-semibold uppercase tracking-[0.2em] text-saffron">AI Munshi</div>
        <h1 className="mt-1 text-3xl font-extrabold text-ink">{mode === 'login' ? 'Log in' : 'Create account'}</h1>
        <p className="mt-1 text-muted">Every entry and approval is recorded under your account. AI use has a daily limit per account.</p>
      </div>
      <div className="flex rounded-xl bg-ink/5 p-1">
        {(['login', 'signup'] as const).map((m) => (
          <button key={m} onClick={() => { setMode(m); setErr(null) }} className={`flex-1 rounded-lg py-2 text-sm font-bold ${mode === m ? 'bg-card text-ink shadow-sm' : 'text-muted'}`}>
            {m === 'login' ? 'Log in' : 'New account'}
          </button>
        ))}
      </div>
      <form onSubmit={submit} className="space-y-3">
        {mode === 'signup' && <input className={input} placeholder="Full name" value={f.name} onChange={set('name')} required />}
        <input className={input} type="email" placeholder="Email" autoComplete="email" value={f.email} onChange={set('email')} required />
        <input className={input} type="password" placeholder="Password (min 6 characters)" autoComplete={mode === 'login' ? 'current-password' : 'new-password'} value={f.password} onChange={set('password')} required />
        {mode === 'signup' && (
          <>
            <div className="grid grid-cols-2 gap-2">
              {[['supervisor', '🦺 Supervisor'], ['pm', '✅ Project manager']].map(([v, l]) => (
                <button type="button" key={v} onClick={() => setF({ ...f, role: v })}
                  className={`rounded-xl border-2 p-3 text-sm font-bold ${f.role === v ? 'border-saffron bg-saffron/10 text-ink' : 'border-line bg-card text-muted'}`}>{l}</button>
              ))}
            </div>
            {f.role === 'pm' && <input className={input} type="password" placeholder="Project manager code" value={f.pm_code} onChange={set('pm_code')} required />}
            {f.role === 'supervisor' && <input className={`${input} uppercase tracking-widest`} placeholder="Invite code from your PM" value={f.invite_code} onChange={set('invite_code')} autoCapitalize="characters" />}
            {(f.role === 'pm' || !f.invite_code) && (
              <select className={input} value={f.site} onChange={set('site')}>
                {sites.map((s) => <option key={s.code} value={s.code}>{s.city} · {s.name.split('–')[1]?.trim() ?? s.name}</option>)}
              </select>
            )}
          </>
        )}
        {err && <div className="rounded-lg bg-bad/10 px-3 py-2 text-sm text-bad">{err}</div>}
        <button disabled={busy} className="h-14 w-full rounded-xl bg-ink text-lg font-bold text-white disabled:opacity-50">{busy ? '…' : mode === 'login' ? 'Log in' : 'Create account'}</button>
      </form>
    </div>
  )
}
