<script setup lang="ts">
import { computed } from 'vue'
import DOMPurify from 'dompurify'
import { marked } from 'marked'
import { Bot, Braces, UserRound, Wrench } from 'lucide-vue-next'

import type { Message } from '../types'

const props = defineProps<{ message: Message }>()

const roleMeta = computed(() => {
  if (props.message.role === 'user') return { label: 'YOU', icon: UserRound }
  if (props.message.role === 'tool') return { label: props.message.tool_name || 'TOOL', icon: Wrench }
  return { label: 'ATLAS', icon: Bot }
})

const rendered = computed(() => {
  if (props.message.role === 'tool') return ''
  const html = marked.parse(props.message.content || '')
  return DOMPurify.sanitize(String(html))
})

const toolSummary = computed(() => {
  const summary = props.message.metadata?.summary
  return typeof summary === 'string' ? summary : props.message.content
})

function formatTime(value: string) {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
}
</script>

<template>
  <article class="message-row" :class="`message-${message.role}`">
    <div class="message-meta">
      <component :is="roleMeta.icon" :size="14" />
      <span>{{ roleMeta.label }}</span>
      <span v-if="message.tool_name" class="tool-name">{{ message.tool_name }}</span>
      <time>{{ formatTime(message.created_at) }}</time>
    </div>
    <div v-if="message.role === 'tool'" class="tool-observation">
      <div class="tool-observation-header"><Braces :size="14" /><span>工具观察</span><span class="tool-result-dot" :class="message.metadata?.success === false ? 'failed' : ''"></span></div>
      <p>{{ toolSummary }}</p>
    </div>
    <div v-else class="message-content" :class="{ streaming: message.isStreaming }">
      <div v-if="!message.content && message.isStreaming" class="inline-loader"><span></span><span></span><span></span></div>
      <div v-else v-html="rendered"></div>
      <span v-if="message.isStreaming" class="stream-caret" aria-label="正在输出"></span>
    </div>
  </article>
</template>
