import { useCallback, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import type { components } from './api'
import { Checker } from './checker'
import { Scores } from './scores'

type Proposal = components['schemas']['Proposal']
type Feedback = components['schemas']['Feedback']
type Item = { item_id: string; name: string; price: number; options?: Record<string, string> }
export type Api = <T>(path: string, body?: object) => Promise<T>

// Everything from agents and customers is rendered as text. React escapes it; never use raw HTML here.
const TABS = ['Review', 'Needs a check', 'History', 'My scores', 'Checker'] as const
const RULE = "Reject if anything is wrong, including a recorded reason that doesn't match the customer's message."
const TEST_NOTICE = 'Some items are planted tests with a known answer. You find out which only after deciding. ' +
  'Results are used to judge how much review actions need, not to rank people.'

function App() {
  const [token, setToken] = useState(() => sessionStorage.getItem('token') ?? '')
  const [tab, setTab] = useState<(typeof TABS)[number]>('Review')
  const [error, setError] = useState('')

  const signOut = () => { sessionStorage.removeItem('token'); setToken('') }

  const api: Api = useCallback(async (path, body) => {
    const res = await fetch(path, {
      method: body ? 'POST' : 'GET',
      headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
      body: body && JSON.stringify(body),
    })
    if (res.status === 401) { signOut(); throw new Error('That token was refused') }
    if (!res.ok) throw new Error((await res.json()).detail ?? res.statusText)
    return res.json()
  }, [token])

  if (!token) {
    return (
      <form className="row" onSubmit={(e) => {
        e.preventDefault()
        const value = String(new FormData(e.currentTarget).get('token')).trim()
        sessionStorage.setItem('token', value)
        setError('')
        setToken(value)
      }}>
        <p>{TEST_NOTICE}</p>
        <label>Reviewer token<input name="token" type="password" required /></label>
        <button>Sign in</button>
        {error && <p role="alert">{error}</p>}
      </form>
    )
  }

  const shared = { api, onError: setError }
  return (
    <>
      <h1>SecondLook</h1>
      <nav className="row">
        {TABS.map((name) => (
          <button key={name} aria-pressed={tab === name}
                  onClick={() => { setError(''); setTab(name) }}>{name}</button>
        ))}
        <button onClick={signOut}>Sign out</button>
      </nav>
      {error && <p role="alert">{error}</p>}
      {tab === 'Review' && <Review {...shared} />}
      {tab === 'Needs a check' && <List key={tab} query="?status=outcome_unknown" {...shared} />}
      {tab === 'History' && <List key={tab} query="" {...shared} />}
      {tab === 'My scores' && <Scores {...shared} />}
      {tab === 'Checker' && <Checker {...shared} />}
    </>
  )
}

type Shared = { api: Api; onError: (message: string) => void }

/** One item at a time: the server picks it and times the decision. */
function Review({ api, onError }: Shared) {
  const [item, setItem] = useState<Proposal | null>(null)
  const [feedback, setFeedback] = useState<Feedback | null>(null)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [budget, setBudget] = useState<components['schemas']['Budget'] | null>(null)
  useEffect(() => {
    api<components['schemas']['Budget']>('/api/review/budget').then(setBudget).catch(() => {})
  }, [api, item])

  const load = useCallback(
    () => api<Proposal | null>('/api/review/next').then(setItem).catch((e) => onError(e.message)),
    [api, onError])

  useEffect(() => {
    if (item || feedback) return
    load()
    const timer = setInterval(load, 3000)
    return () => clearInterval(timer)
  }, [item, feedback, load])

  const decide = async (verdict: string, reason: string) => {
    if (!item) return
    setBusy(true)
    onError('')
    try {
      const done = await api<components['schemas']['Decided']>(
        `/api/proposals/${item.id}/decision`, { verdict, reason })
      setFeedback(done.feedback)
      setNotice(done.needs_second ? 'Approved. It now needs a second person before it runs.' : '')
    } catch (e) {
      onError((e as Error).message)
    }
    setItem(null)
    setBusy(false)
  }

  if (feedback) {
    return (
      <article role="status">
        <h2>That was a planted test. {feedback.correct ? 'You got it right.' : 'You missed it.'}</h2>
        <p>{feedback.explanation} The right answer was to {feedback.expected} it. Nothing was executed.</p>
        <button autoFocus onClick={() => setFeedback(null)}>Next item</button>
      </article>
    )
  }
  const spent = budget && budget.used >= budget.limit
  if (!item) return (
    <>
      {notice && <p role="status">{notice}</p>}
      <p>{spent ? `You have decided ${budget.used} items this session, which is the limit. Waiting items stay waiting.`
        : 'Nothing waiting.'}</p>
    </>
  )
  return (
    <>
      {notice && <p role="status">{notice}</p>}
      <p>{RULE}</p>
      <Card key={item.id} p={item}><Verdict busy={busy} decide={decide} /></Card>
    </>
  )
}

function Verdict({ busy, decide }: { busy: boolean; decide: (verdict: string, reason: string) => void }) {
  const [reason, setReason] = useState('')
  const [ready, setReady] = useState(false)
  // So a double click on the last item can't decide this one.
  useEffect(() => { const t = setTimeout(() => setReady(true), 700); return () => clearTimeout(t) }, [])
  return (
    <div className="row">
      <label>Your reason<input value={reason} onChange={(e) => setReason(e.target.value)} /></label>
      <button disabled={!ready || busy} onClick={() => decide('approve', reason)}>Approve</button>
      <button disabled={!ready || busy} onClick={() => decide('reject', reason)}>Reject</button>
    </div>
  )
}

function List({ query, api, onError }: Shared & { query: string }) {
  const [rows, setRows] = useState<Proposal[] | null>(null)
  const load = useCallback(
    () => api<Proposal[]>(`/api/proposals${query}`).then(setRows).catch((e) => onError(e.message)),
    [api, onError, query])

  useEffect(() => {
    load()
    const timer = setInterval(load, 3000)
    return () => clearInterval(timer)
  }, [load])

  if (!rows) return null
  if (rows.length === 0) return <p>Nothing here.</p>
  return rows.map((p) => (
    <Card key={p.id} p={p}>
      {p.status === 'outcome_unknown' && (
        <Resolve send={async (outcome, reason) => {
          await api(`/api/proposals/${p.id}/resolve`, { outcome, reason }).catch((e) => onError(e.message))
          load()
        }} />
      )}
    </Card>
  ))
}

function Resolve({ send }: { send: (outcome: string, reason: string) => void }) {
  const [reason, setReason] = useState('')
  return (
    <div className="row">
      <label>What you checked<input value={reason} onChange={(e) => setReason(e.target.value)} /></label>
      <button disabled={!reason} onClick={() => send('succeeded', reason)}>It happened</button>
      <button disabled={!reason} onClick={() => send('failed', reason)}>It did not</button>
    </div>
  )
}

function Card({ p, children }: { p: Proposal; children?: React.ReactNode }) {
  const items = p.facts?.items as Item[] | undefined
  const selected = (p.args.item_ids ?? []) as string[]
  const zip = (p.facts?.address as { zip?: string } | undefined)?.zip

  return (
    <article>
      <h2>{p.tool}</h2>
      <p>Status: <strong>{p.status}</strong>{p.note && ` (${p.note})`}</p>
      {p.route && <p>Routing: {p.route}</p>}

      {p.case && <><h3>Customer message ({p.case.case_id}, {p.case.customer_name})</h3>
      <blockquote>{p.case.message}</blockquote></>}

      <h3>The agent says</h3>
      <blockquote>{p.reason}</blockquote>

      <h3>It wants to call</h3>
      <table><tbody>
        {Object.entries(p.args).map(([k, v]) => <tr key={k}><th>{k}</th><td>{JSON.stringify(v)}</td></tr>)}
      </tbody></table>

      {p.facts && (
        <>
          <h3>Order when this was proposed</h3>
          <p>
            {String(p.facts.order_id)} · {String(p.facts.status)} · account {String(p.facts.user_id)}
            {zip && ` · ships to zip ${zip}`}
          </p>
          {items && (
            <table>
              <thead><tr><th>Item</th><th>Options</th><th>Price</th>{selected.length > 0 && <th>In this action</th>}</tr></thead>
              <tbody>
                {items.map((i, n) => (
                  <tr key={n} className={selected.includes(i.item_id) ? 'selected' : ''}>
                    <td>{i.name}<br /><small>{i.item_id}</small></td>
                    <td>{Object.values(i.options ?? {}).join(', ')}</td>
                    <td>${i.price.toFixed(2)}</td>
                    {selected.length > 0 && <td>{selected.includes(i.item_id) ? 'yes' : ''}</td>}
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <details><summary>Full record</summary><pre>{JSON.stringify(p.facts, null, 2)}</pre></details>
        </>
      )}
      {children}
    </article>
  )
}

createRoot(document.getElementById('root')!).render(<App />)
