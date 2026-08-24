import type {
  AgentState,
  ExecutionMode,
  Message,
  Run,
  RunEvent,
  Session,
} from './types'

const baseUrl = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '')

export class ApiError extends Error {
  status: number

  constructor(message: string, status = 0) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${baseUrl}${path}`, {
    ...init,
    headers: {
      Accept: 'application/json',
      ...(init?.headers || {}),
    },
  })

  if (!response.ok) {
    let detail = `请求失败 (${response.status})`
    try {
      const body = (await response.json()) as { detail?: string }
      detail = body.detail || detail
    } catch {
      // Keep the HTTP status when the server did not return JSON.
    }
    throw new ApiError(detail, response.status)
  }
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

export function listSessions(): Promise<Session[]> {
  return request<Session[]>('/api/sessions')
}

export function createSession(title = '新会话'): Promise<Session> {
  return request<Session>('/api/sessions', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ title }),
  })
}

export function deleteSession(sessionId: string): Promise<void> {
  return request<void>(`/api/sessions/${encodeURIComponent(sessionId)}`, { method: 'DELETE' })
}

export function listMessages(sessionId: string): Promise<Message[]> {
  return request<Message[]>(`/api/sessions/${encodeURIComponent(sessionId)}/messages`)
}

export function getState(sessionId: string): Promise<AgentState> {
  return request<AgentState>(`/api/sessions/${encodeURIComponent(sessionId)}/state`)
}

export function getRun(runId: string): Promise<Run> {
  return request<Run>(`/api/runs/${encodeURIComponent(runId)}`)
}

export function listEvents(runId: string, after = 0): Promise<RunEvent[]> {
  return request<RunEvent[]>(`/api/runs/${encodeURIComponent(runId)}/events?after=${after}`)
}

export function cancelRun(runId: string): Promise<{ run_id: string; status: string }> {
  return request<{ run_id: string; status: string }>(`/api/runs/${encodeURIComponent(runId)}/cancel`, {
    method: 'POST',
  })
}

export function streamUrl(runId: string, after = 0): string {
  return `${baseUrl}/api/runs/${encodeURIComponent(runId)}/events?after=${after}&stream=true`
}

export async function sendMessage(
  sessionId: string,
  message: string,
  executionMode: ExecutionMode,
  signal?: AbortSignal,
): Promise<Response> {
  const response = await fetch(`${baseUrl}/api/sessions/${encodeURIComponent(sessionId)}/messages`, {
    method: 'POST',
    signal,
    headers: {
      Accept: 'text/event-stream',
      'Content-Type': 'application/json',
      'Cache-Control': 'no-cache',
    },
    body: JSON.stringify({ message, execution_mode: executionMode, stream: true }),
  })
  if (!response.ok) {
    let detail = `发送失败 (${response.status})`
    try {
      const body = (await response.json()) as { detail?: string }
      detail = body.detail || detail
    } catch {
      // Fall back to the status message.
    }
    throw new ApiError(detail, response.status)
  }
  return response
}
