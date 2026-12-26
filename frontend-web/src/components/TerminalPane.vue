<script setup>
// 单个分栏 = xterm 终端 + 状态窗口 + 标签条（竖排）。
//
// 分栏主体（xterm + 状态区）也是拖放的落点：把标签拖到这里 → 在该栏**右侧**
// 新开一个并排分栏（VS Code 的分栏手感），拖拽经过时显示一条竖直插入指示条。
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { usePanesStore } from '../stores/panes.js'
import { useSessionStore } from '../stores/session.js'
import { useConfigStore } from '../stores/config.js'
import { padGeometry } from '../utils/padGeometry.js'
import SessionTabs from './SessionTabs.vue'
import TerminalView from './terminal/TerminalView.vue'
import LinkedSessionStatus from './LinkedSessionStatus.vue'
import DirectionPad from './DirectionPad.vue'
import Splitter from './Splitter.vue'

const props = defineProps({
  paneId: { type: String, required: true },
})

// 分栏宽度：flex-1 等宽 + min-w-0 —— flex 子项默认 min-width:auto，
// 不加会被 xterm 内容撑破，宽度计算溢出、fit() 报错。

const panes = usePanesStore()
const sessionStore = useSessionStore()
const configStore = useConfigStore()
const pane = computed(() => panes.panes.find((p) => p.id === props.paneId) || null)
// 状态窗口跟随的是「该栏当前标签」，不是全局活动会话 —— 多栏并行时两者可能不同
const activeSessionId = computed(() => pane.value?.activeTabId || null)

const dragOverBody = ref(false)
const status = ref(null)
const bodyBox = ref(null)
const xtermBox = ref(null)
// 几何计算不缓存 rect：每次重算都现读 DOM。这个 ref 只作为 computed 的重算触发源。
const layoutTick = ref(0)

/** 状态窗口显示位置：0=不显示，1=下方（默认），2=右侧（client.status_display）。 */
const statusDisplay = computed(() => configStore.statusDisplay)
// 未接入任何会话（该栏没有当前标签）时不显示状态面板，避免露出 last_event_seq 等占位指标。
const statusVisible = computed(() => statusDisplay.value !== 0 && !!activeSessionId.value)
const statusRight = computed(() => statusDisplay.value === 2)

/** 状态窗口尺寸样式：下方模式用高度，右侧模式用宽度；未手动调整时右侧给默认宽度。 */
const statusStyle = computed(() => {
  if (!statusVisible.value) return {}
  if (statusRight.value) {
    return { width: `${panes.statusHeight > 0 ? panes.statusHeight : 320}px` }
  }
  return panes.statusHeight > 0 ? { height: `${panes.statusHeight}px` } : {}
})

const statusClass = computed(() =>
  statusRight.value
    ? 'min-w-0 shrink-0 overflow-auto'
    : 'min-h-0 shrink-0 overflow-y-auto',
)

function startStatusResize() {
  if (panes.statusHeight !== 0) return
  const el = status.value?.$el
  const size = statusRight.value ? (el?.offsetWidth || 320) : (el?.offsetHeight || 40)
  panes.setStatusHeight(size)
}

function readRect(el) {
  if (!el || typeof el.getBoundingClientRect !== 'function') return null
  const r = el.getBoundingClientRect()
  return { left: r.left, top: r.top, right: r.right, bottom: r.bottom }
}

// 仅递增触发源；computed 重算时自己调 getBoundingClientRect()。
function relayout() {
  layoutTick.value += 1
}

const directions = computed(() => {
  const id = activeSessionId.value
  const session = id ? sessionStore.eachSession[id] : null
  return Array.isArray(session?.directions) ? session.directions : []
})

const geometry = computed(() => {
  // 依赖 layoutTick：DOM 变了就由触发源递增它，避免「缓存 rect 过期」。
  void layoutTick.value
  const bodyRect = readRect(bodyBox.value)
  const xtermRect = readRect(xtermBox.value)
  const statusEl = status.value?.$el || status.value
  let statusRect = statusVisible.value ? readRect(statusEl) : null
  // 状态窗口在右侧或隐藏时，方向 Pad 仍以终端区底边为下界（状态窗口不在终端下方）。
  if ((statusRight.value || !statusVisible.value) && xtermRect) {
    statusRect = { ...xtermRect, top: xtermRect.bottom }
  }
  // padGeometry 统一按视口绝对坐标计算，并返回可直接用于 CSS right/bottom 的偏移量。
  return padGeometry({
    bodyRect,
    xtermRect,
    statusRect,
    config: configStore.padConfig,
    directions: directions.value,
    hasActiveSession: !!activeSessionId.value,
  })
})

let rectObserver = null
let rectRaf = 0
let positionPollTimer = null
let lastBodyRectKey = ''

function scheduleRelayout() {
  if (rectRaf) return
  rectRaf = requestAnimationFrame(() => {
    rectRaf = 0
    relayout()
  })
}

