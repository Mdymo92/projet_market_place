// Aides d'affichage. Les montants arrivent en centimes entiers ; les heures sont affichées en heure française (Europe/Paris).
export const TZ = 'Europe/Paris'

const euros = new Intl.NumberFormat('fr-FR', { style: 'currency', currency: 'EUR' })
const integer = new Intl.NumberFormat('fr-FR')
const percent = new Intl.NumberFormat('fr-FR', { style: 'percent', maximumFractionDigits: 1 })

export function formatCents(cents: number | null | undefined): string {
  if (cents == null) return '–'
  // centimes entiers -> euros seulement à l'affichage, jamais stocké en flottant
  return euros.format(cents / 100)
}

export function formatInt(value: number | null | undefined): string {
  return value == null ? '–' : integer.format(value)
}

/** Un poids en grammes avec une virgule décimale : 121.6 -> "121,6 g". */
export function formatGrams(grams: number | null | undefined): string {
  return grams == null ? '–' : `${new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 1 }).format(grams)} g`
}

export function formatRate(rate: number | null | undefined): string {
  return rate == null ? '–' : percent.format(rate)
}

/** Une date envoyée sans son décalage ("2026-12-15T10:05:00", MongoDB) est en UTC, pas à l'heure du navigateur. */
export function parseIso(iso: string): Date {
  return new Date(/T[\d:.]+$/.test(iso) ? `${iso}Z` : iso)
}

export function formatTime(iso: string | null | undefined): string {
  if (!iso) return '–'
  return parseIso(iso).toLocaleTimeString('fr-FR', { timeZone: TZ, hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

/** HH:MM:SS.mmm en heure française : les étapes d'un Saga sont à quelques ms d'écart, les secondes seules cachent leur ordre. */
export function formatTimeMs(iso: string | null | undefined): string {
  if (!iso) return '–'
  const ms = parseIso(iso).getUTCMilliseconds() // le même dans tous les fuseaux
  return `${formatTime(iso)}.${String(ms).padStart(3, '0')}`
}

export function formatHour(iso: string): string {
  return parseIso(iso).toLocaleTimeString('fr-FR', { timeZone: TZ, hour: '2-digit', minute: '2-digit' })
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '–'
  return parseIso(iso).toLocaleString('fr-FR', { timeZone: TZ, dateStyle: 'short', timeStyle: 'short' })
}

/** "15/12 10:03" en heure française : une ligne d'alerte, courte mais avec son jour. */
export function formatDayTime(iso: string | null | undefined): string {
  if (!iso) return '–'
  return parseIso(iso)
    .toLocaleString('fr-FR', { timeZone: TZ, day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
    .replace(',', '')
}

export function formatDay(day: string): string {
  // un jour français "AAAA-MM-JJ" : le formater à midi UTC pour qu'aucun fuseau ne puisse le décaler d'un jour
  return new Date(`${day}T12:00:00Z`).toLocaleDateString('fr-FR', { timeZone: TZ, weekday: 'short', day: 'numeric', month: 'short' })
}

/** Aujourd'hui en jour français (AAAA-MM-JJ), quel que soit le fuseau du navigateur. */
export function todayInParis(now: Date = new Date()): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit' }).format(now)
}
