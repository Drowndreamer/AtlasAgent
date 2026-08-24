<script setup lang="ts">
import { computed } from 'vue'
import { Archive, Bot, CirclePlus, MoreHorizontal, Trash2 } from 'lucide-vue-next'

import type { Session } from '../types'

const props = defineProps<{ sessions: Session[]; activeSessionId: string | null }>()
const emit = defineEmits<{
  select: [id: string]
  create: []
  remove: [id: string]
}>()

const sortedSessions = computed(() => props.sessions)

function shortDate(value: string) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '刚刚'
  const diff = Date.now() - date.getTime()
  if (diff < 60_000) return '刚刚'
  if (diff < 3_600_000) return `${Math.floor(diff / 60_000)} 分钟前`
  if (diff < 86_400_000) return `${Math.floor(diff / 3_600_000)} 小时前`
  return date.toLocaleDateString('zh-CN', { month: 'short', day: 'numeric' })
}
</script>

<template>
  <aside class="session-rail" aria-label="会话导航">
    <div class="rail-header">
      <div class="rail-section-label"><Archive :size="14" /> <span>THREADS</span></div>
      <button class="icon-button icon-button-accent" title="新建会话" aria-label="新建会话" @click="emit('create')">
        <CirclePlus :size="17" />
      </button>
    </div>

    <button class="new-thread-button" @click="emit('create')">
      <CirclePlus :size="16" />
      <span>新建研究线程</span>
      <span class="shortcut">⌘ N</span>
    </button>

    <div class="session-list" role="list">
      <button
        v-for="session in sortedSessions"
        :key="session.id"
        class="session-item"
        :class="{ active: session.id === activeSessionId }"
        role="listitem"
        @click="emit('select', session.id)"
      >
        <span class="session-indicator" :class="session.status"></span>
        <span class="session-copy">
          <strong>{{ session.title }}</strong>
          <small>{{ shortDate(session.updated_at) }}</small>
        </span>
        <span class="session-actions">
          <button class="item-action" title="删除会话" aria-label="删除会话" @click.stop="emit('remove', session.id)">
            <Trash2 :size="13" />
          </button>
          <MoreHorizontal :size="15" class="session-more" />
        </span>
      </button>
    </div>

    <div class="rail-spacer"></div>
    <div class="rail-footer">
      <div class="agent-badge">
        <div class="agent-avatar"><Bot :size="17" /></div>
        <div>
          <strong>Atlas Runtime</strong>
          <small>本地安全模式</small>
        </div>
        <span class="status-dot status-dot-live"></span>
      </div>
      <div class="rail-note">SQLite 持久化 · 可恢复运行</div>
    </div>
  </aside>
</template>
