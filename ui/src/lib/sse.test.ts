import { describe, expect, it } from 'vitest'
import { SseParser } from './sse'

describe('SseParser', () => {
  it('reads the alert events of the Dashboard API and skips keep-alive comments', () => {
    const parser = new SseParser()
    const events = parser.push('retry: 3000\n\n: keep-alive\n\nevent: alert\ndata: {"alert_id":"a1"}\n\n')
    expect(events).toEqual([{ event: 'alert', data: '{"alert_id":"a1"}', id: undefined }])
    expect(parser.retryMs).toBe(3000)
  })

  it('joins an event split across chunks, even in the middle of a line', () => {
    const parser = new SseParser()
    expect(parser.push('event: al')).toEqual([])
    expect(parser.push('ert\ndata: {"alert_')).toEqual([])
    expect(parser.push('id":"a2"}\n')).toEqual([])
    expect(parser.push('\n')).toEqual([{ event: 'alert', data: '{"alert_id":"a2"}', id: undefined }])
  })

  it('handles CRLF line ends and several data lines', () => {
    const parser = new SseParser()
    const events = parser.push('data: one\r\ndata: two\r\n\r\n')
    expect(events).toEqual([{ event: 'message', data: 'one\ntwo', id: undefined }])
  })

  it('does not dispatch an event before its blank line', () => {
    const parser = new SseParser()
    expect(parser.push('event: alert\ndata: x\n')).toEqual([])
  })

  it('resets the event name after each event', () => {
    const parser = new SseParser()
    const events = parser.push('event: alert\ndata: 1\n\ndata: 2\n\n')
    expect(events.map((e) => e.event)).toEqual(['alert', 'message'])
  })
})
