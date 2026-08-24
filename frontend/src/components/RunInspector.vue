<script setup lang="ts">
import { computed } from 'vue'
import { Clock3, Cpu, Gauge, Hash, Zap } from 'lucide-vue-next'

import type { Run } from '../types'

const props = defineProps<{ run: Run | null; connection: string; contextUsage: number }>()

const elapsed = computed(() => {
  if (!props.run?.started_at) return '—'
  const end = props.run.finished_at ? new Date(props.run.finished_at).getTime() : Date.now()
  const start = new Date(props.run.started_at).getTime()
  const seconds = Math.max(0, Math.floor((end - start) / 1000))
  return seconds < 60 ? `${seconds}s` : `${Math.floor(seconds / 60)}m ${seconds % 60}s`
})

const statusLabel = computed(() => {
  if (!props.run) return '尚未运行'
  if (props.run.status === 'running') return '运行中'
  if (props.run.status === 'completed') return '已完成'
  if (props.run.status === 'cancelled') return '已取消'
  return '已停止'
})

const usagePercent = computed(() => Math.min(100, Math.max(0, Math.round(props.contextUsage * 100))))
</script>

<template>
  <section class="inspector-section run-inspector">
    <div class="section-heading"><span>当前运行</span><span class="section-index">01</span></div>
    <div class="run-status-line">
      <span class="status-dot" :class="run?.status === 'running' ? 'status-dot-live' : ''"></span>
      <strong>{{ statusLabel }}</strong>
      <span class="connection-label">{{ connection }}</span>
    </div>
    <div v-if="run" class="metric-grid">
      <div class="metric"><Clock3 :size="14" /><span>耗时</span><strong>{{ elapsed }}</strong></div>
      <div class="metric"><Hash :size="14" /><span>迭代</span><strong>{{ run.iteration_count }}</strong></div>
      <div class="metric"><Cpu :size="14" /><span>输入 token</span><strong>{{ run.prompt_tokens.toLocaleString() }}</strong></div>
      <div class="metric"><Zap :size="14" /><span>输出 token</span><strong>{{ run.completion_tokens.toLocaleString() }}</strong></div>
    </div>
    <div v-else class="empty-inspector">发送一条消息后，运行遥测会显示在这里。</div>
    <div class="usage-meter">
      <div class="usage-label"><span><Gauge :size="13" /> 上下文占用</span><strong>{{ usagePercent }}%</strong></div>
      <div class="meter-track"><span :style="{ width: `${usagePercent}%` }"></span></div>
      <small>超过 80% 时自动生成历史摘要</small>
    </div>
    <div v-if="run?.stop_reason" class="stop-reason">终止原因 <strong>{{ run.stop_reason }}</strong></div>
  </section>
</template>
