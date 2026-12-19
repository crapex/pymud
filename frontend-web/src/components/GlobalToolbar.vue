<script setup>
// 全局工具栏：会话概览表（后端 session.overview 事件的渲染端）。
// 传输层 wsStatus 不再显示在这里 —— 底部状态栏 `WS:` 与右侧栏仍各自显示。
import { computed } from 'vue'
import { useSessionStore } from '../stores/session.js'
import { usePanesStore } from '../stores/panes.js'

const store = useSessionStore()
const panes = usePanesStore()

// 表头 = store.overviewKeys（各会话 overview 键按全局首次出现排的并集，新键在列尾）。
// CONNECTED 在写入时已过滤：它只用来定行颜色。
const overviewKeys = computed(() => store.overviewKeys)

// 行 = 当前有打开标签的会话（panes 各栏 tabs 的并集）。
// store.sessions 是服务端全量，关标签后该行要消失、重开标签再回来；列并集仍看全部 overviewKeys。
const visibleSessions = computed(() => {
  const open = new Set(panes.allTabSessions)
  return store.sessions.filter((s) => open.has(s.id))
})

// 单元格值：该会话缺这个键 → 空串（不是 undefined 字面量）。
function cellText(entry, key) {
  const value = entry.overview ? entry.overview[key] : undefined
  return value == null ? '' : String(value)
}

// 行色只看连接状态，不依赖 overview 内容（从未连接的会话是灰行）。
function rowStyle(entry) {
  return {
    backgroundColor: entry.connected
      ? 'rgba(0, 255, 0, 0.2)'
      : 'rgba(200, 200, 200, 0.2)',
  }
}
</script>

<template>
  <div class="flex flex-col border-b border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] text-[12px]">
    <div v-if="!overviewKeys.length" class="px-3 py-1.5 text-[var(--pymud-ui-dim)]">暂无概览数据</div>
    <div v-else class="max-h-[160px] overflow-x-auto overflow-y-auto">
      <!-- auto 布局：列宽随内容宽度变化，长值不截断；表格变宽时横向滚动查看 -->
      <table class="w-full border-collapse">
        <thead>
          <tr class="text-[var(--pymud-ui-fg)]">
            <th
              v-for="key in overviewKeys"
              :key="key"
              class="whitespace-nowrap border-b border-[var(--pymud-ui-border)] px-2 py-0.5 text-left font-normal"
            >{{ key }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="entry in visibleSessions" :key="entry.id" :style="rowStyle(entry)">
            <td
              v-for="key in overviewKeys"
              :key="key"
              class="whitespace-nowrap border-b border-[var(--pymud-ui-border)] px-2 py-0.5"
            >{{ cellText(entry, key) }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
