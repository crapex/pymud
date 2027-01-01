<script setup>
// 分栏的标签条：一个分栏可以有多个会话标签，标签可跨栏拖动。
//
// 拖拽用 HTML5 drag & drop：
//   拖到某栏的标签条上 → 搬进那一栏（moveTab）
//   拖到某栏的主体上   → 在那一栏右侧新开一个并排分栏（splitOut，由 TerminalPane 处理）
import { computed, ref } from 'vue'
import { useSessionStore } from '../stores/session.js'
import { usePanesStore } from '../stores/panes.js'

const props = defineProps({
  paneId: { type: String, required: true },
})

const store = useSessionStore()
const panes = usePanesStore()

const pane = computed(() => panes.panes.find((p) => p.id === props.paneId) || null)
const tabs = computed(() => pane.value?.tabs || [])
const activeTabId = computed(() => pane.value?.activeTabId || null)
// 分栏后「本栏当前标签」和「全局活动会话」会分家：只有多栏时才有必要用蓝线标出后者。
const showGlobalMark = computed(() => panes.panes.length > 1)

// 悬停中的标签：拖拽经过时给出插入位置的视觉提示
const dragOverTabId = ref(null)

function labelOf(sid) {
  return store.sessions.find((s) => s.id === sid)?.label || sid
}

/** 被拖的会话 id：优先读 dataTransfer（浏览器里靠它跨元素传递），读不到就用共享的拖拽态。 */
function draggedId(e) {
  const fromTransfer = e.dataTransfer?.getData?.('text/plain')
  return fromTransfer || panes.draggingSessionId
}

function onClick(sid) {
  panes.activateTab(props.paneId, sid)
}

function onClose(sid) {
  panes.closeTab(props.paneId, sid)
}

function onDragStart(e, sid) {
  panes.draggingSessionId = sid
  try {
    e.dataTransfer?.setData?.('text/plain', sid)
  } catch {
    // 某些环境不支持 setData，忽略（共享拖拽态兜底）
  }
  if (e.dataTransfer) e.dataTransfer.effectAllowed = 'move'
}

function onDragEnd() {
  panes.draggingSessionId = null
  dragOverTabId.value = null
}

function onDragOver(e, sid) {
  e.preventDefault()
  dragOverTabId.value = sid
}

function onDragLeave() {
  dragOverTabId.value = null
}

function onDrop(e, sid) {
  e.preventDefault()
  // 标签条上的 drop 不该再冒泡到栏主体（那里是「另开分栏」）
  e.stopPropagation()
  const dragged = draggedId(e)
  dragOverTabId.value = null
  panes.draggingSessionId = null
  if (!dragged || dragged === sid) return
  panes.moveTab(dragged, props.paneId, tabs.value.indexOf(sid))
}

/** 落在标签条的空白处 → 追加到末尾 */
function onDropOnStrip(e) {
  e.preventDefault()
  const dragged = draggedId(e)
  panes.draggingSessionId = null
  if (!dragged) return
  panes.moveTab(dragged, props.paneId, tabs.value.length)
}
</script>

<template>
  <div
    :data-testid="`tabs-${paneId}`"
    class="pymud-ui-tab-height flex shrink-0 items-stretch overflow-x-auto border-t border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)]"
    @dragover.prevent
    @drop.prevent="onDropOnStrip"
    @dragleave="onDragLeave"
  >
    <div
      v-for="sid in tabs"
      :key="sid"
      :data-testid="`tab-${sid}`"
      draggable="true"
      class="group flex cursor-pointer items-center gap-1 border-r border-[var(--pymud-ui-border)] px-3 pymud-ui-text leading-none"
      :class="[
        sid === activeTabId ? 'bg-[var(--pymud-window-selected)] text-[var(--pymud-ui-fg)]' : 'text-[var(--pymud-ui-dim-2)] hover:bg-[var(--pymud-window-hover)]',
        dragOverTabId === sid ? 'border-l-2 border-l-[#007acc]' : '',
        showGlobalMark && sid === store.activeSessionId ? 'tab-global-active' : '',
      ]"
      @click="onClick(sid)"
      @dragstart="onDragStart($event, sid)"
      @dragend="onDragEnd"
      @dragover.prevent.stop="onDragOver($event, sid)"
      @dragleave="onDragLeave"
      @drop.prevent.stop="onDrop($event, sid)"
    >
      <span class="max-w-[10rem] truncate">{{ labelOf(sid) }}</span>
      <button
        :data-testid="`tab-close-${sid}`"
        class="ml-1 rounded px-1 leading-none text-[var(--pymud-ui-dim-2)] hover:bg-[var(--pymud-window-hover)] hover:text-[var(--pymud-ui-fg)]"
        :aria-label="`关闭标签 ${labelOf(sid)}`"
        @click.stop="onClose(sid)"
      >
        ×
      </button>
    </div>
  </div>
</template>

<style scoped>
/* 上边缘的 VS Code 蓝：把标签与状态窗口里同一个会话的 seq/state 连起来。 */
.tab-global-active {
  box-shadow: inset 0 2px 0 0 var(--pymud-ui-accent);
}
</style>
