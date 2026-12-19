<script setup>
// 元组型值的编辑器：角色信息 = (登录名, 密码, 脚本)。
//
// 一个位置一个控件——按位置拆开显示，不把整个元组塞进一个输入框。
// 「只写不读」的位置（密码）回显为空串：留空提交 = 不修改（后端保留原值）。
import { ref, watch } from 'vue'

import ConfigFieldControl from './ConfigFieldControl.vue'
import { textToUnion, unionToText } from './configTree.js'

const props = defineProps({
  node: { type: Object, required: true },
})
const emit = defineEmits(['save'])

// 草稿：控件当前值（密钥位恒为空串——后端不回显）
const draft = ref({})

function draftText(field) {
  if (field.type === 'union') return unionToText(field.value)
  return field.value ?? ''
}

function resetDraft() {
  const next = {}
  for (const field of props.node.fields || []) {
    next[field.name] = field.secret ? '' : draftText(field)
  }
  draft.value = next
}

// 节点换了（保存后 schema 会重拉）→ 重置草稿
watch(() => props.node.path, resetDraft, { immediate: true })
watch(
  () => (props.node.fields || []).map((f) => `${f.name}=${f.secret ? '' : f.value}`).join('|'),
  resetDraft,
)

// 元组整体才是可写单位：任一位置变了 → 提交整个元组
function buildValue() {
  return (props.node.fields || []).map((field) => {
    const value = draft.value[field.name]
    return field.type === 'union' ? textToUnion(value) : value
  })
}

function updateField(field, value) {
  draft.value = { ...draft.value, [field.name]: value }
  emit('save', props.node.path, buildValue())
}
</script>

<template>
  <div class="config-tuple" :data-path="node.path">
    <div
      v-for="field in node.fields || []"
      :key="field.name"
      class="config-tuple__row"
      :data-path="`${node.path}.${field.name}`"
    >
      <span class="config-tuple__label">{{ field.label || field.name }}</span>
      <ConfigFieldControl
        :field="field"
        :model-value="draft[field.name]"
        @update:model-value="(v) => updateField(field, v)"
      />
    </div>
  </div>
</template>

<style scoped>
.config-tuple__row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
  max-width: 520px;
}
.config-tuple__label {
  width: 140px;
  flex: 0 0 140px;
  font-size: 12px;
  color: var(--pymud-ui-dim-2);
}
</style>
