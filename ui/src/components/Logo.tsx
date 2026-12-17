// Le logo Clic & Frag : une souris gamer vue de dessus, sa molette dans le vert de la marque, dans un réticule.
// SVG en ligne (pas de fichier image), couleurs tirées des variables CSS pour suivre le thème.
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

/** Logo + logotype "CLIC & FRAG" ; l'esperluette porte l'accent. */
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
