// The Clic & Frag mark: a gaming mouse seen from above, its wheel in the brand green, inside a crosshair.
// Inline SVG (no image file), colors from the CSS variables so it follows the theme.
export function LogoMark({ size = 28 }: { size?: number }) {
  return (
    <svg className="logo-mark" width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <path className="logo-cross" d="M16 1v5M16 26v5M1 16h5M26 16h5" />
      <path className="logo-body" d="M16 7c-4.4 0-7 3-7 7.5v3.5c0 4.5 2.8 7 7 7s7-2.5 7-7v-3.5C23 10 20.4 7 16 7Z" />
      <path className="logo-split" d="M16 7v7.5M9 14.5h14" />
      <rect className="logo-wheel" x="14.6" y="9.4" width="2.8" height="4.2" rx="1.4" />
    </svg>
  )
}

/** Mark + wordmark "CLIC & FRAG"; the ampersand carries the accent. */
export function Logo({ size = 28 }: { size?: number }) {
  return (
    <span className="logo">
      <LogoMark size={size} />
      <span className="logo-word">
        Clic <span className="logo-amp">&amp;</span> Frag
      </span>
    </span>
  )
}
