<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import { ArrowDown, Layers3 } from 'lucide-vue-next'

import MessageBubble from './MessageBubble.vue'
import type { Message } from '../types'

const props = defineProps<{ messages: Message[]; isRunning: boolean }>()
const emit = defineEmits<{ suggestion: [value: string] }>()
const scroller = ref<HTMLElement | null>(null)
const showJump = ref(false)

const suggestions = [
  '比较 SQLite 和 Postgres，给出个人项目选型建议',
  '计算 128 * 42，并解释结果',
  '查找当前时间，并告诉我上海与 UTC 的差异',
]

async function scrollToBottom(smooth = true) {
  await nextTick()
  if (!scroller.value) return
  scroller.value.scrollTo({ top: scroller.value.scrollHeight, behavior: smooth ? 'smooth' : 'auto' })
  showJump.value = false
}

function onScroll() {
  if (!scroller.value) return
  const distance = scroller.value.scrollHeight - scroller.value.scrollTop - scroller.value.clientHeight
  showJump.value = distance > 120
}

watch(() => props.messages.length, () => scrollToBottom(false))
watch(() => props.messages.map((item) => item.content).join(''), () => {
  if (!showJump.value) scrollToBottom()
})
</script>

<template>
  <div ref="scroller" class="chat-thread" @scroll="onScroll">
    <div v-if="!messages.length" class="empty-thread">
      <div class="empty-sigil"><Layers3 :size="24" /></div>
      <span class="eyebrow">ATLAS / READY</span>
      <h1>把复杂任务，交给一个<br /><em>可观察的运行时。</em></h1>
      <p>从快速计算到多步研究，Atlas 会保留会话、工具轨迹和未完成计划。</p>
      <div class="suggestions">
        <button v-for="suggestion in suggestions" :key="suggestion" class="suggestion-chip" @click="emit('suggestion', suggestion)">
          {{ suggestion }}
        </button>
      </div>
    </div>

    <div v-else class="message-list" aria-live="polite">
      <MessageBubble v-for="message in messages" :key="message.id" :message="message" />
      <div v-if="isRunning && !messages.some((item) => item.isStreaming)" class="thinking-row">
        <span class="thinking-pulse"></span>
        <span>Atlas 正在整理下一步</span>
      </div>
    </div>

    <button v-if="showJump" class="jump-button" title="回到最新消息" aria-label="回到最新消息" @click="scrollToBottom()">
      <ArrowDown :size="15" />
    </button>
  </div>
</template>
