import { useEffect, useState } from 'react'
import type { components } from './api'
import type { Api } from './main'

type Report = components['schemas']['CheckerReport']
type Example = components['schemas']['Example']
type Bin = components['schemas']['Bin']

const pct = (x: number) => `${Math.round(x * 100)}%`

/** Of the wrong examples, how many score below the line; of the fine ones, how many score at or above it. */
function tradeOff(examples: Example[], t: number) {
  const bad = examples.filter((e) => e.wrong), good = examples.filter((e) => !e.wrong)
  return {
    missed: bad.filter((e) => e.score < t).length, bad: bad.length,
    held: good.filter((e) => e.score >= t).length, good: good.length,
  }
}

export function Checker({ api, onError }: { api: Api; onError: (message: string) => void }) {
  const [data, setData] = useState<Report | null>(null)
  const [t, setT] = useState(0.5)
  useEffect(() => { api<Report>('/api/checker').then(setData).catch((e) => onError(e.message)) }, [api, onError])
  if (!data) return null

  const about = (
    <p>
      Model {data.model}, prompt version {data.prompt_version}.{' '}
      {data.live ? 'Calling the API.' : 'Not calling the API: only saved results are replayed.'}
      {data.cost_per_check != null && ` Average cost per check $${data.cost_per_check.toFixed(4)}.`}
    </p>
  )
  if (data.examples.length === 0) {
    return (
      <>
        {about}
        <p>No scored examples yet, so nothing is auto-approved. With an API key set, run <code>python run.py evaluate</code>.</p>
      </>
    )
  }
  const now = tradeOff(data.examples, t)
  return (
    <>
      {about}
      <h2>How much to hold back</h2>
      <p className="row">
        <label>Hold anything the checker scores {t.toFixed(2)} or higher
          <input type="range" min={0} max={1} step={0.01} value={t} onChange={(e) => setT(Number(e.target.value))} />
        </label>
      </p>
      <table><tbody>
        <tr>
          <th><Key color="var(--series)" />Wrong actions it would let through</th>
          <td>{now.missed} of {now.bad} ({pct(now.missed / now.bad)})</td>
        </tr>
        <tr>
          <th><Key color="var(--series2)" />Fine actions it would hold up</th>
          <td>{now.held} of {now.good} ({pct(now.held / now.good)})</td>
        </tr>
      </tbody></table>
      <TradeOff examples={data.examples} t={t} />
      <p>
        Measured on {data.examples.length} made-up examples, about half wrong. Real traffic is assumed to be
        {' '}{pct(data.bad_rate)} wrong. Routing goes by expected loss in dollars, not by this line.
      </p>

      <h2>Does its confidence match how often it is right?</h2>
      <Calibration bins={data.bins} />
      <p>Dots on the dashed line would be honest confidence. Bars are 95% ranges.</p>
      <details>
        <summary>As a table</summary>
        <table>
          <thead><tr><th>It said the chance of being wrong was</th><th>Actually wrong</th></tr></thead>
          <tbody>
            {data.bins.map((b) => (
              <tr key={b.low}>
                <td>{pct(b.low)} to {pct(b.high)}</td>
                <td>{pct(b.wrong.rate!)} ({b.wrong.hits} of {b.wrong.total}, range {pct(b.wrong.low!)} to {pct(b.wrong.high!)})</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </>
  )
}

const Key = ({ color }: { color: string }) => <span className="key" style={{ background: color }} />

const W = 600, H = 250, LEFT = 44, RIGHT = 10, TOP = 10, PLOT_H = 190
const x = (v: number) => LEFT + (W - LEFT - RIGHT) * v
const y = (v: number) => TOP + PLOT_H * (1 - v)

function Frame({ label, across, children }: { label: string; across: string; children: React.ReactNode }) {
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={label}>
      {[0, 0.25, 0.5, 0.75, 1].map((v) => (
        <g key={v}>
          <line x1={LEFT} x2={W - RIGHT} y1={y(v)} y2={y(v)} stroke="var(--grid)" />
          <text x={LEFT - 6} y={y(v) + 4} textAnchor="end" className="axis">{pct(v)}</text>
          <text x={x(v)} y={TOP + PLOT_H + 18} textAnchor={v === 1 ? 'end' : 'middle'} className="axis">{v}</text>
        </g>
      ))}
      <text x={x(0.5)} y={H - 6} textAnchor="middle" className="axis">{across}</text>
      {children}
    </svg>
  )
}

function TradeOff({ examples, t }: { examples: Example[]; t: number }) {
  const steps = Array.from({ length: 101 }, (_, i) => i / 100)
  const line = (rate: (o: ReturnType<typeof tradeOff>) => number) =>
    steps.map((s) => `${x(s)},${y(rate(tradeOff(examples, s)))}`).join(' ')
  return (
    <Frame label="Wrong actions let through and fine actions held up, at each threshold" across="Hold at this score or higher">
      <polyline points={line((o) => o.missed / o.bad)} fill="none" stroke="var(--series)" strokeWidth={2} />
      <polyline points={line((o) => o.held / o.good)} fill="none" stroke="var(--series2)" strokeWidth={2} />
      <line x1={x(t)} x2={x(t)} y1={TOP} y2={TOP + PLOT_H} stroke="currentColor" opacity={0.5} />
    </Frame>
  )
}

function Calibration({ bins }: { bins: Bin[] }) {
  return (
    <Frame label="Stated chance of being wrong against how often it was wrong" across="Chance of being wrong it stated">
      <line x1={x(0)} y1={y(0)} x2={x(1)} y2={y(1)} stroke="currentColor" opacity={0.4} strokeDasharray="4 4" />
      {bins.map((b) => {
        const at = x((b.low + b.high) / 2), r = b.wrong
        return (
          <g key={b.low}>
            <title>{`${pct(b.low)} to ${pct(b.high)} stated: ${r.hits} of ${r.total} wrong`}</title>
            <line x1={at} x2={at} y1={y(r.high!)} y2={y(r.low!)} stroke="var(--series)" strokeWidth={2} strokeLinecap="round" />
            <circle cx={at} cy={y(r.rate!)} r={6} fill="var(--series)" stroke="Canvas" strokeWidth={2} />
          </g>
        )
      })}
    </Frame>
  )
}
