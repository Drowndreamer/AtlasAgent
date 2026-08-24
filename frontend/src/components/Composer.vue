<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { ArrowUp, BrainCircuit, ClipboardList, Command, LoaderCircle, Square } from 'lucide-vue-next'

import type { ExecutionMode } from '../types'

const props = defineProps<{ modelValue: string; mode: ExecutionMode; isRunning: boolean; cancelRequested: boolean }>()
const emit = defineEmits<{
  'update:modelValue': [value: string]
  'update:mode': [value: ExecutionMode]
  submit: []
  stop: []
}>()

const textarea = ref<HTMLTextAreaElement | null>(null)
const canSubmit = computed(() => Boolean(props.modelValue.trim()) && !props.isRunning)

function resize() {
  if (!textarea.value) return
  textarea.value.style.height = 'auto'
  textarea.value.style.height = `${Math.min(textarea.value.scrollHeight, 180)}px`
}

function update(value: string) {
  emit('update:modelValue', value)
  void nextTick(resize)
}

function keydown(event: KeyboardEvent) {
  if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') {
    event.preventDefault()
    if (canSubmit.value) emit('submit')
  }
}
</script>

<template>
  <div class="composer-wrap">
    <div class="composer-modebar">
      <span class="composer-label">执行模式</span>
      <div class="mode-switch" role="group" aria-label="执行模式">
        <button :class="{ selected: mode === 'react' }" @click="emit('update:mode', 'react')"><BrainCircuit :size="14" /> ReAct</button>
        <button :class="{ selected: mode === 'plan_and_execute' }" @click="emit('update:mode', 'plan_and_execute')"><ClipboardList :size="14" /> Plan / Execute</button>
      </div>
      <span class="composer-hint"><Command :size="12" /> Enter 发送</span>
    </div>
    <div class="composer-box" :class="{ focused: modelValue.length }">
      <textarea
        ref="textarea"
        :value="modelValue"
        rows="1"
        placeholder="描述一个任务，Atlas 会保留上下文与进度……"
        aria-label="输入任务"
        :disabled="isRunning"
        @input="update(($event.target as HTMLTextAreaElement).value)"
        @keydown="keydown"
      ></textarea>
      <div class="composer-actions">
        <span class="composer-footnote">支持计算、检索、计划和可恢复执行</span>
        <button v-if="isRunning" class="send-button stop-button" :disabled="cancelRequested" title="停止当前运行" @click="emit('stop')">
          <LoaderCircle v-if="cancelRequested" :size="16" class="spin" />
          <Square v-else :size="14" fill="currentColor" />
          <span>{{ cancelRequested ? '正在停止' : '停止运行' }}</span>
        </button>
        <button v-else class="send-button" :disabled="!canSubmit" title="发送任务" @click="emit('submit')">
          <ArrowUp :size="17" />
        </button>
      </div>
    </div>
  </div>
</template>
