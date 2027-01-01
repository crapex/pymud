<script setup>
// 会话筛选下拉菜单（按钮 + 弹出菜单，非原生 select/ComboBox）。
// 右侧面板标题栏与广播历史弹窗共用；空串 modelValue 表示「全部会话」。
import { computed, onBeforeUnmount, ref, watch } from 'vue'

const props = defineProps({
  modelValue: { type: String, default: '' },
  sessions: { type: Array, default: () => [] },
  testId: { type: String, default: 'session-filter' },
  title: { type: String, default: '按会话筛选' },
  allLabel: { type: String, default: '全部会话' },
  align: { type: String, default: 'right' }, // 菜单对齐：right / left
})
const emit = defineEmits(['update:modelValue'])

const open = ref(false)
const root = ref(null)

const options = computed(() => {
  const list = [{ value: '', label: props.allLabel }]
  const seen = new Set([''])
  for (const raw of Array.isArray(props.sessions) ? props.sessions : []) {
    const name = typeof raw === 'string' ? raw.trim() : ''
    if (!name || seen.has(name)) continue
    seen.add(name)
    list.push({ value: name, label: name })
  }
  const current = typeof props.modelValue === 'string' ? props.modelValue.trim() : ''
  if (current && !seen.has(current)) {
    list.push({ value: current, label: current })
  }
  return list
})

const selectedLabel = computed(() => {
  const current = typeof props.modelValue === 'string' ? props.modelValue.trim() : ''
  return current || props.allLabel
})

function toggle() {
  open.value = !open.value
}

function select(value) {
  emit('update:modelValue', value || '')
  open.value = false
}

function onDocMouseDown(event) {
  const el = root.value
  if (el && event?.target && typeof el.contains === 'function' && el.contains(event.target)) return
  open.value = false
}

function onKeydown(event) {
  if (event.key !== 'Escape') return
  open.value = false
}

function bindListeners(on) {
  if (typeof document === 'undefined') return
  if (on) {
    document.addEventListener('mousedown', onDocMouseDown)
    window.addEventListener('keydown', onKeydown)
  } else {
    document.removeEventListener('mousedown', onDocMouseDown)
    window.removeEventListener('keydown', onKeydown)
  }
}

watch(open, (value) => bindListeners(!!value))
onBeforeUnmount(() => bindListeners(false))
</script>

<template>
  <div ref="root" class="relative min-w-0 max-w-[128px]">
    <button
      type="button"
      :data-testid="`${testId}-trigger`"
      class="flex w-full min-w-0 items-center gap-1 px-0 py-0 pymud-ui-text-2xs hover:text-[var(--pymud-ui-fg)]"
      :class="modelValue ? 'text-[var(--pymud-ui-fg)]' : 'text-[var(--pymud-ui-dim)]'"
      :title="`${title}：${selectedLabel}`"
      :aria-label="`${title}：${selectedLabel}`"
      aria-haspopup="menu"
      :aria-expanded="open ? 'true' : 'false'"
      @click="toggle"
    >
      <span class="min-w-0 truncate">{{ selectedLabel }}</span>
      <span class="ml-auto shrink-0" aria-hidden="true">▾</span>
    </button>
    <div
      v-if="open"
      :data-testid="`${testId}-menu`"
      role="menu"
      class="absolute top-full z-30 mt-1 min-w-40 max-w-[240px] border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] py-1 shadow-lg"
      :class="align === 'left' ? 'left-0' : 'right-0'"
    >
      <button
        v-for="option in options"
        :key="option.value || '__all__'"
        type="button"
        role="menuitemradio"
        :aria-checked="option.value === modelValue"
        :data-testid="`${testId}-option-${option.value || 'all'}`"
        class="flex w-full items-center gap-2 px-2 py-1 text-left pymud-ui-text-sm hover:bg-[var(--pymud-window-hover)]"
        @click="select(option.value)"
      >
        <span class="w-3 shrink-0" aria-hidden="true">{{ option.value === modelValue ? '✓' : '' }}</span>
        <span class="min-w-0 truncate">{{ option.label }}</span>
      </button>
    </div>
  </div>
</template>
