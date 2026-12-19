<script setup>
// 单个标量字段行：标签 + 说明 + 控件 + 来源徽标 + 需重启标记。
//
// 只负责**标量**（bool / int / float / str / enum / 联合类型）与密钥；
// 容器类（mapping / list / model / tuple）由 ConfigNode 分派到各自的组件。
import { computed } from 'vue'

import ConfigFieldControl from './ConfigFieldControl.vue'
import { SOURCE_LABELS, textToUnion, unionToText } from './configTree.js'

const props = defineProps({
  node: { type: Object, required: true },
})
const emit = defineEmits(['save'])

// 来源徽标：user 绿 / baseline 灰 / model 橙 / env 蓝
const sourceLabel = computed(() => SOURCE_LABELS[props.node.source] || SOURCE_LABELS.model || '默认值')
const sourceClass = computed(() => `is-${props.node.source || 'model'}`)

// 密钥：后端永不回显明文，value 恒为 null。
// 留空 = 不修改；用户真要改就输入新值提交。
const isSecret = computed(() => !!props.node.secret)
const secretPlaceholder = computed(() =>
  props.node.source === 'user' || props.node.source === 'env' ? '已设置（留空则不修改）' : '未设置',
)

// 「字符串或字符串列表」这类联合类型：控件里按文本编辑，提交时再转回值
const isUnion = computed(() => props.node.type === 'union')
const controlValue = computed(() => (isUnion.value ? unionToText(props.node.value) : props.node.value ?? ''))

function submit(value) {
  emit('save', props.node.path, isUnion.value ? textToUnion(value) : value)
}
</script>

<template>
  <div class="config-field" :class="{ 'is-readonly': !node.editable }" :data-path="node.path">
    <div class="config-field__head">
      <label class="config-field__label" :for="`cfg-${node.path}`">
        {{ node.label || node.name }}
        <code class="config-field__name">{{ node.name }}</code>
      </label>
      <span class="config-field__badges">
        <span class="config-badge" :class="sourceClass">{{ sourceLabel }}</span>
        <span v-if="node.requires_restart" class="config-badge is-restart">需重启</span>
        <span v-if="!node.editable" class="config-badge is-readonly">只读</span>
      </span>
    </div>

    <p v-if="node.description" class="config-field__desc">{{ node.description }}</p>

    <div class="config-field__control">
      <ConfigFieldControl
        :field="node"
        :model-value="controlValue"
        :disabled="!node.editable"
        :input-id="`cfg-${node.path}`"
        :placeholder="isSecret ? secretPlaceholder : ''"
        @update:model-value="(v) => submit(v)"
      />
    </div>
  </div>
</template>

<style scoped>
.config-field {
  padding: 10px 0;
  border-bottom: 1px solid var(--pymud-ui-border);
}
.config-field.is-readonly {
  opacity: 0.65;
}
.config-field__head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
}
.config-field__label {
  font-size: 13px;
  color: var(--pymud-ui-fg-strong);
}
.config-field__name {
  margin-left: 6px;
  font-size: 11px;
  color: var(--pymud-ui-dim);
}
.config-field__badges {
  display: flex;
  gap: 6px;
  flex: 0 0 auto;
}
.config-badge {
  font-size: 11px;
  padding: 1px 6px;
  border-radius: 3px;
  border: 1px solid transparent;
  white-space: nowrap;
}
.config-badge.is-user {
  color: var(--pymud-ui-success);
  border-color: var(--pymud-ui-success);
}
.config-badge.is-baseline {
  color: var(--pymud-ui-dim-2);
  border-color: var(--pymud-ui-border);
}
.config-badge.is-model {
  color: var(--pymud-ui-warning);
  border-color: var(--pymud-ui-warning);
}
.config-badge.is-env {
  color: var(--pymud-ui-accent);
  border-color: var(--pymud-ui-accent);
}
.config-badge.is-restart {
  color: var(--pymud-ui-warning);
  border-color: var(--pymud-ui-warning);
}
.config-badge.is-readonly {
  color: var(--pymud-ui-dim-2);
  border-color: var(--pymud-ui-border);
}
.config-field__desc {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--pymud-ui-dim-2);
}
.config-field__control {
  margin-top: 8px;
}
.config-field__control :deep(.el-input-number) {
  width: 200px;
}
.config-field__control :deep(.el-select) {
  width: 220px;
}
.config-field__control :deep(.el-textarea) {
  width: 420px;
}
</style>
