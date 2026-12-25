import React, { useEffect, useState } from 'react'
import { SIGN_IN_REQUIRED_EVENT, captureTokenFromHash, isSignedIn, saveToken } from '../apiClient'

export default function SignInBanner() {
  const [visible, setVisible] = useState(false)
  const [value, setValue] = useState('')
  const [error, setError] = useState('')

  async function refresh() {
    try {
      const ok = await isSignedIn()
      setVisible(!ok)
      return ok
    } catch {
      // Backend unreachable: the rest of the page already reports that.
      return false
    }
  }

  useEffect(() => {
    const onRequired = () => setVisible(true)
    const onHashChange = () => { if (captureTokenFromHash()) refresh() }
    window.addEventListener(SIGN_IN_REQUIRED_EVENT, onRequired)
    window.addEventListener('hashchange', onHashChange)
    refresh()
    return () => {
      window.removeEventListener(SIGN_IN_REQUIRED_EVENT, onRequired)
      window.removeEventListener('hashchange', onHashChange)
    }
  }, [])

  async function submit(event) {
    event.preventDefault()
    // Accept either the bare token or the whole link.
    saveToken(value.trim().split('token=').pop())
    const ok = await refresh()
    setError(ok ? '' : 'That token was not accepted.')
    if (ok) setValue('')
  }

  if (!visible) return null
  return (
    <form
      onSubmit={submit}
      role="alert"
      className="fixed bottom-4 left-1/2 -translate-x-1/2 z-50 w-[min(640px,92vw)] rounded-lg border border-[var(--border-default)] bg-white text-slate-900 shadow-lg p-4"
    >
      <div className="font-semibold">Sign in to make changes</div>
      <p className="mt-1 text-sm">
        You can look around, but approving commands and changing policy need a sign-in. Run <code>airg login</code> in
        a terminal and open the link it prints, or paste the link here.
      </p>
      <div className="mt-3 flex gap-2">
        <input
          type="password"
          autoComplete="off"
          aria-label="Sign-in link or token"
          value={value}
          onChange={(event) => setValue(event.target.value)}
          className="flex-1 rounded border border-slate-300 px-2 py-1 text-sm"
        />
        <button type="submit" disabled={!value.trim()} className="rounded bg-slate-900 px-3 py-1 text-sm text-white disabled:opacity-50">
          Sign in
        </button>
      </div>
      {error && <div className="mt-2 text-sm text-red-700">{error}</div>}
    </form>
  )
}
