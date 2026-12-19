<script setup>
// 模型列表编辑器：``list[model]``（如 client.frontend.right_panels）。
//
// 列表整体是可写单位：改一项 → 复制整份列表、改掉那一项、整份提交。
// 每一项的字段清单来自后端 node.items[i].children。
import { ref } from 'vue'

import ConfigNode from './ConfigNode.vue'

const props = defineProps({
  node: { type: Object, required: true },
})
const emit = defineEmits(['save'])

const collapsed = ref({})

const entries = () => (Array.isArray(props.node.items) ? props.node.items : [])
const currentValue = () => (Array.isArray(props.node.value) ? props.node.value : [])

function submit(list) {
  emit('save', props.node.path, list)
}

function updateField(entry, path, value) {
  // 列表整体才是可写单位：把子字段的变化合并回整份列表再提交
  const index = Number(entry.name)
  const fieldName = path.slice(entry.path.length + 1)
  const list = currentValue().map((item) => ({ ...item }))
  list[index] = { ...list[index], [fieldName]: value }
  submit(list)
}

function removeItem(index) {
  const list = [...currentValue()]
  list.splice(index, 1)
  submit(list)
}

function addItem() {
  const blank = {}
  for (const field of entries()[0]?.children || []) {
    blank[field.name] = field.default ?? null
  }
  submit([...currentValue(), blank])
}

function isOpen(path) {
  return !collapsed.value[path]
}

function toggle(path) {
  collapsed.value = { ...collapsed.value, [path]: !collapsed.value[path] }
}
</script>

<template>
  <div class="config-mlist" :data-path="node.path">
    <div v-for="entry in entries()" :key="entry.path" class="config-mlist__item">
      <div
        class="config-mlist__head"
        :class="{ 'is-open': isOpen(entry.path) }"
        :data-path="entry.path"
        @click="toggle(entry.path)"
      >
        <span class="config-mlist__caret">{{ isOpen(entry.path) ? '▾' : '▸' }}</span>
        <span class="config-mlist__name">{{ entry.name }}</span>
        <span class="config-mlist__title">{{ entry.label }}</span>
        <el-button size="small" text @click.stop="toggle(entry.path)">
          {{ isOpen(entry.path) ? '收起' : '展开' }}
        </el-button>
        <el-button size="small" text type="danger" @click.stop="removeItem(Number(entry.name))">删除</el-button>
      </div>
      <div v-if="isOpen(entry.path)" class="config-mlist__body">
        <ConfigNode
          v-for="field in entry.children || []"
          :key="field.path"
          :node="field"
          :default-open="true"
          @save="(p, v) => updateField(entry, p, v)"
        />
      </div>
    </div>

    <el-button size="small" type="primary" class="config-mlist__add" @click="addItem">新增一项</el-button>
  </div>
</template>

<style scoped>
.config-mlist__item {
  border: 1px solid var(--pymud-ui-border);
  border-radius: 4px;
  margin-bottom: 6px;
  padding: 6px 10px;
}
.config-mlist__head {
  display: flex;
  align-items: center;
  gap: 10px;
  border-radius: 3px;
  cursor: pointer;
  user-select: none;
}
.config-mlist__head:hover {
  background: var(--pymud-ui-surface-2);
}
.config-mlist__caret {
  color: var(--pymud-ui-dim);
  font-size: 12px;
  width: 12px;
}
.config-mlist__name {
  font-size: 12px;
  color: var(--pymud-ui-dim);
}
.config-mlist__title {
  flex: 1;
  font-size: 13px;
  color: var(--pymud-ui-fg-strong);
}
.config-mlist__body {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px dashed var(--pymud-ui-border);
}
.config-mlist__add {
  margin-top: 8px;
}
</style>
