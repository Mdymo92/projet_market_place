import { useState } from 'react'

export interface Series {
  name: string
  className: string // series-1, series-2, series-3 (couleurs dans styles.css)
  values: (number | null)[] // null = pas de donnée : la ligne est coupée là
}

interface LineChartProps {
  labels: string[] // un par point (axe x, affiché dans l'infobulle)
  series: Series[]
  height?: number
  ariaLabel: string
  format?: (value: number) => string // valeurs dans l'infobulle et sur l'axe y
  threshold?: { value: number; label: string } // ligne pointillée, par exemple un objectif
}

const W = 640
const PAD = { top: 12, right: 80, bottom: 22, left: 8 }

/** Suites de points connus consécutifs : un trou (null) coupe la ligne au lieu de la faire tomber à zéro. */
function segments(values: (number | null)[]): { i: number; v: number }[][] {
  const out: { i: number; v: number }[][] = []
  let run: { i: number; v: number }[] = []
  values.forEach((v, i) => {
    if (v == null) {
      if (run.length) out.push(run)
      run = []
    } else run.push({ i, v })
  })
  if (run.length) out.push(run)
  return out
}

function lastKnown(values: (number | null)[]): number {
  for (let i = values.length - 1; i >= 0; i--) if (values[i] != null) return values[i] as number
  return 0
}

/** Lignes sur un même axe y, légende + étiquettes directes au bout des lignes, infobulle en réticule. */
export function LineChart({ labels, series, height = 180, ariaLabel, format = String, threshold }: LineChartProps) {
  const [hover, setHover] = useState<number | null>(null)
  const n = labels.length
  const known = series.flatMap((s) => s.values.filter((v): v is number => v != null))
  const max = Math.max(1, ...known, threshold ? threshold.value * 1.1 : 0)
  const innerW = W - PAD.left - PAD.right
  const innerH = height - PAD.top - PAD.bottom
  const x = (i: number) => PAD.left + (n <= 1 ? innerW : (i / (n - 1)) * innerW)
  const y = (v: number) => PAD.top + innerH - (v / max) * innerH

  // étiquettes directes au bout des lignes, écartées quand deux valeurs finales sont proches
  const labelY = new Map<string, number>()
  const ends = series.map((s) => ({ name: s.name, y: y(lastKnown(s.values)) + 4 })).sort((a, b) => a.y - b.y)
  ends.forEach((end, i) => labelY.set(end.name, i > 0 ? Math.max(end.y, (labelY.get(ends[i - 1].name) ?? 0) + 13) : end.y))

  const onMove = (event: React.MouseEvent<SVGSVGElement>) => {
    const rect = event.currentTarget.getBoundingClientRect()
    const px = ((event.clientX - rect.left) / rect.width) * W
    const i = Math.round(((px - PAD.left) / innerW) * (n - 1))
    setHover(Math.max(0, Math.min(n - 1, i)))
  }

  return (
    <div className="chart">
      <ul className="legend">
        {series.map((s) => (
          <li key={s.name}>
            <span className={`swatch ${s.className}`} /> {s.name}
          </li>
        ))}
      </ul>
      <svg viewBox={`0 0 ${W} ${height}`} role="img" aria-label={ariaLabel} onMouseMove={onMove} onMouseLeave={() => setHover(null)}>
        <line className="axis" x1={PAD.left} x2={PAD.left + innerW} y1={PAD.top + innerH} y2={PAD.top + innerH} />
        {format !== String && (
          <text className="tick" x={PAD.left} y={PAD.top - 2}>
            {format(max)}
          </text>
        )}
        {threshold && (
          <g className="threshold">
            <line x1={PAD.left} x2={PAD.left + innerW} y1={y(threshold.value)} y2={y(threshold.value)} />
            <text x={PAD.left + innerW} y={y(threshold.value) - 4} textAnchor="end">
              {threshold.label}
            </text>
          </g>
        )}
        {[0, Math.floor((n - 1) / 2), n - 1]
          .filter((i, k, all) => i >= 0 && all.indexOf(i) === k)
          .map((i) => (
            <text key={i} className="tick" x={x(i)} y={height - 6} textAnchor={i === 0 ? 'start' : i === n - 1 ? 'end' : 'middle'}>
              {labels[i]}
            </text>
          ))}
        {hover !== null && <line className="crosshair" x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={PAD.top + innerH} />}
        {series.map((s) => (
          <g key={s.name} className={s.className}>
            {segments(s.values).map((run) =>
              run.length === 1 ? (
                <circle key={run[0].i} className="dot" cx={x(run[0].i)} cy={y(run[0].v)} r={2} />
              ) : (
                <polyline key={run[0].i} className="line" points={run.map((p) => `${x(p.i)},${y(p.v)}`).join(' ')} />
              ),
            )}
            {n > 0 && (
              <text className="direct-label" x={x(n - 1) + 6} y={labelY.get(s.name)}>
                {s.name}
              </text>
            )}
            {hover !== null && s.values[hover] != null && <circle className="dot" cx={x(hover)} cy={y(s.values[hover] as number)} r={4} />}
          </g>
        ))}
      </svg>
      {hover !== null && (
        <div className="tooltip" style={{ left: `${(x(hover) / W) * 100}%` }}>
          <strong>{labels[hover]}</strong>
          {series.map((s) => (
            <div key={s.name}>
              <span className={`swatch ${s.className}`} /> {s.name} : {s.values[hover] == null ? '–' : format(s.values[hover] as number)}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
