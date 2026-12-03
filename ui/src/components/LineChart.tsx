import { useState } from 'react'

export interface Series {
  name: string
  className: string // series-1, series-2 (colors in styles.css)
  values: number[]
}

interface LineChartProps {
  labels: string[] // one per point (x axis, shown in the tooltip)
  series: Series[]
  height?: number
  ariaLabel: string
}

const W = 640
const PAD = { top: 12, right: 80, bottom: 22, left: 8 }

/** Lines on one shared y axis, legend + direct labels at the line ends, crosshair tooltip. */
export function LineChart({ labels, series, height = 180, ariaLabel }: LineChartProps) {
  const [hover, setHover] = useState<number | null>(null)
  const n = labels.length
  const max = Math.max(1, ...series.flatMap((s) => s.values))
  const innerW = W - PAD.left - PAD.right
  const innerH = height - PAD.top - PAD.bottom
  const x = (i: number) => PAD.left + (n <= 1 ? innerW : (i / (n - 1)) * innerW)
  const y = (v: number) => PAD.top + innerH - (v / max) * innerH

  // direct labels at the line ends, pushed apart when two end values are close
  const labelY = new Map<string, number>()
  const ends = series.map((s) => ({ name: s.name, y: y(s.values[n - 1] ?? 0) + 4 })).sort((a, b) => a.y - b.y)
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
            <polyline className="line" points={s.values.map((v, i) => `${x(i)},${y(v)}`).join(' ')} />
            {n > 0 && (
              <text className="direct-label" x={x(n - 1) + 6} y={labelY.get(s.name)}>
                {s.name}
              </text>
            )}
            {hover !== null && <circle className="dot" cx={x(hover)} cy={y(s.values[hover] ?? 0)} r={4} />}
          </g>
        ))}
      </svg>
      {hover !== null && (
        <div className="tooltip" style={{ left: `${(x(hover) / W) * 100}%` }}>
          <strong>{labels[hover]}</strong>
          {series.map((s) => (
            <div key={s.name}>
              <span className={`swatch ${s.className}`} /> {s.name} : {s.values[hover]}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
