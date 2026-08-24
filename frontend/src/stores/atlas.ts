import { computed, ref } from 'vue'
import { defineStore } from 'pinia'

import {
  ApiError,
  cancelRun,
  createSession,
  deleteSession,
  getRun,
  getState,
  listEvents,
  listMessages,
  listSessions,
  sendMessage,
  streamUrl,
} from '../api'
import { consumeSse } from '../sse'
import type {
  AgentState,
  ExecutionMode,
  Message,
  PlanStep,
  Reflection,
  Run,
  RunEvent,
  Session,
  SseEvent,
  TimelineEntry,
} from '../types'

const eventLabels: Record<string, { label: string; tone: TimelineEntry['tone'] }> = {
  run_started: { label: '运行已启动', tone: 'signal' },
  plan_created: { label: '生成执行计划', tone: 'signal' },
  model_started: { label: '模型开始思考', tone: 'neutral' },
  model_completed: { label: '模型完成决策', tone: 'neutral' },
  tool_started: { label: '调用工具', tone: 'tool' },
  tool_completed: { label: '工具返回结果', tone: 'signal' },
  tool_failed: { label: '工具调用失败', tone: 'danger' },
  context_compacted: { label: '上下文已压缩', tone: 'warning' },
  reflection_created: { label: '生成恢复反思', tone: 'warning' },
  loop_detected: { label: '检测到循环', tone: 'danger' },
  assistant_delta: { label: '助手输出', tone: 'signal' },
  run_completed: { label: '运行完成', tone: 'signal' },
}

function payloadOf(data: unknown): Record<string, unknown> {
  if (!data || typeof data !== 'object') return { content: String(data || '') }
  const record = data as Record<string, unknown>
  if (record.payload && typeof record.payload === 'object') return record.payload as Record<string, unknown>
  return record
}

function toMessage(item: Message): Message {
  return { ...item, metadata: item.metadata || {} }
}

