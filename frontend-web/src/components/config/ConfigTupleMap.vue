<script setup>
// 元组型容器的编辑器：``mapping[str, tuple]``（如 sessions.<名称>.chars 角色信息）。
//
// 一个角色一个块：块头**整行**可点（展开 / 收起），块内按位置拆成独立控件。
// 「新增一项」按后端给的 item_fields（位置清单）渲染表单。
import { ref } from 'vue'

import ConfigTuple from './ConfigTuple.vue'
import ConfigFieldControl from './ConfigFieldControl.vue'
import { textToUnion, unionToText } from './configTree.js'

const props = defineProps({
  node: { type: Object, required: true },
})
const emit = defineEmits(['save', 'remove'])

// 收起集合：默认**全部展开**——角色信息要一眼看得见
const collapsed = ref({})
const newKey = ref('')
const newDraft = ref({})

const entries = () => props.node.children || []
const fieldList = () => props.node.item_fields || []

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
  if (field.secret) return ''
  if (field.type === 'union') return unionToText(field.default)
  return field.default ?? ''
}

function addItem() {
  const key = newKey.value.trim()
  if (!key) return
  const value = fieldList().map((field) => {
    const draft = newDraft.value[field.name]
    if (draft !== undefined && draft !== null && draft !== '') {
      return field.type === 'union' ? textToUnion(draft) : draft
    }
    // 密钥位（「只写不读」的位置）新增时只能是**空串**——null 过不了类型校验
    if (field.secret) return ''
    return field.default ?? null
  })
  emit('save', `${props.node.path}.${key}`, value)
  newKey.value = ''
  newDraft.value = {}
}
</script>

<template>
  <div class="config-tmap" :data-path="node.path">
    <div v-for="entry in entries()" :key="entry.path" class="config-tmap__item">
      <div
        class="config-tmap__head"
        :class="{ 'is-open': isOpen(entry.path) }"
        :data-path="entry.path"
        @click="toggle(entry.path)"
      >
        <span class="config-tmap__caret">{{ isOpen(entry.path) ? '▾' : '▸' }}</span>
        <span class="config-tmap__name">{{ entry.name }}</span>
        <el-button size="small" text @click.stop="toggle(entry.path)">
          {{ isOpen(entry.path) ? '收起' : '展开' }}
        </el-button>
        <el-button size="small" text type="danger" @click.stop="removeItem(entry.path)">删除</el-button>
      </div>
      <div v-if="isOpen(entry.path)" class="config-tmap__body">
        <ConfigTuple :node="entry" @save="(p, v) => emit('save', p, v)" />
      </div>
    </div>

    <div v-if="fieldList().length" class="config-tmap__add" :data-new-form="node.path">
      <div class="config-tmap__add-head">新增一项</div>
      <div class="config-tmap__row" data-new-field="__key">
        <span class="config-tmap__label">名称</span>
        <el-input v-model="newKey" size="small" placeholder="项名（如角色名）" />
      </div>
      <div v-for="field in fieldList()" :key="field.name" class="config-tmap__row" :data-new-field="field.name">
        <span class="config-tmap__label">{{ field.label || field.name }}</span>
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
.config-tmap__item {
  border: 1px solid var(--pymud-ui-border);
  border-radius: 4px;
  margin-bottom: 6px;
  padding: 6px 10px;
}
.config-tmap__head {
  display: flex;
  align-items: center;
  gap: 10px;
  border-radius: 3px;
  cursor: pointer;
  user-select: none;
}
.config-tmap__head:hover {
  background: var(--pymud-ui-surface-2);
}
.config-tmap__caret {
  color: var(--pymud-ui-dim);
  font-size: 12px;
  width: 12px;
}
.config-tmap__name {
  flex: 1;
  font-size: 13px;
  color: var(--pymud-ui-fg-strong);
}
.config-tmap__body {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px dashed var(--pymud-ui-border);
}
.config-tmap__row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
  max-width: 520px;
}
.config-tmap__label {
  width: 140px;
  flex: 0 0 140px;
  font-size: 12px;
  color: var(--pymud-ui-dim-2);
}
.config-tmap__add {
  margin-top: 10px;
  padding-top: 8px;
  border-top: 1px dashed var(--pymud-ui-border);
}
.config-tmap__add-head {
  font-size: 12px;
  color: var(--pymud-ui-dim-2);
  margin-bottom: 6px;
}
</style>
