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
//
// 「新增一项」的提交口径（2026-12-16 用户裁定）：
//   · **必填项**（后端声明 ``item_required``，如 sessions 的 host / port）没填 → 不提交，
//     页面提示缺哪几项；
//   · 其余字段**留空 = 未设置** → 不进提交体 → 不写进配置文件，
//     加载时由后端补模型默认值；
//   · 布尔开关没有「空」这个状态 → 按显示值写入。
import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'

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
// 必填字段（后端声明）——前端不硬编码具体配置项
const itemRequired = computed(() => props.node.item_required || [])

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

/** 用户是否动过这个字段（动过才有「清空」这回事）。 */
function isDirty(field) {
  return Object.prototype.hasOwnProperty.call(newDraft.value, field.name)
}

/** 值算不算「空」：空 = 未设置（不进提交体）。布尔 false 与数字 0 都算有值。 */
function isEmptyValue(value) {
  if (value === null || value === undefined) return true
  if (typeof value === 'string') return value.trim() === ''
  if (Array.isArray(value)) return value.length === 0
  return false
}

/**
 * 字段的**提交值**：
 *   · 没动过 → 用预填值（后端给的默认值）；
 *   · 动过但清空了 → 空（未设置）；
 *   · 动过且有值 → 用用户填的值。
 */
function submitValue(field) {
  const prefill = newDraftValue(field)
  if (!isDirty(field)) {
    return field.type === 'union' ? textToUnion(prefill) : prefill
  }
  const draft = newDraft.value[field.name]
  if (isEmptyValue(draft)) {
    // 清空：文本 → 空串，数字 → null，联合类型 → null（都不写盘）
    return field.type === 'union' ? null : (field.type === 'str' ? '' : null)
  }
  return field.type === 'union' ? textToUnion(draft) : draft
}

function fieldLabel(field) {
  return field.label || field.name
}

function addItem() {
  const key = newKey.value.trim()
  if (!key) {
    ElMessage.warning('请填写名称')
    return
  }

  // 必填校验：缺哪几项就报哪几项
  const missing = itemRequired.value
    .map((name) => fieldList().find((field) => field.name === name))
    .filter((field) => field && isEmptyValue(submitValue(field)))
  if (missing.length) {
    ElMessage.warning(`请填写必填项：${missing.map(fieldLabel).join('、')}`)
    return
  }

  const value = {}
  for (const field of fieldList()) {
    const final = submitValue(field)
    // 留空 = 未设置 → 不写进配置文件（加载时用模型默认值）
    if (isEmptyValue(final)) continue
    // 密钥位（「只写不读」的位置）新增时只能是**空串**——null 过不了类型校验
    value[field.name] = field.secret ? '' : final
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
        <span class="config-mmap__label">名称<span class="config-mmap__required">必填</span></span>
        <el-input v-model="newKey" size="small" placeholder="项名（如服务器名）" />
      </div>
      <div v-for="field in fieldList()" :key="field.name" class="config-mmap__field" :data-new-field="field.name">
        <span class="config-mmap__label">
          {{ field.label || field.name }}
          <span v-if="itemRequired.includes(field.name)" class="config-mmap__required">必填</span>
        </span>
        <ConfigFieldControl
          :field="field"
          size="small"
          :model-value="isDirty(field) ? newDraft[field.name] : newDraftValue(field)"
          @update:model-value="(v) => (newDraft = { ...newDraft, [field.name]: v })"
        />
      </div>
      <el-button size="small" type="primary" :disabled="!newKey.trim()" @click="addItem">新增</el-button>
    </div>
  </div>
</template>

<style scoped>
.config-mmap__item {
  border: 1px solid var(--pymud-ui-border);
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
  background: var(--pymud-ui-surface-2);
}
.config-mmap__caret {
  color: var(--pymud-ui-dim);
  font-size: 12px;
  width: 12px;
}
.config-mmap__name {
  flex: 1;
  font-size: 13px;
  color: var(--pymud-ui-fg-strong);
}
.config-mmap__body {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px dashed var(--pymud-ui-border);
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
  color: var(--pymud-ui-dim-2);
}
.config-mmap__required {
  margin-left: 6px;
  padding: 0 4px;
  border: 1px solid var(--pymud-ui-warning);
  border-radius: 3px;
  color: var(--pymud-ui-warning);
  font-size: 11px;
}
.config-mmap__add {
  margin-top: 10px;
  padding-top: 8px;
  border-top: 1px dashed var(--pymud-ui-border);
}
.config-mmap__add-head {
  font-size: 12px;
  color: var(--pymud-ui-dim-2);
  margin-bottom: 6px;
}
</style>
