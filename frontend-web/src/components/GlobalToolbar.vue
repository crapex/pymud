<script setup>
// 全局工具栏：会话概览表（后端 session.overview 事件的渲染端）。
// 传输层 wsStatus 不再显示在这里 —— 底部状态栏 `WS:` 与右侧栏仍各自显示。
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useSessionStore } from '../stores/session.js'
import { usePanesStore } from '../stores/panes.js'
import {
  distributeColumnWidths,
  expandColumnWidths,
  nextColumnWidths,
  tableWidthOf,
} from '../utils/overviewColumns.js'

const store = useSessionStore()
const panes = usePanesStore()
const emit = defineEmits(['session-picked'])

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

/** 点击数据行 → 切换到该行对应会话（Overview 行均来自已打开标签）。 */
function pickSession(entry) {
  if (entry?.id) emit('session-picked', entry.id)
}

// 列宽分两层：
//   · minWidths：各列内容最小宽度（只增不减，内容变短不回收）；
//   · displayWidths：实际展示宽度。首次布局 / 容器变宽 / 列集合变化时按 minWidths
//     比例分配剩余宽度铺满容器；数据更新时只扩内容溢出的那一列，其余列不动。
const minWidths = reactive({})
const displayWidths = reactive({})
const containerWidth = ref(0)
const scrollEl = ref(null)
const measureBox = ref(null)
let resizeObserver = null
let hasLayout = false

// 隐藏测量项：每个表头 + 每个可见单元格各一项，和真实单元格同 padding / 字体。
const measureItems = computed(() => {
  const items = []
  for (const key of overviewKeys.value) {
    items.push({ id: `h:${key}`, col: key, text: key })
  }
  for (const entry of visibleSessions.value) {
    for (const key of overviewKeys.value) {
      items.push({ id: `${entry.id}:${key}`, col: key, text: cellText(entry, key) })
    }
  }
  return items
})

const tableWidth = computed(() => tableWidthOf(displayWidths, overviewKeys.value))

/** 用新表覆盖 reactive 目标对象（保留响应式引用，删除已不存在的列）。 */
function replaceWidths(target, next) {
  for (const key of Object.keys(target)) {
    if (!(key in next)) delete target[key]
  }
  for (const [key, width] of Object.entries(next)) {
    target[key] = width
  }
}

/** 按当前 minWidths + 容器宽度重新分配展示列宽（铺满容器）；容器不足时保持最小宽度。 */
function relayout() {
  replaceWidths(displayWidths, distributeColumnWidths(minWidths, overviewKeys.value, containerWidth.value))
  hasLayout = true
}

function readContainerWidth() {
  const width = scrollEl.value?.clientWidth
  return Number.isFinite(Number(width)) ? Number(width) : 0
}

function updateContainerWidth(width) {
  const next = Number.isFinite(Number(width)) ? Math.max(0, Math.floor(Number(width))) : 0
  if (next === containerWidth.value) return
  containerWidth.value = next
  if (Object.keys(minWidths).length) relayout()
}

function onWindowResize() {
  updateContainerWidth(readContainerWidth())
}

function measureColumns() {
  const required = {}
  const box = measureBox.value
  if (box && typeof box.querySelectorAll === 'function') {
    for (const el of box.querySelectorAll('[data-measure-col]')) {
      const col = el.getAttribute('data-measure-col')
      if (!col) continue
      const rect = typeof el.getBoundingClientRect === 'function' ? el.getBoundingClientRect() : null
      const width = Math.ceil(rect?.width || 0)
      if (!(col in required) || width > required[col]) required[col] = width
    }
  }
  const keys = overviewKeys.value
  const prevKeys = Object.keys(minWidths)
  const keySetChanged = keys.length !== prevKeys.length || keys.some((key, i) => key !== prevKeys[i])
  const merged = nextColumnWidths(minWidths, keys, required)
  const firstContent = keys.some(
    (key) => !(key in minWidths) || ((minWidths[key] || 0) === 0 && (merged[key] || 0) > 0),
  )
  replaceWidths(minWidths, merged)
  if (!hasLayout || keySetChanged || firstContent) {
    relayout()
  } else {
    replaceWidths(displayWidths, expandColumnWidths(displayWidths, merged, keys))
  }
}

async function remeasureColumns() {
  await nextTick()
  measureColumns()
}

onMounted(() => {
  if (typeof ResizeObserver !== 'undefined') {
    resizeObserver = new ResizeObserver((entries) => {
      const width = entries[0]?.contentRect?.width
      updateContainerWidth(Number.isFinite(Number(width)) ? width : readContainerWidth())
    })
    if (scrollEl.value) resizeObserver.observe(scrollEl.value)
  }
  updateContainerWidth(readContainerWidth())
  window.addEventListener('resize', onWindowResize)
  void remeasureColumns()
})

// overviewKeys 初始为空时滚动容器尚未渲染（scrollEl 为 null）；有数据后容器才出现，
// 此时补挂 ResizeObserver 并读取真实宽度，否则表格会停在内容最小宽度（挤在左边）。
watch(scrollEl, (el, prev) => {
  if (resizeObserver) {
    if (prev) resizeObserver.unobserve(prev)
    if (el) resizeObserver.observe(el)
  }
  if (el) updateContainerWidth(readContainerWidth())
})

onBeforeUnmount(() => {
  resizeObserver?.disconnect()
  resizeObserver = null
  window.removeEventListener('resize', onWindowResize)
})

watch(measureItems, remeasureColumns)
</script>

<template>
  <div class="relative flex flex-col border-b border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] pymud-ui-text-sm">
    <div v-if="!overviewKeys.length" class="px-3 py-1.5 text-[var(--pymud-ui-dim)]">暂无概览数据</div>
    <div v-else ref="scrollEl" class="max-h-[160px] overflow-x-auto overflow-y-auto">
      <!-- 固定列宽布局：首次/容器 resize 时按各列最小宽度比例分配剩余空间铺满容器；
           数据更新时只有内容溢出的那一列会扩宽，其余列不动；超出容器时横向滚动。 -->
      <table
        class="border-collapse"
        :style="{ tableLayout: 'fixed', width: `${tableWidth}px`, minWidth: '100%' }"
      >
        <colgroup>
          <col
            v-for="key in overviewKeys"
            :key="`col:${key}`"
            :style="{ width: `${displayWidths[key] || 0}px` }"
          />
        </colgroup>
        <thead>
          <tr class="text-[var(--pymud-ui-fg)]" data-testid="overview-header-row">
            <th
              v-for="key in overviewKeys"
              :key="key"
              class="whitespace-nowrap border-b border-[var(--pymud-ui-border)] px-2 py-0.5 text-left font-normal"
            >{{ key }}</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="entry in visibleSessions"
            :key="entry.id"
            class="cursor-pointer"
            title="点击切换到该会话"
            data-testid="overview-row"
            :style="rowStyle(entry)"
            @click="pickSession(entry)"
          >
            <td
              v-for="key in overviewKeys"
              :key="key"
              class="whitespace-nowrap border-b border-[var(--pymud-ui-border)] px-2 py-0.5"
            >{{ cellText(entry, key) }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <!-- 隐藏测量层：不在文档流里，仅用于量出表头/单元格的单行所需宽度。 -->
    <div
      ref="measureBox"
      class="pointer-events-none invisible absolute left-0 top-0 pymud-ui-text-sm"
      aria-hidden="true"
    >
      <span
        v-for="m in measureItems"
        :key="m.id"
        :data-measure-col="m.col"
        class="inline-block whitespace-nowrap px-2 py-0.5"
      >{{ m.text }}</span>
    </div>
  </div>
</template>
