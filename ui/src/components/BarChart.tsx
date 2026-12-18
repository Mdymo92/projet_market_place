import { useState } from 'react'

export interface Bar {
  key: string
  label: string // étiquette d'axe
  value: number
  tooltip: string
}

interface BarChartProps {
  bars: Bar[]
  height?: number
  /** afficher une étiquette d'axe toutes les n barres */
  labelEvery?: number
  ariaLabel: string
}

const W = 640
const PAD = { top: 12, right: 8, bottom: 22, left: 8 }

/** Barres verticales à une seule série (une couleur, le titre nomme la série), infobulle au survol par barre. */
export function BarChart({ bars, height = 180, labelEvery = 1, ariaLabel }: BarChartProps) {
  const [hover, setHover] = useState<number | null>(null)
  const max = Math.max(1, ...bars.map((b) => b.value))
  const innerW = W - PAD.left - PAD.right
  const innerH = height - PAD.top - PAD.bottom
  const slot = innerW / Math.max(1, bars.length)
  const barW = Math.max(2, Math.min(28, slot - 2)) // 2px d'écart entre les barres
  const active = hover === null ? null : bars[hover]

  return (
    <div className="chart">
      <svg viewBox={`0 0 ${W} ${height}`} role="img" aria-label={ariaLabel} onMouseLeave={() => setHover(null)}>
        <line className="axis" x1={PAD.left} x2={W - PAD.right} y1={PAD.top + innerH} y2={PAD.top + innerH} />
        {bars.map((bar, i) => {
          const h = (bar.value / max) * innerH
          const x = PAD.left + i * slot + (slot - barW) / 2
          const y = PAD.top + innerH - h
          const r = Math.min(4, barW / 2, h)
          return (
            <g key={bar.key} onMouseEnter={() => setHover(i)}>
              {/* zone de survol : toute la colonne, plus grande que la barre */}
              <rect x={PAD.left + i * slot} y={PAD.top} width={slot} height={innerH} fill="transparent" />
              {h > 0 && (
                <path
                  className={hover === i ? 'bar bar-active' : 'bar'}
                  d={`M${x},${y + h} V${y + r} Q${x},${y} ${x + r},${y} H${x + barW - r} Q${x + barW},${y} ${x + barW},${y + r} V${y + h} Z`}
                />
              )}
              {i % labelEvery === 0 && (
                <text className="tick" x={x + barW / 2} y={height - 6} textAnchor="middle">
                  {bar.label}
                </text>
              )}
            </g>
          )
        })}
      </svg>
      {active && (
        <div className="tooltip" style={{ left: `${((PAD.left + (hover ?? 0) * slot + slot / 2) / W) * 100}%` }}>
          {active.tooltip}
        </div>
      )}
    </div>
  )
}
