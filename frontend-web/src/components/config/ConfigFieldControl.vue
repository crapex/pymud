<script setup>
// 按类型选控件的**通用**输入组件：bool / int / float / enum / 联合类型 / 文本。
//
// 值本身由父组件持有——本组件只负责「显示什么控件」和「把用户输入抛回去」。
//
// ⚠ 文本类控件必须走**本地草稿**：`:model-value` 直接绑服务端值时，
// Vue 每次重渲染都会把 DOM 里的输入内容**回滚**成服务端值（打字打不进去）。
// 所以文本框用 v-model 绑本地草稿、失焦（change）时才提交；开关 / 数字 /
// 下拉是「点一下就定值」的控件，直接提交即可。
//
// **特殊控件**由后端在 schema 里声明（``field.widget``）：
// 目前只有 ``ansi_color`` —— ANSI 样式字段（terminal.info_style 等）用颜色
// 选择器，控件自动生成转义序列（见 ConfigAnsiColor.vue）。
import { computed, onMounted, ref, watch } from 'vue'

import ConfigAnsiColor from './ConfigAnsiColor.vue'
import ConfigColorPicker from './ConfigColorPicker.vue'
import { normalizeNumericValue, precisionOfStep } from './numericField.js'
import { useConfigStore } from '../../stores/config.js'
import { resolveTheme } from '../../terminalTheme.js'

const props = defineProps({
  // 字段描述（后端给的 fields / item_fields 之一）
  field: { type: Object, required: true },
  modelValue: { type: [String, Number, Boolean, Array, Object], default: '' },
  size: { type: String, default: '' },
  placeholder: { type: String, default: '' },
  inputId: { type: String, default: '' },
  disabled: { type: Boolean, default: false },
})
const emit = defineEmits(['update:modelValue'])

const config = useConfigStore()

// 主题预设目录（GET /styles/themes）：主题下拉的预览要用它渲染色板。
// 放 onMounted 而不是 setup —— setup 里发请求是副作用，且每个字段控件实例
// 都会执行一次；action 本身幂等（已加载则直接返回），但仍不该在 setup 里触发。
onMounted(() => {
  config.loadThemeCatalog?.().catch(() => {})
})

// 本地草稿：用户正在编辑的内容
const draft = ref(props.modelValue)
watch(() => props.modelValue, (value) => { draft.value = value })

const isSecret = computed(() => !!props.field.secret)
const isUnion = computed(() => props.field.type === 'union')
const options = computed(() => props.field.options || [])
const isAnsiColor = computed(() => props.field.widget === 'ansi_color')
const isColor = computed(() => props.field.widget === 'color')
const isThemeSelect = computed(() => props.field.widget === 'terminal_theme')
const numberPrecision = computed(() =>
  props.field.type === 'int' ? 0 : precisionOfStep(props.field.step) ?? undefined,
)

const BLINK_OPTIONS = [
  { value: 'bold', label: '粗体' },
  { value: 'italic', label: '斜体' },
  { value: 'underline', label: '下划线' },
  { value: 'double_underline', label: '双下划线' },
]

function themePreview(name) {
  const t = resolveTheme(name, config.terminalThemeCustom, config.themeCatalog)
  return t
}


// 开关 / 数字 / 下拉：点一下就定值，直接提交
function commitNumber(value) {
  const next = normalizeNumericValue(value, {
    min: props.field.min,
    max: props.field.max,
    step: props.field.step,
    fallback: props.field.default ?? props.modelValue,
  })
  draft.value = next
  emit('update:modelValue', next)
}

function commitNow(value) {
  draft.value = value
  emit('update:modelValue', value)
}

// 文本：失焦（或回车）才提交
function commitOnBlur(value) {
  emit('update:modelValue', value)
}
</script>

