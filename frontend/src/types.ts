export type ExecutionMode = 'react' | 'plan_and_execute'
export type MessageRole = 'user' | 'assistant' | 'tool' | 'summary'

export interface Session {
  id: string
  thread_id: string
  title: string
  status: string
  summary: string | null
  created_at: string
  updated_at: string
  token_estimate: number
}

export interface Message {
  id: string
  session_id: string
  role: MessageRole
  content: string
  turn_index: number
  tool_name: string | null
  tool_call_id: string | null
  token_estimate: number
  is_summary: boolean
  metadata: Record<string, unknown>
  created_at: string
  isStreaming?: boolean
}

export interface PlanStep {
  id: string
  description: string
  status: 'pending' | 'in_progress' | 'completed' | 'failed'
  dependencies: string[]
  result: string | null
}

export interface Run {
  id: string
  session_id: string
  status: 'running' | 'completed' | 'failed' | 'cancelled' | string
  execution_mode: ExecutionMode
  iteration_count: number
  prompt_tokens: number
  completion_tokens: number
  stop_reason: string | null
  error_message: string | null
  started_at: string
  finished_at: string | null
}

export interface Reflection {
  failure?: string
  cause?: string
  lesson?: string
  next_action?: string
}

export interface AgentState {
  session_id: string
  thread_id: string
  checkpoint: {
    session_id?: string
    thread_id?: string
    state?: {
      execution_mode?: ExecutionMode
      plan?: PlanStep[]
      iteration?: number
      token_usage?: { prompt?: number; completion?: number }
      reflection?: Reflection | null
      done?: boolean
      stop_reason?: string | null
    }
  } | null
  latest_run: Run | null
}

export interface RunEvent {
  id?: number
  run_id: string
  sequence: number
  event_type: string
  payload: Record<string, unknown>
  created_at?: string
}

export interface SseEvent {
  id: number | null
  event: string
  data: unknown
}

export interface TimelineEntry extends RunEvent {
  label: string
  tone: 'neutral' | 'signal' | 'warning' | 'danger' | 'tool'
}

export interface RunAccepted {
  run_id: string
  session_id: string
  execution_mode: ExecutionMode
  status: string
}
