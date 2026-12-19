<script setup>
// 节点分派器：按 kind 决定用哪个编辑器渲染。
//
//   model    → 折叠分组（子节点递归交给本组件）
//   mapping  → 键值对（标量值）/ 容器项表格（模型值）/ 角色块（元组值）
//   list     → 字符串列表 / 模型列表
//   tuple    → 按位置拆开的元组值（角色信息 = 登录名 / 密码 / 脚本）
//   scalar   → 单字段行
//
// 容器里装的是什么（模型 / 元组 / 标量）由**后端**声明（item_kind）——
// 前端不认得具体配置项，新增配置项不用改这里。
//
// 自引用：SFC 的文件名即组件名，模板里可以直接用 <ConfigNode> 递归。
import { computed, ref } from 'vue'

import ConfigField from './ConfigField.vue'
import ConfigKeyValue from './ConfigKeyValue.vue'
import ConfigColorMap from './ConfigColorMap.vue'
import ConfigModelList from './ConfigModelList.vue'
import ConfigModelMap from './ConfigModelMap.vue'
import ConfigStringList from './ConfigStringList.vue'
import ConfigTuple from './ConfigTuple.vue'
import ConfigTupleMap from './ConfigTupleMap.vue'

const props = defineProps({
  node: { type: Object, required: true },
  // 折叠分组默认展开（顶层段展开，嵌套的收起）
  defaultOpen: { type: Boolean, default: true },
  // 是否渲染节点标题（顶层段的标题由页面自己渲染大标题，这里不重复）
  withTitle: { type: Boolean, default: true },
})
const emit = defineEmits(['save', 'remove'])

const expanded = ref(props.defaultOpen)

const isGroup = computed(() => props.node.kind === 'model' && Array.isArray(props.node.children) && props.node.children.length)
const children = computed(() => props.node.children || [])

// 容器值是什么类型：model（模型）/ tuple（元组）/ scalar（标量）
const containerKind = computed(() => {
  if (props.node.item_kind) return props.node.item_kind
  const first = children.value[0]
  return first ? first.kind : 'scalar'
})

// 列表值是标量还是模型
const listIsModel = computed(() => {
  const first = Array.isArray(props.node.items) ? props.node.items[0] : null
  return !!(first && first.kind === 'model')
})
</script>

<template>
  <div v-if="isGroup" class="config-group">
    <button type="button" class="config-group__head" @click="expanded = !expanded">
      <span class="config-group__caret">{{ expanded ? '▾' : '▸' }}</span>
      <span class="config-group__title">{{ node.label || node.name }}</span>
      <code class="config-group__name">{{ node.name }}</code>
    </button>
    <div v-if="expanded" class="config-group__body">
      <ConfigNode
        v-for="child in children"
        :key="child.path"
        :node="child"
        :default-open="false"
        @save="(p, v) => emit('save', p, v)"
        @remove="(p) => emit('remove', p)"
      />
    </div>
  </div>

  <div v-else-if="node.kind === 'mapping'" class="config-block">
    <div v-if="withTitle" class="config-block__title">{{ node.label || node.name }}</div>
    <ConfigTupleMap
      v-if="containerKind === 'tuple'"
      :node="node"
      @save="(p, v) => emit('save', p, v)"
      @remove="(p) => emit('remove', p)"
    />
    <ConfigModelMap
      v-else-if="containerKind === 'model'"
      :node="node"
      @save="(p, v) => emit('save', p, v)"
      @remove="(p) => emit('remove', p)"
    />
    <ConfigColorMap
      v-else-if="node.widget === 'color_map'"
      :node="node"
      @save="(p, v) => emit('save', p, v)"
    />
    <ConfigKeyValue
      v-else
      :node="node"
      @save="(p, v) => emit('save', p, v)"
      @remove="(p) => emit('remove', p)"
    />
  </div>

  <div v-else-if="node.kind === 'tuple'" class="config-block">
    <div v-if="withTitle" class="config-block__title">{{ node.label || node.name }}</div>
    <ConfigTuple :node="node" @save="(p, v) => emit('save', p, v)" />
  </div>

  <div v-else-if="node.kind === 'list'" class="config-block">
    <div v-if="withTitle" class="config-block__title">{{ node.label || node.name }}</div>
    <ConfigModelList v-if="listIsModel" :node="node" @save="(p, v) => emit('save', p, v)" />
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
  border-bottom: 1px solid var(--pymud-ui-border);
  background: transparent;
  color: var(--pymud-ui-fg-strong);
  font-size: 14px;
  cursor: pointer;
  text-align: left;
}
.config-group__caret {
  color: var(--pymud-ui-dim);
  font-size: 12px;
}
.config-group__name {
  font-size: 11px;
  color: var(--pymud-ui-dim);
}
.config-group__body {
  padding-left: 12px;
}
.config-block {
  padding: 10px 0;
  border-bottom: 1px solid var(--pymud-ui-border);
}
.config-block__title {
  font-size: 12px;
  color: var(--pymud-ui-dim-2);
  margin-bottom: 6px;
}
</style>
