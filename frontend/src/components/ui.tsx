// Shared UI primitives: one outline icon set (1.75px stroke), the product mark, buttons and status pills.
import { useEffect, useState, type ButtonHTMLAttributes, type ReactNode } from 'react'
import { token } from '../lib/auth'

const PATHS: Record<string, ReactNode> = {
  mic: <><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0 0 14 0M12 18v3" /></>,
  stop: <rect x="6" y="6" width="12" height="12" rx="1.5" />,
  pause: <path d="M9 5v14M15 5v14" />,
  hand: <path d="M8 13V5.5a1.5 1.5 0 0 1 3 0V12m0-6.5V4a1.5 1.5 0 0 1 3 0v8m0-6.5a1.5 1.5 0 0 1 3 0V14a7 7 0 0 1-7 7 6 6 0 0 1-5-2.7L3.2 14.6a1.6 1.6 0 0 1 2.5-2L8 15" />,
  camera: <><path d="M4 8h3l2-3h6l2 3h3v11H4z" /><circle cx="12" cy="13" r="3.5" /></>,
  truck: <><path d="M3 6h11v10H3zM14 10h4l3 3v3h-7" /><circle cx="7" cy="17.5" r="1.8" /><circle cx="17" cy="17.5" r="1.8" /></>,
  keyboard: <><rect x="3" y="6" width="18" height="12" rx="2" /><path d="M7 10h.01M11 10h.01M15 10h.01M7 14h10" /></>,
  check: <path d="M5 12.5l4.5 4.5L19 7.5" />,
  x: <path d="M6 6l12 12M18 6L6 18" />,
  undo: <path d="M9 7L4 12l5 5M4 12h11a5 5 0 0 1 0 10h-2" />,
  bell: <path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15zM10 20.5a2 2 0 0 0 4 0" />,
  user: <><circle cx="12" cy="8" r="4" /><path d="M4 21a8 8 0 0 1 16 0" /></>,
  logout: <path d="M14 4h5v16h-5M10 8l-4 4 4 4M6 12h10" />,
  chevron: <path d="M9 6l6 6-6 6" />,
  send: <path d="M4 12l16-8-6 16-2.5-6.5z" />,
  file: <path d="M6 3h8l4 4v14H6zM14 3v4h4M9 12h6M9 16h6" />,
  download: <path d="M12 4v11M7 10l5 5 5-5M5 20h14" />,
  wifiOff: <path d="M3 3l18 18M8.5 16.5a5 5 0 0 1 7 0M5 13a10 10 0 0 1 4-2.4M19 13a10 10 0 0 0-3.5-2.2M2 9.5a15 15 0 0 1 4.2-2.6M22 9.5A15 15 0 0 0 11 5.1M12 20h.01" />,
  volume: <path d="M4 9v6h4l5 4V5L8 9zM16.5 8.5a5 5 0 0 1 0 7M19 6a9 9 0 0 1 0 12" />,
  menu: <path d="M4 7h16M4 12h16M4 17h16" />,
  chart: <path d="M4 20h16M7 16v-5M12 16V7M17 16v-8" />,
  plus: <path d="M12 5v14M5 12h14" />,
  clock: <><circle cx="12" cy="12" r="8.5" /><path d="M12 7.5V12l3 2" /></>,
  inbox: <path d="M4 13l2.5-8h11l2.5 8v6H4zM4 13h5l1 2h4l1-2h5" />,
  history: <path d="M4 12a8 8 0 1 0 2.5-5.8M4 4v4h4M12 8v4l3 2" />,
  sparkle: <path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8zM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z" />,
  report: <path d="M6 3h12v18H6zM9 8h6M9 12h6M9 16h3" />,
  print: <path d="M7 9V3h10v6M7 17H4v-8h16v8h-3M7 14h10v7H7z" />,
  share: <path d="M8 12h8M14 6l6 6-6 6M4 4v16" />,
  sliders: <path d="M4 7h10M18 7h2M4 17h2M10 17h10M14 4v6M6 14v6" />,
  photo: <><rect x="3" y="5" width="18" height="14" rx="1.5" /><circle cx="9" cy="10" r="1.6" /><path d="M21 16l-5-5-8 8" /></>,
  lock: <><rect x="5" y="10" width="14" height="10" rx="1.5" /><path d="M8 10V7a4 4 0 0 1 8 0v3" /></>,
  info: <><circle cx="12" cy="12" r="8.5" /><path d="M12 11v5M12 8h.01" /></>,
  alert: <path d="M12 4l9 16H3zM12 10v4M12 17h.01" />,
  refresh: <path d="M20 11a8 8 0 0 0-14.3-4.3L4 9M4 4v5h5M4 13a8 8 0 0 0 14.3 4.3L20 15M20 20v-5h-5" />,
  link: <path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1" />,
  pin: <path d="M12 21s-6-5.3-6-10a6 6 0 0 1 12 0c0 4.7-6 10-6 10zM12 13a2 2 0 1 0 0-4 2 2 0 0 0 0 4z" />,
  box: <path d="M3 7l9-4 9 4-9 4zM3 7v10l9 4 9-4V7M12 11v10" />,
}

