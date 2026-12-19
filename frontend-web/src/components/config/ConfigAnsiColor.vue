<script setup>
// ANSI 样式字段的「颜色选择器」控件：选前景色 / 背景色 → 自动生成 ANSI 转义序列。
//
// 存储格式不变（与后端 ``StyleSettings`` 的默认值一致）：
//   背景 `\x1b[48;5;Nm` + 前景 `\x1b[38;5;Nm`（N = xterm 256 色调色板索引）。
// 这些序列被原样拼进终端文本、由 xterm 解析——控件只负责「选色 → 转义码」。
//
// 后端在 schema 里用 ``widget: "ansi_color"`` 声明「这个字段用颜色控件」，
// 前端不硬编码具体配置项（见 pymud/AGENTS.md「配置页契约」）。
//
// 旧配置里可能有非 256 色写法（16 色 / 真彩）：那种值**认不出来**，
// 控件退回「原始文本」编辑，绝不悄悄改写用户已有的序列。
import { computed, ref, watch } from 'vue'

import {
  XTERM256_PALETTE,
  ansiToReadable,
  buildAnsiStyle,
  parseAnsiStyle,
  xterm256ToHex,
} from '../../utils/ansiStyle.js'

const props = defineProps({
  field: { type: Object, default: () => ({}) },
  modelValue: { type: String, default: '' },
  disabled: { type: Boolean, default: false },
})
const emit = defineEmits(['update:modelValue'])

// 正在编辑前景色还是背景色
const target = ref('fg')
const bg = ref(null)
const fg = ref(null)
// 认不出的原始序列 → 走文本编辑
const rawMode = ref(false)
const rawDraft = ref('')
const pickerOpen = ref(false)

function sync(text) {
  const parsed = parseAnsiStyle(text)
  bg.value = parsed.bg
  fg.value = parsed.fg
  rawDraft.value = parsed.raw
  rawMode.value = !!parsed.raw && !parsed.recognized
}

watch(() => props.modelValue, sync, { immediate: true })

function commit() {
  if (rawMode.value) {
    emit('update:modelValue', rawDraft.value)
    return
  }
  emit('update:modelValue', buildAnsiStyle({ bg: bg.value, fg: fg.value }))
}

function pickColor(index) {
  if (props.disabled || rawMode.value) return
  if (target.value === 'fg') fg.value = index
  else bg.value = index
  commit()
  pickerOpen.value = false
}

function openPicker(which) {
  if (props.disabled) return
  target.value = which
  pickerOpen.value = !pickerOpen.value || target.value !== which
  if (target.value === which) pickerOpen.value = true
}

function togglePicker(which) {
  if (props.disabled) return
  if (pickerOpen.value && target.value === which) {
    pickerOpen.value = false
    return
  }
  target.value = which
  pickerOpen.value = true
}

function clear(which) {
  if (props.disabled || rawMode.value) return
  if (which === 'fg') fg.value = null
  else bg.value = null
  commit()
}

function commitRaw() {
  if (props.disabled) return
  emit('update:modelValue', rawDraft.value)
}

const currentColors = computed(() => ({
  fg: fg.value === null ? null : xterm256ToHex(fg.value),
  bg: bg.value === null ? null : xterm256ToHex(bg.value),
}))

const previewStyle = computed(() => ({
  color: currentColors.value.fg || '',
  backgroundColor: currentColors.value.bg || '',
}))

const generatedText = computed(() => ansiToReadable(props.modelValue || ''))
</script>

