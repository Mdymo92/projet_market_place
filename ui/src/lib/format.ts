// Display helpers. Amounts arrive in integer cents; times are shown in French time (Europe/Paris).
export const TZ = 'Europe/Paris'

const euros = new Intl.NumberFormat('fr-FR', { style: 'currency', currency: 'EUR' })
const integer = new Intl.NumberFormat('fr-FR')
const percent = new Intl.NumberFormat('fr-FR', { style: 'percent', maximumFractionDigits: 1 })

export function formatCents(cents: number | null | undefined): string {
  if (cents == null) return '–'
  // integer cents -> euros only at display time, never stored as a float
  return euros.format(cents / 100)
}

export function formatInt(value: number | null | undefined): string {
  return value == null ? '–' : integer.format(value)
}

/** A weight in grams with a decimal comma: 121.6 -> "121,6 g". */
export function formatGrams(grams: number | null | undefined): string {
  return grams == null ? '–' : `${new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 1 }).format(grams)} g`
}

export function formatRate(rate: number | null | undefined): string {
  return rate == null ? '–' : percent.format(rate)
}

/** A date sent without its offset ("2026-12-15T10:05:00", MongoDB) is UTC, not the browser's time. */
export function parseIso(iso: string): Date {
  return new Date(/T[\d:.]+$/.test(iso) ? `${iso}Z` : iso)
}

export function formatTime(iso: string | null | undefined): string {
  if (!iso) return '–'
  return parseIso(iso).toLocaleTimeString('fr-FR', { timeZone: TZ, hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

/** HH:MM:SS.mmm in French time: the steps of a Saga are a few ms apart, the seconds alone hide their order. */
export function formatTimeMs(iso: string | null | undefined): string {
  if (!iso) return '–'
  const ms = parseIso(iso).getUTCMilliseconds() // the same in every time zone
  return `${formatTime(iso)}.${String(ms).padStart(3, '0')}`
}

export function formatHour(iso: string): string {
  return parseIso(iso).toLocaleTimeString('fr-FR', { timeZone: TZ, hour: '2-digit', minute: '2-digit' })
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '–'
  return parseIso(iso).toLocaleString('fr-FR', { timeZone: TZ, dateStyle: 'short', timeStyle: 'short' })
}

/** "15/12 10:03" in French time: an alert line, short but with its day. */
export function formatDayTime(iso: string | null | undefined): string {
  if (!iso) return '–'
  return parseIso(iso)
    .toLocaleString('fr-FR', { timeZone: TZ, day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
    .replace(',', '')
}

export function formatDay(day: string): string {
  // a French day "YYYY-MM-DD": format it at noon UTC so no time zone can move it to another day
  return new Date(`${day}T12:00:00Z`).toLocaleDateString('fr-FR', { timeZone: TZ, weekday: 'short', day: 'numeric', month: 'short' })
}

/** Today as a French day (YYYY-MM-DD), whatever the browser's time zone. */
export function todayInParis(now: Date = new Date()): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit' }).format(now)
}
