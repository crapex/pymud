<script setup>
// 容器项编辑器：``mapping[str, model]``（sessions / preset_servers 等）。
//
// 三种操作：
//   改 —— 改已有项里的某个字段 → save(项路径.字段, 值)（叶子级写盘，不动同项其它字段）
//   增 —— 新增一项 → save(父路径.新键, 整项字典)，初始值取后端给的 item_defaults
//   删 —— 删掉一项 → remove(项路径)（只动用户配置层，基线里有则回落基线）
//
// 项内的**嵌套容器**（如 sessions.X.chars 角色信息字典）交给 ConfigNode 递归渲染——
// 否则整个字典会被塞进一个输入框，显示成 [object Object]。
import { ref } from 'vue'

import ConfigFieldControl from './ConfigFieldControl.vue'
import ConfigNode from './ConfigNode.vue'
import { isContainerField, pickItemDefault, textToUnion, unionToText } from './configTree.js'

const props = defineProps({
  node: { type: Object, required: true },
})
const emit = defineEmits(['save', 'remove'])

const collapsed = ref({})
const newKey = ref('')
const newDraft = ref({})

const entries = () => props.node.children || []
// 容器型字段不能整体填进「新增一项」表单——值本身是嵌套结构，建好后再逐个加
const fieldList = () => (props.node.item_fields || []).filter((field) => !isContainerField(field))

function isOpen(path) {
  return !collapsed.value[path]
}

function toggle(path) {
  collapsed.value = { ...collapsed.value, [path]: !collapsed.value[path] }
}

function removeItem(path) {
  emit('remove', path)
}

function newDraftValue(field) {
  const value = pickItemDefault(props.node, field)
  if (field.type === 'union') return unionToText(value)
  return value ?? ''
}

function addItem() {
  const key = newKey.value.trim()
  if (!key) return
  const value = {}
  for (const field of fieldList()) {
    const draft = newDraft.value[field.name]
    // 用户清空了的字段回落到默认值（空串对 int / bool 这类字段是非法值）
    const raw = draft === undefined || draft === null || draft === ''
      ? pickItemDefault(props.node, field)
      : draft
    // 密钥位（「只写不读」的位置）新增时只能是**空串**——null 过不了类型校验
    value[field.name] = field.secret ? '' : (field.type === 'union' ? textToUnion(raw) : raw)
  }
  emit('save', `${props.node.path}.${key}`, value)
  newKey.value = ''
  newDraft.value = {}
}
</script>

<template>
  <div class="config-mmap" :data-path="node.path">
    <div v-for="entry in entries()" :key="entry.path" class="config-mmap__item">
      <div
        class="config-mmap__head"
        :class="{ 'is-open': isOpen(entry.path) }"
        :data-path="entry.path"
        @click="toggle(entry.path)"
      >
        <span class="config-mmap__caret">{{ isOpen(entry.path) ? '▾' : '▸' }}</span>
        <span class="config-mmap__name">{{ entry.name }}</span>
        <el-button size="small" text @click.stop="toggle(entry.path)">
          {{ isOpen(entry.path) ? '收起' : '展开' }}
        </el-button>
        <el-button size="small" text type="danger" @click.stop="removeItem(entry.path)">删除</el-button>
      </div>
      <div v-if="isOpen(entry.path)" class="config-mmap__body">
        <ConfigNode
          v-for="child in entry.children || []"
          :key="child.path"
          :node="child"
          :default-open="true"
          @save="(p, v) => emit('save', p, v)"
          @remove="(p) => emit('remove', p)"
        />
      </div>
    </div>

    <div v-if="fieldList().length" class="config-mmap__add" :data-new-form="node.path">
      <div class="config-mmap__add-head">新增一项</div>
      <div class="config-mmap__field" data-new-field="__key">
        <span class="config-mmap__label">名称</span>
        <el-input v-model="newKey" size="small" placeholder="项名（如服务器名）" />
      </div>
      <div v-for="field in fieldList()" :key="field.name" class="config-mmap__field" :data-new-field="field.name">
        <span class="config-mmap__label">{{ field.label || field.name }}</span>
        <ConfigFieldControl
          :field="field"
          size="small"
          :model-value="newDraft[field.name] ?? newDraftValue(field)"
          @update:model-value="(v) => (newDraft = { ...newDraft, [field.name]: v })"
        />
      </div>
      <el-button size="small" type="primary" :disabled="!newKey.trim()" @click="addItem">新增</el-button>
    </div>
  </div>
</template>

<style scoped>
.config-mmap__item {
  border: 1px solid #333;
  border-radius: 4px;
  margin-bottom: 6px;
  padding: 6px 10px;
}
.config-mmap__head {
  display: flex;
  align-items: center;
  gap: 10px;
  border-radius: 3px;
  cursor: pointer;
  user-select: none;
}
.config-mmap__head:hover {
  background: #2d2d30;
}
.config-mmap__caret {
  color: #858585;
  font-size: 12px;
  width: 12px;
}
.config-mmap__name {
  flex: 1;
  font-size: 13px;
  color: #e5e5e5;
}
.config-mmap__body {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px dashed #3a3a3a;
}
.config-mmap__field {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
  max-width: 520px;
}
.config-mmap__label {
  width: 140px;
  flex: 0 0 140px;
  font-size: 12px;
  color: #b5b5b5;
}
.config-mmap__add {
  margin-top: 10px;
  padding-top: 8px;
  border-top: 1px dashed #3a3a3a;
}
.config-mmap__add-head {
  font-size: 12px;
  color: #8c8c8c;
  margin-bottom: 6px;
}
</style>
