<script setup>
// 字号设置弹窗：步进输入框（− / 可直接输入数字 / +）。
//
// 范围 6–20px、默认 14；输入框在回车 / 失焦时提交，空值或非数字回退当前值，
// 越界钳制到边界。输入框固定 16px 字号，避免 iOS Safari 聚焦时自动放大页面。
import { computed, ref, watch } from 'vue'
import {
  TERM_FONT_SIZE_DEFAULT,
  TERM_FONT_SIZE_MAX,
  TERM_FONT_SIZE_MIN,
  normalizeTermFontSize,
  selectTermFontSize,
  stepTermFontSize,
  termFontSize,
} from '../termFont.js'

const props = defineProps({ modelValue: { type: Boolean, default: false } })
const emit = defineEmits(['update:modelValue'])

const draft = ref(String(termFontSize.value))
const inputRef = ref(null)

const visible = computed({
  get: () => props.modelValue,
  set: (value) => emit('update:modelValue', value),
})

const atMin = computed(() => termFontSize.value <= TERM_FONT_SIZE_MIN)
const atMax = computed(() => termFontSize.value >= TERM_FONT_SIZE_MAX)

function syncDraft() {
  draft.value = String(termFontSize.value)
}

watch(termFontSize, syncDraft)
watch(
  () => props.modelValue,
  (open) => {
    if (open) syncDraft()
  },
)

/** 提交输入框草稿：合法则取整钳制后应用，否则回退当前值。 */
function commitDraft() {
  const raw = String(draft.value ?? '').trim()
  if (raw === '') {
    syncDraft()
    return false
  }
  const value = Number(raw)
  if (!Number.isFinite(value)) {
    syncDraft()
    return false
  }
  selectTermFontSize(normalizeTermFontSize(value, termFontSize.value))
  syncDraft()
  return true
}

function step(delta) {
  commitDraft()
  stepTermFontSize(delta)
  syncDraft()
}

function reset() {
  selectTermFontSize(TERM_FONT_SIZE_DEFAULT)
  syncDraft()
}

function onInput(event) {
  draft.value = event.target.value
}

function onKeydown(event) {
  if (event.isComposing) return
  if (event.key === 'ArrowUp') {
    event.preventDefault()
    step(1)
  } else if (event.key === 'ArrowDown') {
    event.preventDefault()
    step(-1)
  } else if (event.key === 'Enter') {
    event.preventDefault()
    commitDraft()
  } else if (event.key === 'Escape') {
    syncDraft()
    visible.value = false
  }
}
</script>

<template>
  <el-dialog
    v-model="visible"
    data-testid="font-size-dialog"
    title="字号"
    width="min(360px, calc(100vw - 24px))"
    :close-on-click-modal="true"
  >
    <div class="font-size-panel">
      <div class="font-size-stepper">
        <button
          type="button"
          class="font-size-step"
          data-testid="font-size-dec"
          aria-label="减小字号"
          :disabled="atMin"
          @click="step(-1)"
        >
          −
        </button>
        <input
          ref="inputRef"
          class="font-size-input"
          data-testid="font-size-input"
          type="text"
          inputmode="numeric"
          aria-label="字号"
          :value="draft"
          @input="onInput"
          @blur="commitDraft"
          @keydown="onKeydown"
        />
        <span class="font-size-unit">px</span>
        <button
          type="button"
          class="font-size-step"
          data-testid="font-size-inc"
          aria-label="增大字号"
          :disabled="atMax"
          @click="step(1)"
        >
          +
        </button>
      </div>
      <p class="font-size-hint" data-testid="font-size-range">
        范围 {{ TERM_FONT_SIZE_MIN }}–{{ TERM_FONT_SIZE_MAX }} px
      </p>
      <div class="font-size-actions">
        <button
          type="button"
          class="font-size-reset"
          data-testid="font-size-reset"
          @click="reset"
        >
          恢复默认（{{ TERM_FONT_SIZE_DEFAULT }} px）
        </button>
      </div>
    </div>
  </el-dialog>
</template>

<style scoped>
.font-size-panel {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
}
.font-size-stepper {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
}
.font-size-step {
  width: 44px;
  height: 44px;
  border: 1px solid var(--pymud-ui-border, #3c3c3c);
  border-radius: 4px;
  background: var(--pymud-ui-surface-2, #2d2d30);
  color: var(--pymud-ui-fg, #d4d4d4);
  font-size: 20px;
  line-height: 1;
  cursor: pointer;
}
.font-size-step:hover:not(:disabled) {
  background: var(--pymud-window-hover, #2a2d2e);
}
.font-size-step:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
.font-size-input {
  width: 64px;
  height: 44px;
  border: 1px solid var(--pymud-ui-border, #3c3c3c);
  border-radius: 4px;
  background: var(--pymud-window-bg, #1e1e1e);
  color: var(--pymud-ui-fg, #d4d4d4);
  text-align: center;
  /* 固定 16px：iOS Safari 对小于 16px 的输入框聚焦会自动放大页面 */
  font-size: 16px;
}
.font-size-unit {
  min-width: 1.5em;
  color: var(--pymud-ui-dim, #858585);
  font-size: var(--pymud-ui-font-size-sm, 12px);
}
.font-size-hint {
  margin: 0;
  color: var(--pymud-ui-dim, #858585);
  font-size: var(--pymud-ui-font-size-xs, 11px);
}
.font-size-reset {
  padding: 4px 10px;
  border: 1px solid var(--pymud-ui-border, #3c3c3c);
  border-radius: 4px;
  background: transparent;
  color: var(--pymud-ui-fg, #d4d4d4);
  font-size: var(--pymud-ui-font-size-sm, 12px);
  cursor: pointer;
}
.font-size-reset:hover {
  background: var(--pymud-window-hover, #2a2d2e);
}
</style>
