import { useEffect, useState, type ReactNode } from 'react'
import { api } from './api'

/** 접속 비밀번호 확인 후에만 본 화면을 띄운다. 세션 만료(401) 시 로그인 화면으로 복귀. */
export default function AuthGate({ children }: { children: ReactNode }) {
  const [state, setState] = useState<'checking' | 'login' | 'ok' | 'offline'>('checking')
  const [pw, setPw] = useState('')
  const [remember, setRemember] = useState(true)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)

  const check = () => api.authStatus()
    .then((s) => setState(!s.required || s.authenticated ? 'ok' : 'login'))
    .catch(() => setState('offline'))

  useEffect(() => {
    check()
    const onLogout = () => setState('login')
    window.addEventListener('fieldgis:logout', onLogout)
    return () => window.removeEventListener('fieldgis:logout', onLogout)
  }, [])

  if (state === 'ok') return <>{children}</>
  if (state === 'checking') return <div className="login-wrap"><div className="spinner" /></div>
  if (state === 'offline') return (
    <div className="login-wrap"><div className="login-box">
      <h2>서버에 연결할 수 없습니다</h2>
      <p className="hint">인터넷 연결 또는 서버 실행 상태를 확인하십시오.</p>
      <button className="primary block" onClick={() => { setState('checking'); check() }}>다시 시도</button>
    </div></div>
  )
  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true); setErr('')
    try { await api.login(pw, remember); setPw(''); setState('ok') } catch (x) { setErr((x as Error).message) } finally { setBusy(false) }
  }
  return (
    <div className="login-wrap">
      <form className="login-box form" onSubmit={submit}>
        <img src="/icon.svg" width={56} height={56} alt="" />
        <h2>현장조사 GIS</h2>
        <label>접속 비밀번호
          <input type="password" autoFocus autoComplete="current-password" value={pw} onChange={(e) => setPw(e.target.value)} required />
        </label>
        <label className="check"><input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} /> 이 기기에서 로그인 유지</label>
        {err && <p className="warn">{err}</p>}
        <button className="primary block" disabled={busy}>{busy ? '확인 중…' : '로그인'}</button>
      </form>
    </div>
  )
}
