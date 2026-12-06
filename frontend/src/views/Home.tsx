import { Link } from 'react-router-dom'
import { getSession, logout } from '../lib/auth'
import { Icon, Wordmark, type IconName } from '../components/ui'

const roles: { to: string; title: string; sub: string; icon: IconName; device: string }[] = [
  { to: '/site', title: 'Supervisor', sub: 'Record deliveries, attendance and petty cash by voice', icon: 'mic', device: 'Phone' },
  { to: '/pm', title: 'Project manager', sub: 'Approve shortages and over-rate bills, ask about the site', icon: 'inbox', device: 'Phone' },
  { to: '/console', title: 'Ops console', sub: 'Live action log, goods receipts, stock and response times', icon: 'chart', device: 'Laptop' },
]

/** An example read-back, drawn as the real slip the supervisor sees. */
function ExampleSlip() {
  return (
    <div className="cut-br overflow-hidden bg-surface" aria-label="Example read-back">
      <div className="h-1.5 bg-warning" aria-hidden="true" />
      <div className="p-5">
        <div className="flex items-center justify-between"><span className="spec">Goods receipt · example</span><span className="rounded-[3px] bg-warn-bg px-2 py-0.5 text-xs font-semibold text-warn-ink">Needs PM approval</span></div>
        <div className="mt-3 bg-ground px-3 py-2.5">
          <div className="spec">Challan no.</div>
          <div className="tabular mt-0.5 text-[30px] font-semibold leading-none tracking-[0.18em]"><s className="mr-2 font-normal text-negative/70">4 4 7 1</s>4 4 1 7</div>
        </div>
        {[['Vendor', 'Ambuja Cement'], ['Item', 'OPC 53'], ['Quantity', <span key="q" className="tabular"><s className="mr-2 font-normal text-negative/70">400 bag</s>380 bag <span className="ml-1 text-sm font-medium text-negative">PO 400</span></span>]].map(([k, v]) => (
          <div key={k as string} className="flex items-baseline justify-between gap-4 border-b border-dashed border-control py-2 last:border-0">
            <span className="text-[13px] text-muted">{k}</span><span className="text-right text-[17px] font-semibold">{v}</span>
          </div>
        ))}
        <div className="mt-3 flex gap-2 rounded-[3px] bg-warn-bg px-3 py-2 text-sm text-warn-ink"><Icon name="alert" size={16} className="mt-0.5" /><span><b className="font-semibold">Shortage</b> · 20 bag kam aaye, PM approve karenge</span></div>
      </div>
    </div>
  )
}

export default function Home() {
  const s = getSession()
  return (
    <div className="min-h-full bg-ground">
      <header className="mx-auto flex max-w-[1120px] items-center justify-between px-5 pt-[max(1.25rem,env(safe-area-inset-top))]">
        <Wordmark />
        {s ? (
          <span className="flex items-center gap-3 text-[13px]">
            <span className="hidden text-muted sm:inline">{s.user.name} · {s.user.role === 'pm' ? 'project manager' : 'supervisor'}</span>
            <button className="press flex items-center gap-1.5 rounded-[3px] px-2 py-1.5 font-semibold hover:bg-raised" onClick={logout}><Icon name="logout" size={16} />Log out</button>
          </span>
        ) : (
          <Link to="/login" className="press rounded-[3px] px-3 py-1.5 text-[13px] font-semibold hover:bg-raised">Log in</Link>
        )}
      </header>

      <main className="mx-auto grid max-w-[1120px] gap-10 px-5 pb-12 pt-10 lg:grid-cols-[1.3fr_1fr] lg:items-center lg:gap-16 lg:pt-20">
        <section>
          <h1 className="text-[27px] font-bold leading-[1.06] tracking-[-0.03em] sm:text-[44px]">Site entries by voice,<br />checked before they post.</h1>
          <p className="mt-4 max-w-[34rem] text-[17px] leading-relaxed text-ink-2">
            Supervisors speak in their own words, in real site noise. Munshi reads the challan, matches the purchase order, reads the entry back, and posts only after a clear yes.
          </p>

          <div className="mt-8">
            <div className="spec spec-rule flex justify-between pt-3"><span>Open a screen</span><span className="hidden sm:inline">{s ? 'Logged in' : 'Log in on the next step'}</span></div>
            <nav className="mt-2 divide-y divide-border bg-surface">
              {roles.map((r) => (
                <Link key={r.to} to={r.to} className="press group flex items-center gap-4 px-4 py-4 hover:bg-raised/60">
                  <span className="grid h-11 w-11 shrink-0 place-items-center rounded-[3px] bg-ink text-white group-hover:bg-signal"><Icon name={r.icon} size={20} /></span>
                  <span className="min-w-0 flex-1">
                    <span className="flex items-baseline gap-2"><span className="text-[17px] font-semibold">{r.title}</span><span className="text-xs text-muted">{r.device}</span></span>
                    <span className="block text-[14px] text-muted">{r.sub}</span>
                  </span>
                  <Icon name="chevron" size={20} className="text-steel group-hover:text-ink" />
                </Link>
              ))}
            </nav>
            {!s && (
              <p className="mt-3 text-[14px] text-muted">New here? <Link to="/login?mode=signup" className="font-semibold text-ink underline underline-offset-2">Create an account</Link></p>
            )}
          </div>
        </section>
        <aside className="lg:pl-4">
          <ExampleSlip />
          <p className="mt-3 text-[13px] text-muted">What the supervisor sees after saying “400 bag… nahi nahi, 380 bag, challan 4471… ruko, 4417”.</p>
        </aside>
      </main>
    </div>
  )
}
