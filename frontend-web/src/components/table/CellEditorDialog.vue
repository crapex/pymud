<script setup>
// 长文本单元格的独立编辑弹窗：解析规则与行内编辑共用 cellValue.js。
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { tableLabels } from './labels.js'
import { parseCellInput } from './cellValue.js'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  cell: { type: Object, default: null },
  column: { type: Object, default: null },
  locale: { type: String, default: 'zh' },
})
const emit = defineEmits(['update:modelValue', 'submit'])

const labels = computed(() => tableLabels(props.locale))
const draft = ref('')

watch(
  [() => props.modelValue, () => props.cell],
  ([open]) => {
    if (!open) return
    draft.value = props.cell?.t === 'n' ? '' : String(props.cell?.v ?? '')
  },
  { immediate: true },
)

function close() {
  emit('update:modelValue', false)
}

function submit() {
  const value = parseCellInput(props.cell, draft.value, props.column?.type)
  if (!value) {
    ElMessage.error(labels.value.invalidValue)
    return
  }
  emit('submit', value)
  close()
}
</script>

<template>
  <el-dialog :model-value="modelValue" :title="labels.editTitle" width="560px" @update:model-value="close">
    <div class="mb-1 text-xs text-[var(--pymud-ui-dim-2)]">{{ column?.name }}</div>
    <el-input v-model="draft" type="textarea" :rows="8" />
    <template #footer>
      <button class="mr-2 rounded border border-[var(--pymud-ui-border)] px-3 py-1 text-xs hover:bg-[var(--pymud-ui-surface-2)]" @click="close">{{ labels.cancel }}</button>
      <button class="rounded border border-[var(--pymud-ui-accent)] px-3 py-1 text-xs text-[var(--pymud-ui-success)] hover:bg-[var(--pymud-ui-surface-2)]" @click="submit">{{ labels.confirm }}</button>
    </template>
  </el-dialog>
</template>
