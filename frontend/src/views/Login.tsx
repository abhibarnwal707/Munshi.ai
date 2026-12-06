import { useEffect, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../lib/api'
import { getSession, setSession, type Session } from '../lib/auth'
import { Button, Icon, Wordmark } from '../components/ui'
import { Link } from 'react-router-dom'

type Site = { code: string; name: string; city: string }

function Field({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return <label className="block"><span className="mb-1.5 block text-[14px] font-medium">{label}</span>{children}{hint && <span className="mt-1 block text-[13px] text-muted">{hint}</span>}</label>
}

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
  const input = 'h-12 w-full rounded-[3px] border border-control bg-surface px-3.5 text-base outline-none transition-colors focus:border-ink'
  return (
    <div className="min-h-full bg-ground">
      <div className="mx-auto flex min-h-full max-w-md flex-col gap-6 px-5 pb-10 pt-[max(1.5rem,env(safe-area-inset-top))]">
        <Link to="/" aria-label="AI Munshi home" className="self-start"><Wordmark /></Link>
        <div>
          <h1 className="text-[28px] font-semibold leading-tight tracking-[-0.02em]">{mode === 'login' ? 'Log in' : 'Create your account'}</h1>
          <p className="mt-1.5 text-[15px] text-muted">Every entry and approval is recorded under your account. AI use has a daily limit per account.</p>
        </div>
        <div className="grid grid-cols-2 rounded-[4px] bg-raised p-1" role="tablist">
          {(['login', 'signup'] as const).map((m) => (
            <button key={m} role="tab" aria-selected={mode === m} onClick={() => { setMode(m); setErr(null) }}
              className={`press h-10 rounded-[3px] text-[14px] font-semibold ${mode === m ? 'bg-surface text-ink' : 'text-muted hover:text-ink'}`}>
              {m === 'login' ? 'Log in' : 'New account'}
            </button>
          ))}
        </div>
        <form onSubmit={submit} className="cut-br space-y-4 bg-surface p-5">
          {mode === 'signup' && <Field label="Full name"><input className={input} value={f.name} onChange={set('name')} autoComplete="name" required /></Field>}
          <Field label="Email"><input className={input} type="email" autoComplete="email" value={f.email} onChange={set('email')} required /></Field>
          <Field label="Password" hint={mode === 'signup' ? 'At least 6 characters' : undefined}>
            <input className={input} type="password" autoComplete={mode === 'login' ? 'current-password' : 'new-password'} value={f.password} onChange={set('password')} required minLength={mode === 'signup' ? 6 : undefined} />
          </Field>
          {mode === 'signup' && (
            <>
              <div>
                <span className="mb-1.5 block text-[14px] font-medium">I am a</span>
                <div className="grid grid-cols-2 gap-2">
                  {([['supervisor', 'Supervisor', 'mic'], ['pm', 'Project manager', 'inbox']] as const).map(([v, l, ic]) => (
                    <button type="button" key={v} onClick={() => setF({ ...f, role: v })} aria-pressed={f.role === v}
                      className={`press flex h-12 items-center justify-center gap-2 rounded-[3px] border text-[14px] font-semibold ${f.role === v ? 'border-ink bg-ink text-white' : 'border-control bg-surface text-ink-2 hover:border-ink'}`}>
                      <Icon name={ic} size={17} />{l}</button>
                  ))}
                </div>
              </div>
              {f.role === 'pm' && <Field label="Project manager code" hint="From your company admin"><input className={input} type="password" value={f.pm_code} onChange={set('pm_code')} required /></Field>}
              {f.role === 'supervisor' && <Field label="Invite code" hint="From your PM. It puts you on the right site."><input className={`${input} uppercase tracking-[0.2em]`} value={f.invite_code} onChange={set('invite_code')} autoCapitalize="characters" /></Field>}
              {(f.role === 'pm' || !f.invite_code) && (
                <Field label="Site">
                  <select className={input} value={f.site} onChange={set('site')}>
                    {sites.map((s) => <option key={s.code} value={s.code}>{s.city} · {s.name.split('–')[1]?.trim() ?? s.name}</option>)}
                  </select>
                </Field>
              )}
            </>
          )}
          {err && <div role="alert" className="flex gap-2 rounded-[3px] bg-neg-bg px-3 py-2.5 text-sm text-neg-ink"><Icon name="alert" size={16} className="mt-0.5" />{err}</div>}
          <Button variant="primary" size="xl" className="w-full" disabled={busy}>{busy ? 'Please wait…' : mode === 'login' ? 'Log in' : 'Create account'}</Button>
        </form>
      </div>
    </div>
  )
}