// RO 只感知尺寸变化，感知不到“容器整体下移但高度不变”的位置变化（顶部工具栏 auto 增高）。
// 低频轮询比对 bodyBox 的视口 rect：位置变了就 relayout()。条件放在轮询内部，enabled 动态生效。
function checkPositionChange() {
  if (!configStore.padConfig?.enabled) return
  const el = bodyBox.value
  if (!el || typeof el.getBoundingClientRect !== 'function') return
  const r = el.getBoundingClientRect()
  const key = `${r.left}|${r.top}|${r.right}|${r.bottom}`
  if (key !== lastBodyRectKey) {
    lastBodyRectKey = key
    relayout()
  }
}

onMounted(() => {
  relayout()
  // 首帧之后布局可能还在收敛（xterm fit / 字体到位）；再测一次兜底。
  nextTick(relayout)
  window.addEventListener('resize', relayout)
  if (typeof ResizeObserver !== 'undefined') {
    rectObserver = new ResizeObserver(() => {
      scheduleRelayout()
    })
    if (bodyBox.value) rectObserver.observe(bodyBox.value)
    if (xtermBox.value) rectObserver.observe(xtermBox.value)
    const statusEl = status.value?.$el || status.value
    if (statusEl) rectObserver.observe(statusEl)
  }
  // 位置变化侦测（方案 B）：250ms 轮询，捕捉“尺寸不变、位置变”的场景。
  positionPollTimer = setInterval(checkPositionChange, 250)
})
onUnmounted(() => {
  window.removeEventListener('resize', relayout)
  if (rectRaf) {
    cancelAnimationFrame(rectRaf)
    rectRaf = 0
  }
  rectObserver?.disconnect()
  rectObserver = null
  if (positionPollTimer) {
    clearInterval(positionPollTimer)
    positionPollTimer = null
  }
})

// 布局/会话变化后重新测量（状态栏高度拖动、标签切换、方向变化都可能影响几何）。
watch(
  () => [activeSessionId.value, panes.statusHeight, directions.value.length, configStore.padConfig, statusDisplay.value],
  async () => {
    await nextTick()
    relayout()
  },
  { deep: true },
)

/** 被拖的会话 id：优先读 dataTransfer，读不到就用共享的拖拽态。 */
function draggedId(e) {
  const fromTransfer = e.dataTransfer?.getData?.('text/plain')
  return fromTransfer || panes.draggingSessionId
}

function onDragOverBody(e) {
  e.preventDefault()
  dragOverBody.value = true
}

function onDragLeaveBody() {
  dragOverBody.value = false
}

function onDropBody(e) {
  e.preventDefault()
  dragOverBody.value = false
  const dragged = draggedId(e)
  panes.draggingSessionId = null
  if (!dragged) return
  panes.splitOut(dragged, props.paneId)
}

/**
 * 点 xterm 主体 = 让这栏的当前标签成为全局活动会话（底部命令行的发送目标），
 * 同时把键盘焦点交回底部命令行。
 * 用 activateTab 而不是直接改 sessionStore.activeSessionId —— 后者会绕过分栏状态，
 * 两处状态就不一致了。
 */
function onXtermClick(event) {
  // 上半屏（分屏历史窗）是普通 DOM 文本列表：点击 / 拖动选择都会冒泡到这里。
  // 一旦在这里抢焦点（requestCommandFocus）→ 焦点跑到命令行 → 选区立刻消失，
  // 于是根本复制不了（2026-12-14 实测）。点上半屏只是读历史，不改变焦点归属。
  if (event?.target?.closest?.('[data-testid="history-pane"]')) return
  if (props.paneId && pane.value?.activeTabId) {
    panes.activateTab(props.paneId, pane.value.activeTabId)
  }
  panes.requestCommandFocus()
}
</script>

<template>
  <div
    :data-testid="`pane-${paneId}`"
    class="flex min-h-0 min-w-0 flex-1 flex-col border-r border-[var(--pymud-ui-border)] last:border-r-0"
  >
    <div
      ref="bodyBox"
      :data-testid="`pane-body-${paneId}`"
      class="relative flex min-h-0 flex-1"
      :class="statusRight ? 'flex-row' : 'flex-col'"
      @dragover.prevent="onDragOverBody"
      @dragleave="onDragLeaveBody"
      @drop.prevent="onDropBody"
    >
      <div
        ref="xtermBox"
        :data-testid="`pane-xterm-${paneId}`"
        class="min-h-0 min-w-0 flex-1"
        @click="onXtermClick"
      >
        <TerminalView :session-id="activeSessionId" />
      </div>
      <template v-if="statusVisible">
        <Splitter
          :orientation="statusRight ? 'v' : 'h'"
          :data-testid="`status-splitter-${paneId}`"
          @start="startStatusResize"
          @delta="panes.setStatusHeight(panes.statusHeight - $event)"
        />
        <LinkedSessionStatus
          ref="status"
          :session-id="activeSessionId"
          :class="statusClass"
          :style="statusStyle"
        />
      </template>
      <DirectionPad
        v-if="pane?.activeTabId === sessionStore.activeSessionId"
        :session-id="pane.activeTabId"
        :geometry="geometry"
      />
      <!-- 拖到栏主体 → 在该栏右侧新开分栏，用一条竖线示意插入位置 -->
      <div
        v-if="dragOverBody"
        class="pointer-events-none absolute inset-y-0 right-0 w-0.5 bg-[var(--pymud-ui-accent)]"
      />
    </div>
    <SessionTabs :pane-id="paneId" />
  </div>
</template>
