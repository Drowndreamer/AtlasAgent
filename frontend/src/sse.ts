import type { SseEvent } from './types'

function parseRecord(record: string): SseEvent | null {
  const lines = record.replace(/\r/g, '').split('\n')
  let event = 'message'
  let id: number | null = null
  const dataLines: string[] = []

  for (const line of lines) {
    if (!line || line.startsWith(':')) continue
    const separator = line.indexOf(':')
    const field = separator === -1 ? line : line.slice(0, separator)
    const value = separator === -1 ? '' : line.slice(separator + 1).replace(/^ /, '')
    if (field === 'event') event = value
    if (field === 'id') {
      const parsed = Number(value)
      id = Number.isFinite(parsed) ? parsed : null
    }
    if (field === 'data') dataLines.push(value)
  }

  if (!dataLines.length) return null
  const rawData = dataLines.join('\n')
  let data: unknown = rawData
  try {
    data = JSON.parse(rawData)
  } catch {
    // SSE data may be plain text; consumers can still handle it.
  }
  return { id, event, data }
}

export function parseSseChunk(buffer: string): { events: SseEvent[]; remainder: string } {
  const normalized = buffer.replace(/\r\n/g, '\n')
  const records = normalized.split('\n\n')
  const remainder = records.pop() || ''
  return {
    events: records.map(parseRecord).filter((event): event is SseEvent => Boolean(event)),
    remainder,
  }
}

export async function consumeSse(
  response: Response,
  onEvent: (event: SseEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  if (!response.body) throw new Error('服务器没有返回可读取的流')
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  while (true) {
    if (signal?.aborted) {
      await reader.cancel()
      return
    }
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const parsed = parseSseChunk(buffer)
    buffer = parsed.remainder
    parsed.events.forEach(onEvent)
  }

  buffer += decoder.decode()
  const final = parseRecord(buffer)
  if (final) onEvent(final)
}
