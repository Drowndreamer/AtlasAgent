import { describe, expect, it } from 'vitest'

import { parseSseChunk } from './sse'

describe('parseSseChunk', () => {
  it('keeps an incomplete record for the next network chunk', () => {
    const first = parseSseChunk('id: 4\nevent: tool_started\ndata: {"tool_name":"calculator"}\n\n' + 'id: 5\nevent: ass')
    expect(first.events).toHaveLength(1)
    expect(first.events[0]).toMatchObject({ id: 4, event: 'tool_started' })
    expect(first.remainder).toBe('id: 5\nevent: ass')

    const second = parseSseChunk(`${first.remainder}istant_delta\ndata: {"content":"你好"}\n\n`)
    expect(second.events[0]).toMatchObject({ id: 5, event: 'assistant_delta', data: { content: '你好' } })
  })

  it('joins multiline data fields according to the SSE format', () => {
    const parsed = parseSseChunk('event: message\ndata: line one\ndata: line two\n\n')
    expect(parsed.events[0]).toMatchObject({ event: 'message', data: 'line one\nline two' })
  })

  it('accepts CRLF records and ignores comments', () => {
    const parsed = parseSseChunk(': heartbeat\r\nevent: run_completed\r\ndata: {"status":"completed"}\r\n\r\n')
    expect(parsed.events[0]).toMatchObject({ event: 'run_completed', data: { status: 'completed' } })
  })
})
