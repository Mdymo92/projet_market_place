// L'image d'une carte produit : le catalogue n'a pas de photos, donc chaque souris est dessinée à partir de ses specs,
// vue de dessus, éclairée de la teinte de sa marque. Les souris sans fil ont des ondes radio, les filaires un câble.
import { useId } from 'react'

interface MouseVisualProps {
  hue: number
  wireless: boolean | null
  dimmed?: boolean
}

export function MouseVisual({ hue, wireless, dimmed }: MouseVisualProps) {
  const id = useId().replace(/:/g, '')
  const glow = `hsl(${hue} 95% 60%)`
  return (
    <svg className={`mouse-visual ${dimmed ? 'mouse-dimmed' : ''}`} viewBox="0 0 160 120" role="img" aria-hidden="true" focusable="false">
      <defs>
        <radialGradient id={`halo-${id}`} cx="50%" cy="55%" r="55%">
          <stop offset="0%" stopColor={glow} stopOpacity="0.45" />
          <stop offset="100%" stopColor={glow} stopOpacity="0" />
        </radialGradient>
        <linearGradient id={`shell-${id}`} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" className="mouse-shell-a" />
          <stop offset="100%" className="mouse-shell-b" />
        </linearGradient>
      </defs>
      <ellipse cx="80" cy="66" rx="70" ry="52" fill={`url(#halo-${id})`} />
      {wireless === false && <path className="mouse-cable" d="M80 22 C80 10 98 8 104 2" />}
      {wireless === true && (
        <g className="mouse-waves" stroke={glow}>
          <path d="M104 22 a10 10 0 0 1 10 10" />
          <path d="M106 14 a18 18 0 0 1 16 16" />
        </g>
      )}
      <path className="mouse-body" fill={`url(#shell-${id})`} d="M80 22c-17 0-27 12-27 30v22c0 18 11 30 27 30s27-12 27-30V52c0-18-10-30-27-30Z" />
      <path className="mouse-line" d="M80 22v28M53 50h54" />
      <rect x="77" y="31" width="6" height="12" rx="3" fill={glow} />
      <path d="M58 92 q22 12 44 0" stroke={glow} strokeWidth="2.5" fill="none" strokeLinecap="round" opacity="0.9" />
    </svg>
  )
}
