// Incremental Server-Sent Events parser (https://html.spec.whatwg.org/multipage/server-sent-events.html).
// The browser EventSource cannot send an Authorization header, and Kong wants the JWT there,
// so the alert stream is read with fetch() and its chunks go through this parser.

export interface SseEvent {
  event: string // "message" when the server gives no `event:` line
  data: string
  id?: string
}

export class SseParser {
  private buffer = ''
  private dataLines: string[] = []
  private eventName = ''
  private lastId: string | undefined
  /** Milliseconds the server asked to wait before reconnecting (`retry:` line), if any. */
  retryMs: number | undefined

  /** Feed a chunk of text; returns the events completed by it. */
  push(chunk: string): SseEvent[] {
    this.buffer += chunk
    const events: SseEvent[] = []
    // a line ends with \r\n, \n or \r; keep an unfinished last line (and a lone trailing \r) for the next chunk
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
    if (line.startsWith(':')) return null // comment, e.g. ": keep-alive"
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
