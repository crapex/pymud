<script setup>
import { onBeforeUnmount } from 'vue'

const props = defineProps({
  orientation: { type: String, default: 'v' },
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
    />
  </div>
</template>
