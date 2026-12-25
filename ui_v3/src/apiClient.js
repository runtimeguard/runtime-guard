export const API_BASE = 'http://127.0.0.1:5001'
export const SIGN_IN_REQUIRED_EVENT = 'airg-sign-in-required'

const TOKEN_KEY = 'airg-ui-token'
const TOKEN_HEADER = 'X-AIRG-UI-TOKEN'

export function saveToken(token) {
  localStorage.setItem(TOKEN_KEY, String(token || '').trim())
}

// `airg login` prints a link ending in #token=...; store it and clear the address bar.
export function captureTokenFromHash() {
  const token = new URLSearchParams(window.location.hash.replace(/^#/, '')).get('token')
  if (!token) return false
  saveToken(token)
  window.history.replaceState(null, '', window.location.pathname + window.location.search)
  return true
}

export async function apiFetch(url, options = {}) {
  const headers = new Headers(options.headers || {})
  const token = localStorage.getItem(TOKEN_KEY)
  if (token) headers.set(TOKEN_HEADER, token)
  const res = await fetch(url, { ...options, headers })
  if (res.status === 401) window.dispatchEvent(new Event(SIGN_IN_REQUIRED_EVENT))
  return res
}

export async function isSignedIn() {
  const res = await apiFetch(`${API_BASE}/auth/status`)
  if (!res.ok) return false
  return Boolean((await res.json()).authenticated)
}