export type IconName = keyof typeof PATHS
export function Icon({ name, size = 20, className = '', stroke = 1.75 }: { name: IconName; size?: number; className?: string; stroke?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={stroke}
      strokeLinecap="round" strokeLinejoin="round" className={`shrink-0 ${className}`} aria-hidden="true">
      {PATHS[name]}
    </svg>
  )
}

/** The product mark: two slanted signal-red bars, the hazard stripe reduced to a sign. */
export function Mark({ size = 24, color = '#c62f2f' }: { size?: number; color?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" className="shrink-0">
      <path d="M2 30L18 2h9L11 30z" fill={color} />
      <path d="M17 30l9-15.75V30z" fill={color} />
    </svg>
  )
}

/** Stacked uppercase wordmark beside the mark, as on the reference's plate. */
export function Wordmark({ sub, size = 'md' }: { sub?: string; size?: 'md' | 'lg' }) {
  const lg = size === 'lg'
  return (
    <span className="flex items-center gap-2">
      <Mark size={lg ? 40 : 24} />
      <span className={`wordmark ${lg ? 'text-[26px]' : 'text-[13px]'}`}>AI<br />Munshi</span>
      {sub && <span className="ml-2 border-l border-control pl-3 text-[13px] font-medium text-muted">{sub}</span>}
    </span>
  )
}

type Variant = 'primary' | 'secondary' | 'ghost' | 'danger' | 'signal'
const VARIANT: Record<Variant, string> = {
  primary: 'bg-ink text-white hover:bg-ink-2 disabled:bg-control disabled:text-white',
  secondary: 'bg-surface text-ink border border-control hover:border-ink disabled:text-muted',
  ghost: 'text-ink hover:bg-raised disabled:text-muted',
  danger: 'bg-surface text-negative border border-control hover:border-negative disabled:text-muted',
  signal: 'bg-signal text-white hover:bg-signal-d disabled:opacity-50',
}
export function Button({ variant = 'secondary', size = 'md', icon, className = '', children, ...rest }:
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: 'sm' | 'md' | 'lg' | 'xl'; icon?: IconName }) {
  const sz = { sm: 'h-8 px-3 text-[13px] gap-1.5', md: 'h-10 px-4 text-sm gap-2', lg: 'h-12 px-5 text-[15px] gap-2', xl: 'h-14 px-6 text-base gap-2.5' }[size]
  return (
    <button {...rest} className={`press inline-flex items-center justify-center rounded-[3px] font-semibold ${sz} ${VARIANT[variant]} ${className}`}>
      {icon && <Icon name={icon} size={size === 'sm' ? 16 : 18} />}
      {children}
    </button>
  )
}

type Tone = 'positive' | 'negative' | 'warning' | 'neutral' | 'signal'
const TONE: Record<Tone, string> = {
  positive: 'bg-pos-bg text-pos-ink', negative: 'bg-neg-bg text-neg-ink', warning: 'bg-warn-bg text-warn-ink',
  neutral: 'bg-raised text-ink-2', signal: 'bg-signal text-white',
}
export function Pill({ tone = 'neutral', children, className = '' }: { tone?: Tone; children: ReactNode; className?: string }) {
  return <span className={`inline-flex h-6 flex-none items-center whitespace-nowrap rounded-[3px] px-2 text-xs font-semibold ${TONE[tone]} ${className}`}>{children}</span>
}

/** A one-line notice inside the flow (never a full-screen banner). */
export function Notice({ tone = 'neutral', icon, children, action }: { tone?: Tone; icon?: IconName; children: ReactNode; action?: ReactNode }) {
  return (
    <div className={`slide-in flex items-center gap-2.5 rounded-[3px] px-3 py-2.5 text-sm ${TONE[tone]}`}>
      {icon && <Icon name={icon} size={18} />}
      <div className="min-w-0 flex-1">{children}</div>
      {action}
    </div>
  )
}

export const inr = (v?: number | null) => (v == null ? '—' : `₹${Math.round(v).toLocaleString('en-IN')}`)

/** An image from an authenticated endpoint (a plain <img> can't send the bearer token, and tokens never go in URLs). */
export function AuthImg({ src, alt, className = '' }: { src: string; alt: string; className?: string }) {
  const [url, setUrl] = useState<string | null>(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let obj: string | null = null
    let gone = false
    setUrl(null); setFailed(false)
    fetch(src, { headers: { Authorization: `Bearer ${token()}` } })
      .then((r) => (r.ok ? r.blob() : Promise.reject(new Error(String(r.status)))))
      .then((b) => { if (!gone) { obj = URL.createObjectURL(b); setUrl(obj) } })
      .catch(() => { if (!gone) setFailed(true) })
    return () => { gone = true; if (obj) URL.revokeObjectURL(obj) }
  }, [src])
  if (failed) return <span className={`grid place-items-center bg-raised text-center text-[12px] text-muted ${className}`}>Photo unavailable</span>
  if (!url) return <span className={`block animate-pulse bg-raised ${className}`} aria-label="Loading photo" />
  return <img src={url} alt={alt} className={className} />
}
