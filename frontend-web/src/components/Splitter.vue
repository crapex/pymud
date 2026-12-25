<script setup>
import { onBeforeUnmount } from 'vue'

const props = defineProps({
  orientation: { type: String, default: 'v' },
  /**
   * 分隔线颜色（缺省用主题的 `--pymud-ui-surface-2`）。
   *
   * **什么时候要传**：分隔线压在**终端画布**上时 —— 画布背景由终端主题决定
   * （可能是 #282a36 这种深色），而 surface-2 是 #2d2d30 → 两者几乎同色 →
   * 分隔线**看不见**（分屏的上下两块边界就消失了）。这时传一个跟得上画布
   * 背景的颜色，例如 `--pymud-window-line`。
   *
   * 实现上落在**变量**上（不是 inline background）：这样 hover 的强调色
   * （`group-hover:bg-[var(--pymud-ui-accent)]`，特异性更高）依然能盖过它。
   */
  lineColor: { type: String, default: '' },
})
const emit = defineEmits(['start', 'delta', 'end'])
let previous = 0

function stop() {
  window.removeEventListener('mousemove', move)
  window.removeEventListener('mouseup', end)
}

function coordinate(event) {
  return props.orientation === 'v' ? event.clientX : event.clientY
}

function move(event) {
  const current = coordinate(event)
  emit('delta', current - previous)
  previous = current
}

function end() {
  stop()
  emit('end')
}

function start(event) {
  if (event.button !== 0) return
  event.preventDefault()
  stop()
  previous = coordinate(event)
  emit('start')
  window.addEventListener('mousemove', move)
  window.addEventListener('mouseup', end)
}

function onKeydown(event) {
  const keys = props.orientation === 'v' ? ['ArrowLeft', 'ArrowRight'] : ['ArrowUp', 'ArrowDown']
  const direction = keys.indexOf(event.key)
  if (direction < 0) return
  event.preventDefault()
  emit('start')
  emit('delta', direction === 0 ? -10 : 10)
  emit('end')
}

onBeforeUnmount(stop)
</script>

<template>
  <div
    :data-testid="`splitter-${orientation}`"
    role="separator"
    tabindex="0"
    :aria-orientation="orientation === 'v' ? 'vertical' : 'horizontal'"
    :aria-label="orientation === 'v' ? '调整宽度' : '调整高度'"
    class="relative group shrink-0"
    :class="orientation === 'v' ? 'w-1 cursor-col-resize' : 'h-1 cursor-row-resize'"
    @mousedown="start"
    @keydown="onKeydown"
  >
    <span
      class="absolute bg-[var(--pymud-ui-surface-2)] transition-colors group-hover:bg-[var(--pymud-ui-accent)] group-focus-visible:bg-[var(--pymud-ui-accent)]"
      :class="orientation === 'v' ? 'left-1/2 top-0 h-full w-px -translate-x-1/2' : 'left-0 top-1/2 w-full h-px -translate-y-1/2'"
      :style="lineColor ? { '--pymud-ui-surface-2': lineColor } : undefined"
    />
  </div>
</template>
