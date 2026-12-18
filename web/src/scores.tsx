import { useEffect, useState } from 'react'
import type { components } from './api'
import type { Api } from './main'

type Data = components['schemas']['Scores']
type Rate = components['schemas']['Rate']
type Summary = components['schemas']['Summary']
type Bucket = components['schemas']['Bucket']

const pct = (x: number) => `${Math.round(x * 100)}%`
const describe = (r: Rate) =>
  r.rate == null ? 'no data yet' : `${pct(r.rate)} (${r.hits} of ${r.total}, range ${pct(r.low!)} to ${pct(r.high!)})`

export function Scores({ api, onError }: { api: Api; onError: (message: string) => void }) {
  const [data, setData] = useState<Data | null>(null)
  useEffect(() => { api<Data>('/api/scores').then(setData).catch((e) => onError(e.message)) }, [api, onError])
  if (!data) return null

  const rows: [string, (s: Summary) => string][] = [
    ['Items decided', (s) => String(s.decided)],
    ['Planted mistakes caught', (s) => describe(s.catch)],
    ['Planted correct actions rejected', (s) => describe(s.wrong_reject)],
    ['Balanced score (50% is a coin toss)', (s) => (s.balanced == null ? 'no data yet' : pct(s.balanced))],
    ['Median time per item', (s) => (s.median_seconds == null ? 'no data yet' : `${s.median_seconds.toFixed(0)} s`)],
  ]
  return (
    <>
      <table>
        <thead><tr><th>Measure</th><th>You</th><th>Team total</th></tr></thead>
        <tbody>
          {rows.map(([name, value]) => <tr key={name}><th>{name}</th><td>{value(data.mine)}</td><td>{value(data.team)}</td></tr>)}
        </tbody>
      </table>

      <h2>Your catch rate as a session goes on</h2>
      {data.by_position.length === 0 ? <p>No decisions yet.</p> : (
        <>
          <Chart buckets={data.by_position} />
          <p>Dots are your catch rate; bars are 95% ranges. Wide, overlapping bars show no trend.</p>
          <details>
            <summary>As a table</summary>
            <table>
              <thead><tr><th>Items in session</th><th>Mistakes caught</th></tr></thead>
              <tbody>
                {data.by_position.map((b) => <tr key={b.first}><td>{b.first} to {b.last}</td><td>{describe(b.catch)}</td></tr>)}
              </tbody>
            </table>
          </details>
        </>
      )}
    </>
  )
}

const W = 600, H = 260, LEFT = 44, TOP = 10, PLOT_H = 200

function Chart({ buckets }: { buckets: Bucket[] }) {
  const slot = (W - LEFT) / Math.max(buckets.length, 4)
  const y = (rate: number) => TOP + PLOT_H * (1 - rate)
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="Catch rate by position in the session">
      {[0, 0.25, 0.5, 0.75, 1].map((t) => (
        <g key={t}>
          <line x1={LEFT} x2={W} y1={y(t)} y2={y(t)} stroke="var(--grid)" />
          <text x={LEFT - 6} y={y(t) + 4} textAnchor="end" className="axis">{pct(t)}</text>
        </g>
      ))}
      {buckets.map((b, i) => {
        const x = LEFT + slot * (i + 0.5), r = b.catch
        return (
          <g key={b.first}>
            <title>{`Items ${b.first} to ${b.last}: ${describe(r)}`}</title>
            <rect x={x - slot / 2} y={TOP} width={slot} height={PLOT_H} fill="transparent" />
            {r.rate != null && (
              <>
                <line x1={x} x2={x} y1={y(r.high!)} y2={y(r.low!)} stroke="var(--series)" strokeWidth={2} strokeLinecap="round" />
                <circle cx={x} cy={y(r.rate)} r={6} fill="var(--series)" stroke="Canvas" strokeWidth={2} />
              </>
            )}
            <text x={x} y={TOP + PLOT_H + 18} textAnchor="middle" className="axis">{b.first} to {b.last}</text>
            <text x={x} y={TOP + PLOT_H + 34} textAnchor="middle" className="axis">{r.total} {r.total === 1 ? 'mistake' : 'mistakes'}</text>
          </g>
        )
      })}
    </svg>
  )
}
