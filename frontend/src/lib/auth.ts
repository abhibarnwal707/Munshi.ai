export type SessionUser = { id: number; name: string; email: string; role: 'supervisor' | 'pm'; site: string | null }
export type Session = { token: string; user: SessionUser }

const KEY = 'munshi.session'

export function getSession(): Session | null {
  try { return JSON.parse(localStorage.getItem(KEY) || 'null') } catch { return null }
}
export function setSession(s: Session) { localStorage.setItem(KEY, JSON.stringify(s)) }
export function logout() { localStorage.removeItem(KEY); location.href = '/login' }
export function token(): string { return getSession()?.token ?? '' }
