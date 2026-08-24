<script setup lang="ts">
import { Check, Circle, ClipboardList, LoaderCircle, X } from 'lucide-vue-next'

import type { ExecutionMode, PlanStep } from '../types'

defineProps<{ steps: PlanStep[]; mode: ExecutionMode }>()
</script>

<template>
  <section class="inspector-section plan-section">
    <div class="section-heading"><span>执行计划</span><span class="section-index">02</span></div>
    <div v-if="mode !== 'plan_and_execute'" class="plan-empty"><ClipboardList :size="17" /><span>切换到 Plan / Execute<br />查看结构化步骤</span></div>
    <div v-else-if="!steps.length" class="plan-empty"><LoaderCircle :size="16" class="spin" /><span>正在生成计划</span></div>
    <ol v-else class="plan-list">
      <li v-for="step in steps" :key="step.id" :class="`plan-${step.status}`">
        <span class="plan-state">
          <Check v-if="step.status === 'completed'" :size="13" />
          <X v-else-if="step.status === 'failed'" :size="13" />
          <LoaderCircle v-else-if="step.status === 'in_progress'" :size="13" class="spin" />
          <Circle v-else :size="11" />
        </span>
        <span class="plan-copy"><strong>{{ step.description }}</strong><small v-if="step.dependencies.length">依赖 {{ step.dependencies.join('、') }}</small></span>
      </li>
    </ol>
  </section>
</template>
