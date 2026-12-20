import { useState, type FormEvent } from 'react'
import { send } from './api'

export function Login({ onDone }: { onDone: () => void }) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState('')

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setFailed('')
    try {
      await send('POST', '/login', { username, password })
      onDone()
    } catch (e) {
      setFailed((e as Error).message)
      setPassword('')
    }
    setBusy(false)
  }

  return (
    <main className="mx-auto grid min-h-dvh max-w-sm content-center px-4 py-6">
      <form onSubmit={submit} className="grid gap-4 rounded-lg border border-line bg-panel p-6">
        <h1 className="text-lg font-bold">신선식품 리뷰 검토</h1>
        <label className="grid gap-1 text-sm text-muted">
          아이디
          <input
            className="control text-base text-ink"
            autoComplete="username"
            autoFocus
            required
            maxLength={50}
            value={username}
            onChange={(e) => setUsername(e.target.value)}
          />
        </label>
        <label className="grid gap-1 text-sm text-muted">
          비밀번호
          <input
            className="control text-base text-ink"
            type="password"
            autoComplete="current-password"
            required
            maxLength={200}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        {failed && (
          <p role="alert" className="rounded-md bg-danger-soft p-3 text-danger">
            {failed}
          </p>
        )}
        <button className="primary" disabled={busy}>
          {busy ? '확인하는 중' : '로그인'}
        </button>
        <p className="text-sm text-muted">계정은 관리자가 만들어 드려요.</p>
      </form>
    </main>
  )
}