<template>
  <div class="ansi-color" :data-testid="`ansi-color-${field.name || 'style'}`">
    <!-- 当前颜色 + 目标切换：点击前景/背景弹出色板 -->
    <div class="ansi-color__bar">
      <button
        type="button"
        class="ansi-color__chip"
        :class="{ 'is-active': target === 'fg' && pickerOpen }"
        data-testid="ansi-color-chip-fg"
        :disabled="disabled"
        @click="togglePicker('fg')"
      >
        <span class="ansi-color__chip-label">前景</span>
        <span
          class="ansi-color__chip-color"
          :style="{ background: currentColors.fg || 'transparent' }"
        ></span>
      </button>
      <button
        type="button"
        class="ansi-color__chip"
        :class="{ 'is-active': target === 'bg' && pickerOpen }"
        data-testid="ansi-color-chip-bg"
        :disabled="disabled"
        @click="togglePicker('bg')"
      >
        <span class="ansi-color__chip-label">背景</span>
        <span
          class="ansi-color__chip-color"
          :style="{ background: currentColors.bg || 'transparent' }"
        ></span>
      </button>
      <span class="ansi-color__hint">
        {{ pickerOpen ? (target === 'fg' ? '正在选：前景色' : '正在选：背景色') : '点击前景/背景选择颜色' }}
      </span>
    </div>

    <!-- 原始序列（认不出来时才出现）：直接编辑转义码 -->
    <div v-if="rawMode" class="ansi-color__raw">
      <el-input
        :model-value="rawDraft"
        size="small"
        data-testid="ansi-color-raw"
        :disabled="disabled"
        placeholder="ANSI 序列（无法识别为 256 色，请手工编辑）"
        @change="(v) => { rawDraft = v; commitRaw() }"
      />
    </div>

    <!-- 256 色调色板（点击前景/背景后弹出，选中后自动关闭） -->
    <div v-else-if="pickerOpen" class="ansi-color__palette" data-testid="ansi-color-palette">
      <button
        v-for="(hex, index) in XTERM256_PALETTE"
        :key="index"
        type="button"
        class="ansi-color__cell"
        :style="{ background: hex }"
        :title="`${index} · ${hex}`"
        :data-testid="`ansi-color-cell-${index}`"
        :disabled="disabled"
        @click="pickColor(index)"
      ></button>
    </div>

    <div class="ansi-color__foot">
      <button
        type="button"
        class="ansi-color__clear"
        data-testid="ansi-color-clear"
        :disabled="disabled || rawMode"
        @click="clear(target); pickerOpen = false"
      >
        清除{{ target === 'fg' ? '前景色' : '背景色' }}
      </button>
      <span class="ansi-color__preview" data-testid="ansi-color-preview" :style="previewStyle">
        示例文字 Aa 123
      </span>
      <code class="ansi-color__ansi" data-testid="ansi-color-ansi">{{ generatedText }}</code>
    </div>
  </div>
</template>

<style scoped>
.ansi-color {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-width: 520px;
}
.ansi-color__bar {
  display: flex;
  align-items: center;
  gap: 8px;
}
.ansi-color__chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 8px;
  border: 1px solid var(--pymud-ui-border);
  background: var(--pymud-ui-surface);
  color: var(--pymud-ui-dim-2);
  font-size: 12px;
  cursor: pointer;
}
.ansi-color__chip.is-active {
  border-color: var(--pymud-ui-accent-2);
  color: var(--pymud-ui-fg-strong);
}
.ansi-color__chip-color {
  display: inline-block;
  width: 14px;
  height: 14px;
  border: 1px solid var(--pymud-ui-border);
}
.ansi-color__hint {
  font-size: 12px;
  color: var(--pymud-ui-dim);
}
.ansi-color__palette {
  display: grid;
  grid-template-columns: repeat(16, 16px);
  gap: 2px;
  max-height: 190px;
  overflow-y: auto;
  padding: 4px;
  border: 1px solid var(--pymud-ui-border);
  background: var(--pymud-window-bg);
}
.ansi-color__cell {
  width: 16px;
  height: 16px;
  padding: 0;
  border: 1px solid rgba(0, 0, 0, 0.35);
  cursor: pointer;
}
.ansi-color__cell:hover {
  outline: 1px solid var(--pymud-ui-fg-strong);
}
.ansi-color__foot {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.ansi-color__clear {
  padding: 2px 8px;
  border: 1px solid var(--pymud-ui-border);
  background: var(--pymud-ui-surface);
  color: var(--pymud-ui-dim-2);
  font-size: 12px;
  cursor: pointer;
}
.ansi-color__clear:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.ansi-color__preview {
  padding: 2px 10px;
  border: 1px solid var(--pymud-ui-border);
  font-size: 13px;
  color: var(--pymud-ui-fg);
}
.ansi-color__ansi {
  font-size: 11px;
  color: var(--pymud-ui-dim-2);
  word-break: break-all;
}
</style>
