<script setup>
// 单个分栏 = xterm 终端 + 状态窗口 + 标签条（竖排）。
//
// 分栏主体（xterm + 状态区）也是拖放的落点：把标签拖到这里 → 在该栏**右侧**
// 新开一个并排分栏（VS Code 的分栏手感），拖拽经过时显示一条竖直插入指示条。
import { computed, ref } from 'vue'
import { usePanesStore } from '../stores/panes.js'
import SessionTabs from './SessionTabs.vue'
import XtermView from './XtermView.vue'
import LinkedSessionStatus from './LinkedSessionStatus.vue'
import Splitter from './Splitter.vue'

const props = defineProps({
  paneId: { type: String, required: true },
})

// 分栏宽度：flex-1 等宽 + min-w-0 —— flex 子项默认 min-width:auto，
// 不加会被 xterm 内容撑破，宽度计算溢出、fit() 报错。

const panes = usePanesStore()
const pane = computed(() => panes.panes.find((p) => p.id === props.paneId) || null)
// 状态窗口跟随的是「该栏当前标签」，不是全局活动会话 —— 多栏并行时两者可能不同
const activeSessionId = computed(() => pane.value?.activeTabId || null)

const dragOverBody = ref(false)
const status = ref(null)

function startStatusResize() {
  if (panes.statusHeight === 0) panes.setStatusHeight(status.value?.$el.offsetHeight || 40)
}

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
function onXtermClick() {
  if (props.paneId && pane.value?.activeTabId) {
    panes.activateTab(props.paneId, pane.value.activeTabId)
  }
  panes.requestCommandFocus()
}
</script>

<template>
  <div
    :data-testid="`pane-${paneId}`"
    class="flex min-h-0 min-w-0 flex-1 flex-col border-r border-[#3c3c3c] last:border-r-0"
  >
    <div
      :data-testid="`pane-body-${paneId}`"
      class="relative flex min-h-0 flex-1 flex-col"
      @dragover.prevent="onDragOverBody"
      @dragleave="onDragLeaveBody"
      @drop.prevent="onDropBody"
    >
      <div
        :data-testid="`pane-xterm-${paneId}`"
        class="min-h-0 flex-1"
        @click="onXtermClick"
      >
        <XtermView :session-id="activeSessionId" />
      </div>
      <Splitter
        orientation="h"
        :data-testid="`status-splitter-${paneId}`"
        @start="startStatusResize"
        @delta="panes.setStatusHeight(panes.statusHeight - $event)"
      />
      <LinkedSessionStatus
        ref="status"
        :session-id="activeSessionId"
        class="min-h-0 shrink-0 overflow-y-auto"
        :style="panes.statusHeight > 0 ? { height: panes.statusHeight + 'px' } : {}"
      />
      <!-- 拖到栏主体 → 在该栏右侧新开分栏，用一条竖线示意插入位置 -->
      <div
        v-if="dragOverBody"
        class="pointer-events-none absolute inset-y-0 right-0 w-0.5 bg-[#007acc]"
      />
    </div>
    <SessionTabs :pane-id="paneId" />
  </div>
</template>
