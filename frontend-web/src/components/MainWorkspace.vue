<script setup>
// 主工作区：**分栏容器**（横向排布若干分栏，VS Code 式标签 + 并排分栏）。
//
// 组件名保留 MainWorkspace —— tests/views/ 下 5 个 spec 都 stub 了它，
// 其中 HomeServiceMenu 还断言 [data-testid="MainWorkspace"] 的存在。
// 角色从「一个 xterm」变成「分栏工作区容器」：xterm 在 TerminalPane / XtermView 里。
//
// 不变量：sessionStore.activeSessionId 恒等于「焦点栏的当前标签」。
// 两个方向都要有，且必须收敛：
//   1) 点标签 → panes.activateTab → 内部 setActive
//   2) 外部改 activeSessionId（工具栏下拉 / 订阅会话菜单 / 新建会话）
//      → 本组件的 watch → panes.ensureTab（幂等：焦点栏当前标签已经是它就直接返回）
// 第 2 条触发 ensureTab → 值没变 → 第 1 条链路的 watch 不再触发，最多多走一轮就停。
import { watch } from 'vue'
import { useSessionStore } from '../stores/session.js'
import { usePanesStore } from '../stores/panes.js'
import TerminalPane from './TerminalPane.vue'

const store = useSessionStore()
const panes = usePanesStore()

watch(
  () => store.activeSessionId,
  (sid) => {
    if (sid) panes.ensureTab(sid)
  },
  // immediate：挂载时若已有活动会话，立刻在焦点栏开标签（否则主窗口是空的）
  { immediate: true }
)
</script>

<template>
  <div class="flex h-full min-h-0 w-full overflow-hidden bg-[var(--pymud-window-bg)]">
    <TerminalPane v-for="pane in panes.panes" :key="pane.id" :pane-id="pane.id" />
  </div>
</template>
