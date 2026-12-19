<script setup>
// 通用筛选条：条件行（列 / 操作符 / 值）+ AND-OR 切换 + 应用 / 清空。
// 只产出 provider 无关的 DSL 对象，不认识 SQL。
import { computed, ref, watch } from 'vue'
import { tableLabels } from './labels.js'
import { numericKind } from './cellValue.js'

const UNARY_OPS = ['is_null', 'is_not_null']

const props = defineProps({
  modelValue: { type: Object, default: () => ({ logic: 'and', conditions: [] }) },
  columns: { type: Array, default: () => [] },
  locale: { type: String, default: 'zh' },
})
const emit = defineEmits(['update:modelValue', 'apply'])

const labels = computed(() => tableLabels(props.locale))
const spec = ref(clone(props.modelValue))

function clone(value) {
  const source = value || {}
  return {
    logic: source.logic === 'or' ? 'or' : 'and',
    conditions: (source.conditions || []).map(c => ({ ...c })),
  }
}

watch(
  () => props.modelValue,
  value => {
    if (JSON.stringify(clone(value)) !== JSON.stringify(spec.value)) spec.value = clone(value)
  },
)

function sync() {
  emit('update:modelValue', clone(spec.value))
}

function addCondition() {
  spec.value.conditions.push({ column: props.columns[0]?.name || '', op: 'contains', value: '' })
  sync()
}

function removeCondition(index) {
  spec.value.conditions.splice(index, 1)
  sync()
}

function setField(condition, field, value) {
  condition[field] = value
  sync()
}

function setLogic(logic) {
  spec.value.logic = logic
  sync()
}

function typeOf(name) {
  return props.columns.find(c => c.name === name)?.type
}

function coerce(column, value) {
  const kind = numericKind(typeOf(column), null)
  const text = String(value).trim()
  if (kind === 'i' && /^-?\d+$/.test(text)) return Number.parseInt(text, 10)
  if (kind === 'f' && Number.isFinite(Number(text))) return Number(text)
  return text
}

function usableConditions() {
  const out = []
  for (const condition of spec.value.conditions) {
    if (!condition.column || !condition.op) continue
    if (UNARY_OPS.includes(condition.op)) {
      out.push({ column: condition.column, op: condition.op })
      continue
    }
    if (condition.op === 'in') {
      const parts = String(condition.value ?? '').split(',').map(s => s.trim()).filter(Boolean)
      if (!parts.length) continue
      out.push({ column: condition.column, op: 'in', value: parts.map(p => coerce(condition.column, p)) })
      continue
    }
    if (condition.value === '' || condition.value === null || condition.value === undefined) continue
    out.push({ column: condition.column, op: condition.op, value: coerce(condition.column, condition.value) })
  }
  return out
}

function apply() {
  emit('apply', { logic: spec.value.logic, conditions: usableConditions() })
}

function clear() {
  spec.value = { logic: 'and', conditions: [] }
  sync()
  emit('apply', { logic: 'and', conditions: [] })
}

const showLikeHint = computed(() => spec.value.conditions.some(c => c.op === 'like'))
</script>

<template>
  <div class="border-b border-[var(--pymud-ui-border)] bg-[var(--pymud-ui-surface)] px-3 py-2 text-xs">
    <div class="flex flex-wrap items-center gap-2">
      <span class="text-[var(--pymud-ui-dim-2)]">{{ labels.filter }}</span>
      <button class="rounded border border-[var(--pymud-ui-border)] px-2 py-0.5 hover:bg-[var(--pymud-ui-surface-2)]" @click="setLogic('and')" :class="spec.logic === 'and' ? 'bg-[var(--pymud-window-selected)] text-[var(--pymud-ui-fg)]' : ''">{{ labels.logicAnd }}</button>
      <button class="rounded border border-[var(--pymud-ui-border)] px-2 py-0.5 hover:bg-[var(--pymud-ui-surface-2)]" @click="setLogic('or')" :class="spec.logic === 'or' ? 'bg-[var(--pymud-window-selected)] text-[var(--pymud-ui-fg)]' : ''">{{ labels.logicOr }}</button>
      <span class="flex-1"></span>
      <button class="rounded border border-[var(--pymud-ui-border)] px-2 py-0.5 hover:bg-[var(--pymud-ui-surface-2)]" @click="addCondition">{{ labels.addCondition }}</button>
      <button class="rounded border border-[var(--pymud-ui-border)] px-2 py-0.5 hover:bg-[var(--pymud-ui-surface-2)]" @click="clear">{{ labels.clearConditions }}</button>
      <button class="rounded border border-[var(--pymud-ui-accent)] px-2 py-0.5 text-[var(--pymud-ui-success)] hover:bg-[var(--pymud-ui-surface-2)]" @click="apply">{{ labels.applyFilter }}</button>
    </div>

    <div v-for="(condition, index) in spec.conditions" :key="index" class="mt-1 flex flex-wrap items-center gap-1">
      <select data-filter-column class="rounded border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-1 py-0.5 text-[var(--pymud-ui-fg)]" :value="condition.column" @change="setField(condition, 'column', $event.target.value)">
        <option v-for="column in columns" :key="column.name" :value="column.name">{{ column.name }}</option>
      </select>
      <select data-filter-op class="rounded border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-1 py-0.5 text-[var(--pymud-ui-fg)]" :value="condition.op" @change="setField(condition, 'op', $event.target.value)">
        <option v-for="(label, op) in labels.ops" :key="op" :value="op">{{ label }}</option>
      </select>
      <input
        v-if="!UNARY_OPS.includes(condition.op)"
        data-filter-value
        class="w-40 rounded border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-1 py-0.5 text-[var(--pymud-ui-fg)] outline-none focus:border-[var(--pymud-ui-accent)]"
        :placeholder="labels.valueLabel"
        :value="condition.value"
        @input="setField(condition, 'value', $event.target.value)"
        @keyup.enter="apply"
      />
      <button class="rounded px-1 text-[var(--pymud-ui-danger)] hover:bg-[var(--pymud-ui-surface-2)]" :title="labels.removeCondition" @click="removeCondition(index)">×</button>
    </div>

    <div v-if="showLikeHint" class="mt-1 text-[var(--pymud-ui-dim-2)]">{{ labels.likeHint }}</div>
  </div>
</template>
