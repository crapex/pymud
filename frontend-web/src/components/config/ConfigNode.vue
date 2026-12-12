<script setup>
// 节点分派器：按 kind 决定用哪个编辑器渲染。
//
//   model    → 折叠分组（子节点递归交给本组件）
//   mapping  → 键值对（标量值）/ 容器项表格（模型值）
//   list     → 字符串列表 / 模型列表
//   scalar   → 单字段行
//
// 自引用：SFC 的文件名即组件名，模板里可以直接用 <ConfigNode> 递归。
import { computed, ref } from 'vue'

import ConfigField from './ConfigField.vue'
import ConfigKeyValue from './ConfigKeyValue.vue'
import ConfigModelList from './ConfigModelList.vue'
import ConfigModelMap from './ConfigModelMap.vue'
import ConfigStringList from './ConfigStringList.vue'

const props = defineProps({
  node: { type: Object, required: true },
  // 折叠分组默认展开（顶层段展开，嵌套的收起）
  defaultOpen: { type: Boolean, default: true },
})
const emit = defineEmits(['save', 'remove'])

const 展开 = ref(props.defaultOpen)

const 是分组 = computed(() => props.node.kind === 'model' && Array.isArray(props.node.children) && props.node.children.length)
const 子节点 = computed(() => props.node.children || [])

// 容器值是标量还是模型：模型值走「结构化表格」，标量值走「键值对」
const 容器值是模型 = computed(() => {
  const 首个子 = 子节点.value[0]
  if (首个子) return 首个子.kind === 'model'
  // 一个项都没有时看字段清单：有清单说明值是模型
  return Array.isArray(props.node.item_fields) && props.node.item_fields.length > 0
})

// 列表值是标量还是模型
const 列表值是模型 = computed(() => {
  const 首项 = Array.isArray(props.node.items) ? props.node.items[0] : null
  return !!(首项 && 首项.kind === 'model')
})
</script>

<template>
  <div v-if="是分组" class="config-group">
    <button type="button" class="config-group__head" @click="展开 = !展开">
      <span class="config-group__caret">{{ 展开 ? '▾' : '▸' }}</span>
      <span class="config-group__title">{{ node.label || node.name }}</span>
      <code class="config-group__name">{{ node.name }}</code>
    </button>
    <div v-if="展开" class="config-group__body">
      <ConfigNode
        v-for="子 in 子节点"
        :key="子.path"
        :node="子"
        :default-open="false"
        @save="(p, v) => emit('save', p, v)"
        @remove="(p) => emit('remove', p)"
      />
    </div>
  </div>

  <div v-else-if="node.kind === 'mapping'" class="config-block">
    <ConfigModelMap
      v-if="容器值是模型"
      :node="node"
      @save="(p, v) => emit('save', p, v)"
      @remove="(p) => emit('remove', p)"
    />
    <ConfigKeyValue
      v-else
      :node="node"
      @save="(p, v) => emit('save', p, v)"
      @remove="(p) => emit('remove', p)"
    />
  </div>

  <div v-else-if="node.kind === 'list'" class="config-block">
    <ConfigModelList v-if="列表值是模型" :node="node" @save="(p, v) => emit('save', p, v)" />
    <ConfigStringList v-else :node="node" @save="(p, v) => emit('save', p, v)" />
  </div>

  <ConfigField v-else :node="node" @save="(p, v) => emit('save', p, v)" />
</template>

<style scoped>
.config-group__head {
  display: flex;
  align-items: baseline;
  gap: 8px;
  width: 100%;
  padding: 10px 0 6px;
  border: 0;
  border-bottom: 1px solid #2f2f2f;
  background: transparent;
  color: #e5e5e5;
  font-size: 14px;
  cursor: pointer;
  text-align: left;
}
.config-group__caret {
  color: #858585;
  font-size: 12px;
}
.config-group__name {
  font-size: 11px;
  color: #6f6f6f;
}
.config-group__body {
  padding-left: 12px;
}
.config-block {
  padding: 10px 0;
  border-bottom: 1px solid #2f2f2f;
}
</style>
