import { formatInt } from '../lib/format'
import type { LowStockLine } from '../lib/types'

export function LowStockTable({ lines }: { lines: LowStockLine[] }) {
  return (
    <table className="table">
      <thead>
        <tr>
          <th>Produit</th>
          <th>Entrepôt</th>
          <th className="num">Quantité</th>
        </tr>
      </thead>
      <tbody>
        {lines.map((l) => (
          <tr key={`${l.product_id}-${l.warehouse_id}`}>
            <td>{l.product_name ?? `Produit ${l.product_id}`}</td>
            <td>{l.warehouse ?? `#${l.warehouse_id}`}</td>
            <td className={`num ${l.quantity === 0 ? 'text-critical' : ''}`}>{formatInt(l.quantity)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}
