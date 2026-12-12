<script setup>
// 单个标量字段行：标签 + 说明 + 控件 + 来源徽标 + 需重启标记。
//
// 只负责**标量**（bool / int / float / str / enum）与密钥；容器类
// （mapping / list / model）由 ConfigNode 分派到各自的组件。
import { computed } from 'vue'

import { SOURCE_LABELS } from './configTree.js'

const props = defineProps({
  node: { type: Object, required: true },
})
const emit = defineEmits(['save'])

// 来源徽标：user 绿 / baseline 灰 / model 橙 / env 蓝
const 来源标签 = computed(() => SOURCE_LABELS[props.node.source] || '默认值')
const 来源类 = computed(() => `is-${props.node.source || 'model'}`)

// 密钥：后端永不回显明文，value 恒为 null。
// 留空 = 不修改；用户真要改就输入新值提交。
const 是密钥 = computed(() => !!props.node.secret)
const 密钥占位 = computed(() =>
  props.node.source === 'user' || props.node.source === 'env' ? '已设置（留空则不修改）' : '未设置',
)

// 本地值：控件的 v-model 落在这里，提交时随事件抛给页面。
const 本地值 = computed({
  get: () => (是密钥.value ? '' : props.node.value),
  set: (v) => emit('save', props.node.path, v),
})

const 枚举选项 = computed(() => props.node.options || [])
</script>

<template>
  <div class="config-field" :class="{ 'is-readonly': !node.editable }" :data-path="node.path">
    <div class="config-field__head">
      <label class="config-field__label" :for="`cfg-${node.path}`">
        {{ node.label || node.name }}
        <code class="config-field__name">{{ node.name }}</code>
      </label>
      <span class="config-field__badges">
        <span class="config-badge" :class="来源类">{{ 来源标签 }}</span>
        <span v-if="node.requires_restart" class="config-badge is-restart">需重启</span>
        <span v-if="!node.editable" class="config-badge is-readonly">只读</span>
      </span>
    </div>

    <p v-if="node.description" class="config-field__desc">{{ node.description }}</p>

    <div class="config-field__control">
      <el-switch
        v-if="node.type === 'bool'"
        :model-value="node.value"
        :disabled="!node.editable"
        @update:model-value="(v) => emit('save', node.path, v)"
      />
      <el-input-number
        v-else-if="node.type === 'int' || node.type === 'float'"
        :model-value="node.value"
        :disabled="!node.editable"
        :precision="node.type === 'float' ? 2 : undefined"
        controls-position="right"
        @update:model-value="(v) => emit('save', node.path, v)"
      />
      <el-select
        v-else-if="node.type === 'enum'"
        :model-value="node.value"
        :disabled="!node.editable"
        @update:model-value="(v) => emit('save', node.path, v)"
      >
        <el-option v-for="opt in 枚举选项" :key="String(opt)" :label="String(opt)" :value="opt" />
      </el-select>
      <el-input
        v-else-if="node.type === 'str'"
        v-model="本地值"
        :id="`cfg-${node.path}`"
        :disabled="!node.editable"
        :type="是密钥 ? 'password' : 'text'"
        :show-password="是密钥"
        :placeholder="是密钥 ? 密钥占位 : ''"
        clearable
        @change="(v) => emit('save', node.path, v)"
      />
      <span v-else class="config-field__unsupported">暂不支持的类型：{{ node.type }}</span>
    </div>
  </div>
</template>

<style scoped>
.config-field {
  padding: 10px 0;
  border-bottom: 1px solid #2f2f2f;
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
  color: #e5e5e5;
}
.config-field__name {
  margin-left: 6px;
  font-size: 11px;
  color: #6f6f6f;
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
  color: #6fcf82;
  border-color: #2f6b41;
}
.config-badge.is-baseline {
  color: #9d9d9d;
  border-color: #4a4a4a;
}
.config-badge.is-model {
  color: #e0a458;
  border-color: #6b5228;
}
.config-badge.is-env {
  color: #6fb3e0;
  border-color: #2f5a7a;
}
.config-badge.is-restart {
  color: #e0c060;
  border-color: #6b5f28;
}
.config-badge.is-readonly {
  color: #9d9d9d;
  border-color: #4a4a4a;
}
.config-field__desc {
  margin: 4px 0 0;
  font-size: 12px;
  color: #8c8c8c;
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
.config-field__unsupported {
  font-size: 12px;
  color: #8c8c8c;
}
</style>
