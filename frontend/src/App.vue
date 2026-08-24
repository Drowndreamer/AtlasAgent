<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import {
  Activity,
  ChevronRight,
  CircleHelp,
  PanelRight,
  Radio,
  ShieldCheck,
  Sparkles,
} from 'lucide-vue-next'

import ChatThread from './components/ChatThread.vue'
import Composer from './components/Composer.vue'
import EventTimeline from './components/EventTimeline.vue'
import PlanPanel from './components/PlanPanel.vue'
import RunInspector from './components/RunInspector.vue'
import SessionRail from './components/SessionRail.vue'
import { useAtlasStore } from './stores/atlas'
import type { ExecutionMode } from './types'

const store = useAtlasStore()
const inspectorOpen = ref(false)
const composerText = ref('')
const composerMode = ref<ExecutionMode>('react')

const runtimeLabel = computed(() => {
  if (store.connection === 'offline') return '连接中断'
  if (store.isRunning) return store.cancelRequested ? '正在停止' : '实时运行'
  return '待命'
})

function useSuggestion(value: string) {
  composerText.value = value
}

async function submit() {
  const message = composerText.value.trim()
  if (!message) return
  composerText.value = ''
  await store.send(message, composerMode.value)
}

onMounted(() => store.bootstrap())
</script>

<template>
  <div class="app-shell">
    <SessionRail
      :sessions="store.sessions"
      :active-session-id="store.activeSessionId"
      @select="store.selectSession"
      @create="store.addSession"
      @remove="store.removeSession"
    />

    <main class="workspace" aria-label="Atlas Agent 工作台">
      <header class="topbar">
        <div class="brand-lockup">
          <div class="brand-mark" aria-hidden="true"><Sparkles :size="15" stroke-width="2.5" /></div>
          <div>
            <div class="brand-name">Atlas Agent</div>
            <div class="brand-subtitle">LOCAL RUNTIME / RECOVERABLE THREADS</div>
          </div>
        </div>
        <div class="topbar-center">
          <span class="eyebrow">当前线程</span>
          <strong>{{ store.activeSession?.title || '正在准备工作台' }}</strong>
          <ChevronRight :size="14" class="muted-icon" />
          <span class="topbar-mode">{{ store.activeRun?.execution_mode === 'plan_and_execute' ? 'PLAN / EXECUTE' : 'REACT' }}</span>
        </div>
        <div class="topbar-actions">
          <div class="runtime-pill" :class="`runtime-${store.connection}`">
            <span class="status-dot" aria-hidden="true"></span>
            {{ runtimeLabel }}
          </div>
          <button class="icon-button mobile-only" title="打开运行检查器" aria-label="打开运行检查器" @click="inspectorOpen = true">
            <PanelRight :size="17" />
          </button>
          <button class="icon-button" title="运行安全策略" aria-label="运行安全策略">
            <ShieldCheck :size="17" />
          </button>
        </div>
      </header>

      <div v-if="store.error" class="error-banner" role="alert">
        <CircleHelp :size="16" />
        <span>{{ store.error }}</span>
        <button class="text-button" @click="store.bootstrap">重新连接</button>
      </div>

      <section class="chat-stage">
        <ChatThread :messages="store.messages" :is-running="store.isRunning" @suggestion="useSuggestion" />
        <Composer
          v-model="composerText"
          v-model:mode="composerMode"
          :is-running="store.isRunning"
          :cancel-requested="store.cancelRequested"
          @submit="submit"
          @stop="store.stop"
        />
      </section>
    </main>

    <aside class="inspector" :class="{ 'inspector-open': inspectorOpen }" aria-label="运行检查器">
      <div class="inspector-mobile-bar mobile-only">
        <span>运行检查器</span>
        <button class="icon-button" title="关闭运行检查器" aria-label="关闭运行检查器" @click="inspectorOpen = false">×</button>
      </div>
      <div class="inspector-header">
        <div>
          <span class="eyebrow">OBSERVABILITY</span>
          <h2>运行检查器</h2>
        </div>
        <Activity :size="18" class="signal-icon" />
      </div>
      <RunInspector :run="store.activeRun" :connection="store.connection" :context-usage="store.contextUsage" />
      <PlanPanel :steps="store.plan" :mode="store.activeRun?.execution_mode || composerMode" />
      <EventTimeline :events="store.timeline" />
      <footer class="inspector-footer">
        <Radio :size="13" />
        <span>事件按序写入 SQLite trace</span>
      </footer>
    </aside>
  </div>
</template>