<template>
  <ConfigAnsiColor
    v-if="isAnsiColor"
    :field="field"
    :model-value="modelValue"
    :disabled="disabled"
    @update:model-value="(v) => commitNow(v)"
  />
  <ConfigColorPicker
    v-else-if="isColor"
    :model-value="String(modelValue ?? '')"
    :disabled="disabled"
    @update:model-value="(v) => commitOnBlur(v)"
  />
  <div v-else-if="isThemeSelect" class="theme-select">
    <el-select
      :model-value="draft"
      :size="size || undefined"
      :disabled="disabled"
      @update:model-value="(v) => commitNow(v)"
    >
      <el-option v-for="opt in options" :key="String(opt)" :label="(config.themeCatalog?.themes?.[opt]?.label) || String(opt)" :value="opt">
        <div class="theme-opt">
          <span class="theme-opt__swatches">
            <span class="theme-opt__swatch" :style="{ background: themePreview(opt).background, borderColor: themePreview(opt).foreground }"></span>
            <span class="theme-opt__swatch" :style="{ background: themePreview(opt).foreground }"></span>
            <span class="theme-opt__swatch" :style="{ background: themePreview(opt).red }"></span>
            <span class="theme-opt__swatch" :style="{ background: themePreview(opt).green }"></span>
            <span class="theme-opt__swatch" :style="{ background: themePreview(opt).blue }"></span>
            <span class="theme-opt__swatch" :style="{ background: themePreview(opt).yellow }"></span>
            <span class="theme-opt__swatch" :style="{ background: themePreview(opt).magenta }"></span>
            <span class="theme-opt__swatch" :style="{ background: themePreview(opt).cyan }"></span>
          </span>
          <span>{{ (config.themeCatalog?.themes?.[opt]?.label) || String(opt) }}</span>
        </div>
      </el-option>
    </el-select>
    <div class="theme-select__preview" :style="{ background: themePreview(String(draft || 'default')).background, color: themePreview(String(draft || 'default')).foreground, borderColor: themePreview(String(draft || 'default')).foreground + '40' }">
      <span>示例文字 Aa 123</span>
      <span class="theme-select__samples">
        <span :style="{ color: themePreview(String(draft || 'default')).red }">red</span>
        <span :style="{ color: themePreview(String(draft || 'default')).green }">green</span>
        <span :style="{ color: themePreview(String(draft || 'default')).blue }">blue</span>
        <span :style="{ color: themePreview(String(draft || 'default')).brightYellow }">yellow</span>
      </span>
    </div>
    <div v-if="String(draft) === 'custom'" class="theme-select__hint">当前为自定义主题：16 色与前景/背景由下方“自定义主题”配置决定。</div>
  </div>
  <el-switch
    v-else-if="field.type === 'bool'"
    :model-value="draft"
    :disabled="disabled"
    @update:model-value="(v) => commitNow(v)"
  />
  <el-input-number
    v-else-if="field.type === 'int' || field.type === 'float'"
    :model-value="draft"
    :size="size || undefined"
    :disabled="disabled"
    :min="field.min"
    :max="field.max"
    :step="field.step ?? 1"
    :precision="numberPrecision"
    controls-position="right"
    @update:model-value="(v) => commitNumber(v)"
  />
  <el-select
    v-else-if="field.type === 'enum'"
    :model-value="draft"
    :size="size || undefined"
    :disabled="disabled"
    @update:model-value="(v) => commitNow(v)"
  >
    <el-option v-for="opt in options" :key="String(opt)" :label="String(opt)" :value="opt" />
  </el-select>
  <el-input
    v-else-if="isUnion"
    v-model="draft"
    type="textarea"
    :rows="2"
    :id="inputId || undefined"
    :size="size || undefined"
    :disabled="disabled"
    :placeholder="placeholder || (field.optional ? '留空表示不设置；多行表示多个脚本' : '')"
    @change="(v) => commitOnBlur(v)"
  />
  <el-input
    v-else
    v-model="draft"
    :id="inputId || undefined"
    :size="size || undefined"
    :disabled="disabled"
    :type="isSecret ? 'password' : 'text'"
    :show-password="isSecret"
    :placeholder="placeholder || (isSecret ? '留空则不修改（不回显）' : '')"
    clearable
    @change="(v) => commitOnBlur(v)"
  />
</template>


<style scoped>
.theme-select { display:flex; flex-direction:column; gap:8px; max-width: 520px; }
.theme-opt { display:flex; align-items:center; gap:8px; }
.theme-opt__swatches { display:inline-flex; gap:2px; flex: 0 0 auto; }
.theme-opt__swatch { width:12px; height:12px; border-radius:2px; border: 1px solid var(--pymud-ui-border); display:inline-block; }
.theme-select__preview { border: 1px solid var(--pymud-ui-border); border-radius:4px; padding:8px 10px; font-size:12px; display:flex; justify-content:space-between; gap:10px; }
.theme-select__samples { display:inline-flex; gap:8px; }
.theme-select__hint { font-size:12px; color: var(--pymud-ui-dim-2); }
</style>