export const useAtlasStore = defineStore('atlas', () => {
  const sessions = ref<Session[]>([])
  const activeSessionId = ref<string | null>(null)
  const messages = ref<Message[]>([])
  const activeRun = ref<Run | null>(null)
  const plan = ref<PlanStep[]>([])
  const timeline = ref<TimelineEntry[]>([])
  const latestReflection = ref<Reflection | null>(null)
  const contextUsage = ref(0)
  const connection = ref<'idle' | 'connecting' | 'streaming' | 'reconnecting' | 'offline'>('idle')
  const error = ref('')
  const busy = ref(false)
  const lastSequence = ref(0)
  const streamController = ref<AbortController | null>(null)
  const cancelRequested = ref(false)

  const activeSession = computed(() => sessions.value.find((item) => item.id === activeSessionId.value) || null)
  const isRunning = computed(() => busy.value || activeRun.value?.status === 'running')

  function resetRunView() {
    activeRun.value = null
    plan.value = []
    timeline.value = []
    latestReflection.value = null
    contextUsage.value = 0
    lastSequence.value = 0
    connection.value = 'idle'
    cancelRequested.value = false
  }

  async function bootstrap() {
    error.value = ''
    try {
      sessions.value = await listSessions()
      if (!sessions.value.length) {
        const created = await createSession()
        sessions.value = [created]
      }
      await selectSession(activeSessionId.value && sessions.value.some((item) => item.id === activeSessionId.value)
        ? activeSessionId.value
        : sessions.value[0].id)
    } catch (cause) {
      error.value = cause instanceof Error ? cause.message : '无法连接 Atlas Agent'
      connection.value = 'offline'
    }
  }

  async function selectSession(sessionId: string) {
    if (sessionId === activeSessionId.value && messages.value.length) return
    streamController.value?.abort()
    activeSessionId.value = sessionId
    messages.value = []
    resetRunView()
    error.value = ''
    try {
      const [loadedMessages, state] = await Promise.all([listMessages(sessionId), getState(sessionId)])
      messages.value = loadedMessages.map(toMessage)
      hydrateState(state)
      if (state.latest_run?.status === 'running') {
        busy.value = true
        try {
          await resumeRun(state.latest_run.id)
        } finally {
          busy.value = false
        }
      }
    } catch (cause) {
      error.value = cause instanceof Error ? cause.message : '无法加载会话'
    }
  }

  function hydrateState(state: AgentState) {
    activeRun.value = state.latest_run
    const checkpoint = state.checkpoint?.state
    plan.value = checkpoint?.plan || []
    latestReflection.value = checkpoint?.reflection || null
    contextUsage.value = 0
  }

  async function addSession() {
    const created = await createSession('新研究线程')
    sessions.value = [created, ...sessions.value]
    await selectSession(created.id)
  }

  async function removeSession(sessionId: string) {
    await deleteSession(sessionId)
    sessions.value = sessions.value.filter((item) => item.id !== sessionId)
    if (activeSessionId.value === sessionId) {
      if (!sessions.value.length) {
        const created = await createSession()
        sessions.value = [created]
      }
      activeSessionId.value = null
      await selectSession(sessions.value[0].id)
    }
  }

  function appendAssistant(content: string) {
    if (!content) return
    const existing = messages.value.find((item) => item.id === `stream-${activeRun.value?.id}`)
    if (existing) {
      existing.content += content
      existing.isStreaming = true
      return
    }
    messages.value.push({
      id: `stream-${activeRun.value?.id || Date.now()}`,
      session_id: activeSessionId.value || '',
      role: 'assistant',
      content,
      turn_index: Math.max(...messages.value.map((item) => item.turn_index), -1),
      tool_name: null,
      tool_call_id: null,
      token_estimate: 0,
      is_summary: false,
      metadata: {},
      created_at: new Date().toISOString(),
      isStreaming: true,
    })
  }

  function addTimeline(event: RunEvent) {
    if (timeline.value.some((item) => item.sequence === event.sequence)) return
    const meta = eventLabels[event.event_type] || { label: event.event_type, tone: 'neutral' as const }
    timeline.value.push({ ...event, ...meta })
    timeline.value.sort((a, b) => a.sequence - b.sequence)
  }

  function handleEvent(event: SseEvent) {
    const sequence = event.id ?? (typeof event.data === 'object' && event.data ? Number((event.data as Record<string, unknown>).sequence) : NaN)
    if (Number.isFinite(sequence) && sequence <= lastSequence.value) return
    if (Number.isFinite(sequence)) lastSequence.value = Number(sequence)

    const raw = event.data
    const record = raw && typeof raw === 'object' ? raw as Record<string, unknown> : {}
    const runEvent: RunEvent = {
      id: Number.isFinite(sequence) ? Number(sequence) : undefined,
      run_id: String(record.run_id || activeRun.value?.id || ''),
      sequence: Number.isFinite(sequence) ? Number(sequence) : lastSequence.value,
      event_type: event.event,
      payload: payloadOf(raw),
      created_at: typeof record.created_at === 'string' ? record.created_at : undefined,
    }
    addTimeline(runEvent)
    const payload = runEvent.payload

    if (event.event === 'run_started') {
      const mode = payload.execution_mode as ExecutionMode | undefined
      if (!activeRun.value && runEvent.run_id) {
        activeRun.value = {
          id: runEvent.run_id,
          session_id: activeSessionId.value || '',
          status: 'running',
          execution_mode: mode || 'react',
          iteration_count: 0,
          prompt_tokens: 0,
          completion_tokens: 0,
          stop_reason: null,
          error_message: null,
          started_at: new Date().toISOString(),
          finished_at: null,
        }
      } else if (activeRun.value) {
        activeRun.value.execution_mode = mode || activeRun.value.execution_mode
      }
      connection.value = 'streaming'
    } else if (event.event === 'plan_created') {
      plan.value = Array.isArray(payload.plan) ? payload.plan as PlanStep[] : []
    } else if (event.event === 'assistant_delta') {
      appendAssistant(String(payload.content || ''))
    } else if (event.event === 'model_started') {
      contextUsage.value = Number(payload.context_usage || 0)
    } else if (event.event === 'model_completed') {
      contextUsage.value = Number(payload.context_usage || contextUsage.value)
    } else if (event.event === 'context_compacted') {
      contextUsage.value = Number(payload.usage_ratio || 0)
    } else if (event.event === 'reflection_created') {
      latestReflection.value = payload as Reflection
    } else if (event.event === 'run_completed') {
      if (activeRun.value) {
        activeRun.value.status = String(payload.status || 'completed')
        activeRun.value.stop_reason = String(payload.stop_reason || '') || null
        activeRun.value.error_message = String(payload.error_message || '') || null
      }
      const draft = messages.value.find((item) => item.id === `stream-${activeRun.value?.id}`)
      if (draft) draft.isStreaming = false
      connection.value = 'idle'
    }
  }

  async function consumeRunStream(runId: string, after: number, controller: AbortController) {
    connection.value = after ? 'reconnecting' : 'connecting'
    const response = await fetch(streamUrl(runId, after), {
      headers: { Accept: 'text/event-stream', 'Cache-Control': 'no-cache' },
      signal: controller.signal,
    })
    if (!response.ok) throw new ApiError(`恢复流失败 (${response.status})`, response.status)
    await consumeSse(response, handleEvent, controller.signal)
  }

  async function resumeRun(runId: string) {
    const controller = new AbortController()
    streamController.value = controller
    let attempts = 0
    try {
      while (!controller.signal.aborted && activeRun.value?.status === 'running') {
        try {
          await consumeRunStream(runId, lastSequence.value, controller)
          attempts = 0
        } catch (cause) {
          if (controller.signal.aborted) break
          attempts += 1
          if (attempts > 4) {
            connection.value = 'offline'
            error.value = cause instanceof Error ? cause.message : '流式连接已断开'
            break
          }
          await new Promise((resolve) => setTimeout(resolve, 250 * 2 ** (attempts - 1)))
        }
        const latest = await getRun(runId).catch(() => null)
        if (!latest || latest.status !== 'running') {
          if (latest) activeRun.value = latest
          break
        }
      }
    } finally {
      if (streamController.value === controller) streamController.value = null
    }
  }

  async function send(text: string, mode: ExecutionMode) {
    if (!activeSessionId.value || isRunning.value || !text.trim()) return
    error.value = ''
    busy.value = true
    cancelRequested.value = false
    messages.value.push({
      id: `optimistic-${Date.now()}`,
      session_id: activeSessionId.value,
      role: 'user',
      content: text.trim(),
      turn_index: Math.max(...messages.value.map((item) => item.turn_index), -1) + 1,
      tool_name: null,
      tool_call_id: null,
      token_estimate: Math.max(1, Math.floor(text.length / 4)),
      is_summary: false,
      metadata: {},
      created_at: new Date().toISOString(),
    })

    const controller = new AbortController()
    streamController.value = controller
    try {
      connection.value = 'connecting'
      const response = await sendMessage(activeSessionId.value, text.trim(), mode, controller.signal)
      await consumeSse(response, handleEvent, controller.signal)
      const state = await getState(activeSessionId.value)
      hydrateState(state)
    } catch (cause) {
      if (!controller.signal.aborted) {
        error.value = cause instanceof Error ? cause.message : '运行失败'
        connection.value = 'offline'
      }
    } finally {
      busy.value = false
      streamController.value = null
      if (activeSessionId.value) {
        messages.value = (await listMessages(activeSessionId.value).catch(() => messages.value)).map(toMessage)
        const state = await getState(activeSessionId.value).catch(() => null)
        if (state) hydrateState(state)
      }
    }
  }

  async function stop() {
    if (!activeRun.value || activeRun.value.status !== 'running') return
    cancelRequested.value = true
    await cancelRun(activeRun.value.id).catch((cause) => {
      error.value = cause instanceof Error ? cause.message : '无法取消运行'
    })
  }

  return {
    sessions,
    activeSessionId,
    activeSession,
    messages,
    activeRun,
    plan,
    timeline,
    latestReflection,
    contextUsage,
    connection,
    error,
    busy,
    isRunning,
    cancelRequested,
    bootstrap,
    selectSession,
    addSession,
    removeSession,
    send,
    stop,
    handleEvent,
    resumeRun,
    listEvents,
  }
})
