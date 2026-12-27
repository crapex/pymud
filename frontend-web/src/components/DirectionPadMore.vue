<script setup>
// 「更多方向」下拉：非标准方向列表。只在有 extra 时渲染。
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useMudSocket } from '../composables/useMudSocket.js'

const props = defineProps({
  sessionId: { type: String, default: '' },
  items: { type: Array, default: () => [] },
})

const { sendCommand } = useMudSocket()
const open = ref(false)
const activeIndex = ref(-1)
const root = ref(null)

const hasItems = computed(() => Array.isArray(props.items) && props.items.length > 0)

function close() {
  open.value = false
  activeIndex.value = -1
}

function toggle() {
  open.value = !open.value
  if (!open.value) activeIndex.value = -1
}

function pick(code) {
  if (!code || !props.sessionId) {
    close()
    return
  }
  sendCommand(props.sessionId, code)
  close()
}

function onDocPointerDown(e) {
  if (!open.value) return
  const el = root.value
  if (el && e.target instanceof Node && el.contains(e.target)) return
  close()
}

function onKeydown(e) {
  if (!open.value) return
  if (e.key === 'Escape') {
    e.stopPropagation()
    e.preventDefault()
    close()
    return
  }
  if (!props.items.length) return
  if (e.key === 'ArrowDown') {
    e.preventDefault()
    activeIndex.value = (activeIndex.value + 1) % props.items.length
  } else if (e.key === 'ArrowUp') {
    e.preventDefault()
    activeIndex.value = (activeIndex.value - 1 + props.items.length) % props.items.length
  } else if (e.key === 'Enter') {
    if (activeIndex.value >= 0 && activeIndex.value < props.items.length) {
      e.preventDefault()
      pick(props.items[activeIndex.value])
    }
  }
}

watch(open, (v) => {
  if (v) {
    document.addEventListener('pointerdown', onDocPointerDown, true)
    document.addEventListener('keydown', onKeydown)
  } else {
    document.removeEventListener('pointerdown', onDocPointerDown, true)
    document.removeEventListener('keydown', onKeydown)
  }
})

onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', onDocPointerDown, true)
  document.removeEventListener('keydown', onKeydown)
})
</script>

<template>
  <div
    v-if="hasItems"
    ref="root"
    class="pad-more pointer-events-auto"
    data-testid="pad-more"
  >
    <button
      type="button"
      class="pad-more-trigger pointer-events-auto"
      data-testid="pad-more-trigger"
      :aria-expanded="open ? 'true' : 'false'"
      @click.stop="toggle"
    >
      ▾
    </button>
    <div
      v-if="open"
      class="pad-more-list pointer-events-auto"
      data-testid="pad-more-list"
    >
      <button
        v-for="(code, idx) in items"
        :key="code"
        type="button"
        class="pad-more-item pointer-events-auto"
        :class="{ 'is-active': idx === activeIndex }"
        :data-testid="`pad-more-item-${code}`"
        @click.stop="pick(code)"
        @mouseenter="activeIndex = idx"
      >
        {{ code }}
      </button>
    </div>
  </div>
</template>

<style scoped>
.pad-more {
  position: relative;
  display: inline-flex;
  /* 默认占三列基准宽，enter/out 内容扩张时压缩到 moreMin 为止。 */
  flex: 0 1 var(--pymud-pad-col-base, 24px);
  min-width: var(--pymud-pad-more-min, 24px);
  margin-left: auto;
}
.pad-more-trigger {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  min-width: 0;
  height: var(--pymud-pad-bar-height, 22px);
  padding: 0 0.428571em;
  font-size: var(--pymud-pad-label-font-size, var(--pymud-ui-font-size-xs, 11px));
  line-height: 1;
  font-family: var(--pymud-ui-font-family, system-ui, sans-serif);
  color: var(--pymud-ui-fg);
  background: var(--pymud-ui-surface-2);
  border: 1px solid var(--pymud-ui-border);
  border-radius: 4px;
  cursor: pointer;
}
.pad-more-trigger:hover {
  background: var(--pymud-ui-surface-2);
}
.pad-more-list {
  position: absolute;
  right: 0;
  bottom: calc(100% + 4px); /* 向上弹出，避免盖住 xterm 区 */
  min-width: 96px;
  max-height: 176px; /* 8 项左右可见，超出滚动 */
  overflow-y: auto;
  padding: 2px;
  background: var(--pymud-window-bg);
  border: 1px solid var(--pymud-ui-border);
  border-radius: 4px;
  box-shadow: 0 4px 10px rgba(0, 0, 0, 0.35);
  z-index: 20;
}
.pad-more-item {
  display: block;
  width: 100%;
  padding: 4px 8px;
  font-size: var(--pymud-ui-font-size-xs, 11px);
  font-family: var(--pymud-ui-font-family, system-ui, sans-serif);
  line-height: 1.2;
  text-align: left;
  color: var(--pymud-ui-fg);
  background: transparent;
  border: 0;
  border-left: 2px solid transparent;
  cursor: pointer;
}
.pad-more-item:hover,
.pad-more-item.is-active {
  background: var(--pymud-ui-surface-2);
  border-left-color: var(--pymud-ui-accent);
}
</style>
