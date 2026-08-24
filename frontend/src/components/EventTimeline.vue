<script setup lang="ts">
import { Activity, AlertTriangle, CheckCircle2, CircleDot, Wrench } from 'lucide-vue-next'

import type { TimelineEntry } from '../types'

defineProps<{ events: TimelineEntry[] }>()

function iconFor(tone: TimelineEntry['tone']) {
  if (tone === 'danger') return AlertTriangle
  if (tone === 'tool') return Wrench
  if (tone === 'signal') return CheckCircle2
  if (tone === 'warning') return Activity
  return CircleDot
}

function detail(event: TimelineEntry) {
  const payload = event.payload
  if (event.event_type === 'tool_started') return String(payload.tool_name || '工具')
  if (event.event_type === 'tool_completed' || event.event_type === 'tool_failed') return String(payload.summary || '')
  if (event.event_type === 'model_completed') return `${payload.latency_ms || 0}ms · ${payload.model || 'model'}`
  if (event.event_type === 'context_compacted') return `${payload.before_tokens || 0} → ${payload.after_tokens || 0} tokens`
  if (event.event_type === 'loop_detected') return String(payload.reason || '检测到重复动作')
  if (event.event_type === 'run_completed') return String(payload.stop_reason || '')
  return ''
}
</script>

<template>
  <section class="inspector-section timeline-section">
    <div class="section-heading"><span>运行轨迹</span><span class="section-index">03</span></div>
    <div v-if="!events.length" class="timeline-empty">事件会随着运行实时出现在这里。</div>
    <div v-else class="timeline-list">
      <div v-for="event in events.slice(-18).reverse()" :key="`${event.run_id}-${event.sequence}`" class="timeline-item" :class="`tone-${event.tone}`">
        <div class="timeline-marker"><component :is="iconFor(event.tone)" :size="12" /></div>
        <div class="timeline-copy"><strong>{{ event.label }}</strong><small>{{ detail(event) }}</small></div>
        <span class="timeline-seq">{{ String(event.sequence).padStart(2, '0') }}</span>
      </div>
    </div>
  </section>
</template>
