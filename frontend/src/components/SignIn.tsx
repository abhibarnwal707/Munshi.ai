import { useEffect, useState } from 'react'
import { api } from '../lib/api'

export type Identity = { name: string; site: string; role: 'supervisor' | 'pm' }

const KEY = (role: string) => `munshi.identity.${role}`

export function loadIdentity(role: 'supervisor' | 'pm'): Identity | null {
  try { return JSON.parse(localStorage.getItem(KEY(role)) || 'null') } catch { return null }
}
export function saveIdentity(id: Identity) { localStorage.setItem(KEY(id.role), JSON.stringify(id)) }
export function clearIdentity(role: 'supervisor' | 'pm') { localStorage.removeItem(KEY(role)) }

type Site = { code: string; name: string; city: string; language: string; pm: string; supervisors: string[] }

/** Who is speaking / approving. Every entry and decision is recorded against this name. */
export function SignIn({ role, onDone, defaultSite }: { role: 'supervisor' | 'pm'; onDone: (id: Identity) => void; defaultSite?: string }) {
  const [sites, setSites] = useState<Site[]>([])
  const [site, setSite] = useState(defaultSite ?? 'PNQ-B')
  const [people, setPeople] = useState<{ name: string }[]>([])
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => { api<Site[]>('/api/sites').then(setSites) }, [])
  useEffect(() => { api<{ name: string }[]>(`/api/users?role=${role}&site=${site}`).then(setPeople) }, [role, site])

  async function go(n: string) {
    if (!n.trim()) return
    setBusy(true)
    try {
      const u = await api<{ name: string }>('/api/users', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: n.trim(), role, site }) })
      const id: Identity = { name: u.name, site, role }
      saveIdentity(id)
      onDone(id)
    } finally { setBusy(false) }
  }

  const title = role === 'pm' ? 'Approver sign-in' : 'Aapka naam? · Your name'
  return (
    <div className="mx-auto flex min-h-full max-w-md flex-col justify-center gap-5 p-6">
      <div>
        <div className="text-sm font-semibold uppercase tracking-[0.2em] text-saffron">AI Munshi</div>
        <h1 className="mt-1 text-3xl font-extrabold text-ink">{title}</h1>
        <p className="mt-1 text-muted">{role === 'pm' ? 'Your approvals are recorded under this name.' : 'Munshi will greet you and log every entry under your name.'}</p>
      </div>
      <div className="grid grid-cols-2 gap-2">
        {sites.map((s) => (
          <button key={s.code} onClick={() => setSite(s.code)}
            className={`rounded-xl border-2 p-3 text-left ${site === s.code ? 'border-saffron bg-saffron/10' : 'border-line bg-card'}`}>
            <div className="font-bold text-ink">{s.city}</div><div className="text-xs text-muted">{s.name.split('–')[1]}</div>
          </button>
        ))}
      </div>
      {people.length > 0 && (
        <div className="space-y-2">
          <div className="text-xs font-semibold uppercase tracking-wide text-muted">Tap your name</div>
          {people.map((p) => (
            <button key={p.name} disabled={busy} onClick={() => go(p.name)}
              className="flex w-full items-center gap-3 rounded-xl bg-card p-4 text-left text-lg font-semibold text-ink shadow-sm active:scale-[.99]">
              <span className="grid h-10 w-10 place-items-center rounded-full bg-ink text-white">{p.name[0]}</span>{p.name}
            </button>
          ))}
        </div>
      )}
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); go(name) }}>
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Or type a new name"
          className="flex-1 rounded-xl border border-line bg-card px-4 py-3 text-lg" />
        <button disabled={busy || !name.trim()} className="rounded-xl bg-ink px-5 font-bold text-white disabled:opacity-40">Go</button>
      </form>
    </div>
  )
}
