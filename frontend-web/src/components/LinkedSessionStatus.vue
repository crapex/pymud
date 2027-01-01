<script setup>
// 状态窗口（docs/design/status-panel.md §5–§12）：根容器 + 指标兜底行。
//
// 实际 layout 渲染（widget / panel 分栏 / col 测量 / ANSI 背景）在
// StatusLayout.vue 中递归完成；本组件只负责主题字体/行高口径、无状态时的
// 三行指标占位，以及把状态内容接进视图。
import { computed } from 'vue'
import { useSessionStore } from '../stores/session.js'
import { termFontSize, termFontStack } from '../termFont.js'
import { statusPanelLineHeightEm } from '../termMetrics.js'
import StatusLayout from './StatusLayout.vue'

const props = defineProps({
  sessionId: { type: String, default: null },
})

const store = useSessionStore()

const targetId = computed(() => props.sessionId || store.activeSessionId)

/**
 * 状态面板的行高（em）—— 与终端的格高口径**同源**（D-R7）。
 * 口径本体在 termMetrics.js 的 statusPanelLineHeightEm()（纯函数）。
 */
const statusLineHeight = computed(() => statusPanelLineHeightEm())

/** 族名 / 字号（同样与终端同源；一并 expose 出来供测试断言「同源」）。 */
const statusFontFamily = computed(() => termFontStack())
const statusFontSize = computed(() => termFontSize.value)

const rows = computed(() => {
  const s = targetId.value ? store.eachSession[targetId.value] : null
  void s?.bufferRevision
  return [
    { label: 'last_event_seq', value: s ? s.lastSeq : 0 },
    { label: 'state', value: s ? s.status : '—' },
    { label: 'buffer_lines', value: s ? s.bufferLines.length : 0 },
  ]
})

// 状态内容：{ layout: [widget], data: {} }；null = 没有状态 → 显示三行指标。
const statusContent = computed(() => {
  const s = targetId.value ? store.eachSession[targetId.value] : null
  return s?.statusContent || null
})

/**
 * 暴露面板的排版口径（族名 / 字号 / 行高）—— **组件契约**。
 * 让测试能断言「面板排版与终端同源」而不必读 DOM 的 inline style。
 */
defineExpose({ statusFontFamily, statusFontSize, statusLineHeight })
</script>

<template>
  <div
    class="bg-[var(--pymud-window-bg)] px-3 py-1 font-mono-stack"
    :style="{
      fontFamily: statusFontFamily,
      fontSize: `${statusFontSize}px`,
      lineHeight: `${statusLineHeight}em`,
      color: 'var(--pymud-ui-fg)',
    }"
  >
    <template v-if="!statusContent">
      <div v-for="r in rows" :key="r.label" class="flex gap-2">
        <span
          data-testid="status-metric-label"
          class="min-w-[13ch] shrink-0"
          :style="{ color: 'var(--pymud-text-muted)' }"
        >{{ r.label }}</span>
        <span data-testid="status-metric-value">{{ r.value }}</span>
      </div>
    </template>
    <StatusLayout
      v-else
      :layout="statusContent.layout || []"
      :data="statusContent.data || {}"
      :session-id="targetId"
    />
  </div>
</template>
