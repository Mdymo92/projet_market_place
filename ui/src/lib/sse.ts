// Parseur incrémental de Server-Sent Events (https://html.spec.whatwg.org/multipage/server-sent-events.html).
// L'EventSource du navigateur ne peut pas envoyer d'en-tête Authorization, et Kong veut le JWT là,
// donc le flux d'alertes est lu avec fetch() et ses morceaux passent par ce parseur.

export interface SseEvent {
  event: string // "message" quand le serveur ne donne pas de ligne `event:`
  data: string
  id?: string
}

export class SseParser {
  private buffer = ''
  private dataLines: string[] = []
  private eventName = ''
  private lastId: string | undefined
  /** Millisecondes que le serveur a demandé d'attendre avant de se reconnecter (ligne `retry:`), s'il y en a. */
  retryMs: number | undefined

  /** Donne un morceau de texte ; renvoie les événements qu'il termine. */
  push(chunk: string): SseEvent[] {
    this.buffer += chunk
    const events: SseEvent[] = []
    // une ligne finit par \r\n, \n ou \r ; garder une dernière ligne pas finie (et un \r seul à la fin) pour le morceau suivant
    let match: RegExpExecArray | null
    const lineEnd = /\r\n|\n|\r(?!$)/g
    let start = 0
    while ((match = lineEnd.exec(this.buffer)) !== null) {
      const line = this.buffer.slice(start, match.index)
      start = match.index + match[0].length
      const event = this.line(line)
      if (event) events.push(event)
    }
    this.buffer = this.buffer.slice(start)
    return events
  }

  private line(line: string): SseEvent | null {
    if (line === '') return this.dispatch()
    if (line.startsWith(':')) return null // commentaire, par exemple ": keep-alive\"
    const colon = line.indexOf(':')
    const field = colon === -1 ? line : line.slice(0, colon)
    let value = colon === -1 ? '' : line.slice(colon + 1)
    if (value.startsWith(' ')) value = value.slice(1)
    switch (field) {
      case 'data':
        this.dataLines.push(value)
        break
      case 'event':
        this.eventName = value
        break
      case 'id':
        if (!value.includes('\0')) this.lastId = value
        break
      case 'retry':
        if (/^\d+$/.test(value)) this.retryMs = Number(value)
        break
    }
    return null
  }

  private dispatch(): SseEvent | null {
    const hasData = this.dataLines.length > 0
    const event: SseEvent = { event: this.eventName || 'message', data: this.dataLines.join('\n'), id: this.lastId }
    this.dataLines = []
    this.eventName = ''
    return hasData ? event : null
  }
}
