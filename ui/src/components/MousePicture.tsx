// The picture of a product: its real photo when the catalog seed has one (lib/photos.ts), otherwise, or if the
// file fails to load, the mouse drawn from its specs (MouseVisual).
import { useState } from 'react'
import { photoUrl } from '../lib/photos'
import { MouseVisual } from './MouseVisual'

interface MousePictureProps {
  productId: number
  name?: string | null
  hue: number
  wireless: boolean | null
  dimmed?: boolean
}

export function MousePicture({ productId, name, hue, wireless, dimmed }: MousePictureProps) {
  const url = photoUrl(productId)
  const [failed, setFailed] = useState<string | null>(null)
  if (!url || failed === url) return <MouseVisual hue={hue} wireless={wireless} dimmed={dimmed} />
  return (
    <span className={`mouse-photo ${dimmed ? 'mouse-dimmed' : ''}`}>
      <img src={url} alt={name ? `Photo de la souris ${name}` : ''} loading="lazy" decoding="async" onError={() => setFailed(url)} />
    </span>
  )
}
