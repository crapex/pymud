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
/** 当前拖动的指针 id；null = 空闲。用 Pointer Events 兼容鼠标/触摸/触控笔。 */
let activePointer = null

function stop() {
  window.removeEventListener('pointermove', move)
  window.removeEventListener('pointerup', end)
  window.removeEventListener('pointercancel', end)
  activePointer = null
}

function coordinate(event) {
  return props.orientation === 'v' ? event.clientX : event.clientY
}

function move(event) {
  // 只跟随起始指针；多指时忽略其它手指的移动
  if (event.pointerId !== activePointer) return
  const current = coordinate(event)
  emit('delta', current - previous)
  previous = current
}

function end(event) {
  if (event && event.pointerId !== undefined && event.pointerId !== activePointer) return
  stop()
  emit('end')
}

function start(event) {
  // 只认主指针（第二根手指按下不重启拖动）
  if (event.isPrimary === false) return
  if (activePointer !== null) return
  // 鼠标只认左键；触摸/触控笔按键语义不同，不按 button 过滤
  if (event.pointerType === 'mouse' && event.button !== 0) return
  event.preventDefault()
  activePointer = event.pointerId ?? 0
  previous = coordinate(event)
  emit('start')
  // 监听 window：指针拖出分隔条（或移出窗口边缘）也能继续跟手
  window.addEventListener('pointermove', move)
  window.addEventListener('pointerup', end)
  window.addEventListener('pointercancel', end)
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
    class="relative group shrink-0 select-none touch-none"
    :class="orientation === 'v' ? 'w-1 cursor-col-resize' : 'h-1 cursor-row-resize'"
    @pointerdown="start"
    @keydown="onKeydown"
  >
    <!--
      触摸命中区：可见分隔线只有 4px（w-1/h-1），指尖难以命中。在粗指针
      （触屏）设备上向两侧/上下各扩 6px（总 16px）；布局尺寸与视觉线不变，
      鼠标环境不扩大，避免遮挡相邻终端文本的选区操作。
    -->
    <span
      aria-hidden="true"
      :data-testid="`splitter-hit-${orientation}`"
      class="absolute"
      :class="orientation === 'v'
        ? 'inset-y-0 left-0 right-0 [@media(pointer:coarse)]:-left-1.5 [@media(pointer:coarse)]:-right-1.5'
        : 'inset-x-0 top-0 bottom-0 [@media(pointer:coarse)]:-top-1.5 [@media(pointer:coarse)]:-bottom-1.5'"
    />
    <span
      class="absolute bg-[var(--pymud-ui-surface-2)] transition-colors group-hover:bg-[var(--pymud-ui-accent)] group-focus-visible:bg-[var(--pymud-ui-accent)]"
      :class="orientation === 'v' ? 'left-1/2 top-0 h-full w-px -translate-x-1/2' : 'left-0 top-1/2 w-full h-px -translate-y-1/2'"
      :style="lineColor ? { '--pymud-ui-surface-2': lineColor } : undefined"
    />
  </div>
</template>
