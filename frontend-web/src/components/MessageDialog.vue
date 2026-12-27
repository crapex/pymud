<script setup>
// 全局消息弹窗：由 #message / #mess 触发的 mud.app.message.show 驱动。
//
// 单模态串行展示队列中的第一条；确定按钮 / 回车 / ESC 关闭当前后自动展示下一条。
// 正文按纯文本渲染（不解析 HTML / 链接），ANSI 控制序列先剥掉；换行保留。
import { computed, onBeforeUnmount, onMounted } from 'vue'
import { useMessageDialogStore } from '../stores/messageDialog.js'
import { stripAnsi } from '../utils/appMessage.js'

const store = useMessageDialogStore()
const current = computed(() => store.current)
const displayText = computed(() => stripAnsi(current.value?.text ?? ''))

function dismiss() {
  store.dismissCurrent()
}

function onVisibilityChange(visible) {
  if (!visible) dismiss()
}

function onKeydown(event) {
  if (!current.value) return
  if (event.key !== 'Enter' || event.isComposing || event.defaultPrevented) return
  const target = event.target
  // 焦点在确定按钮上时交给按钮原生 click，避免一次回车关掉两条
  if (
    target &&
    typeof target.closest === 'function' &&
    target.closest('[data-testid="message-dialog-ok"]')
  ) {
    return
  }
  event.preventDefault()
  dismiss()
}

onMounted(() => window.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => window.removeEventListener('keydown', onKeydown))
</script>

<template>
  <el-dialog
    v-if="current"
    :model-value="true"
    data-testid="app-message-dialog"
    :close-on-click-modal="false"
    :close-on-press-escape="true"
    width="min(520px, calc(100vw - 32px))"
    @update:model-value="onVisibilityChange"
  >
    <template #header>
      <span data-testid="message-dialog-title">{{ current.title }}</span>
    </template>
    <div
      data-testid="message-dialog-text"
      class="max-h-[60vh] overflow-y-auto whitespace-pre-wrap break-words"
    >{{ displayText }}</div>
    <template #footer>
      <el-button
        type="primary"
        data-testid="message-dialog-ok"
        autofocus
        @click="dismiss"
      >确定</el-button>
    </template>
  </el-dialog>
</template>
