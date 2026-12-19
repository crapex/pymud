<script setup>
// 字符串列表编辑器：``list[str]``（如 fastapi.cors_allow_origins / network.ip_list）。
//
// 列表**整体**才是可写单位——后端按整块替换落盘，不支持按下标改单项。
import { computed, ref } from 'vue'

import ConfigFieldControl from './ConfigFieldControl.vue'

const props = defineProps({
  node: { type: Object, required: true },
})
const emit = defineEmits(['save'])

const newValue = ref('')
const isMultiSelect = computed(() => props.node.widget === 'multi_select' && Array.isArray(props.node.options))
const options = computed(() => props.node.options || [])

const OPTION_LABELS = {
  bold: '加粗',
  italic: '斜体',
  underline: '下划线',
  double_underline: '双下划线',
}
const OPTION_STYLE = {
  bold: { fontWeight: '700' },
  italic: { fontStyle: 'italic' },
  underline: { textDecoration: 'underline' },
  double_underline: { textDecoration: 'underline double' },
}
function optionLabel(opt) {
  return OPTION_LABELS[opt] || String(opt)
}
function optionStyle(opt) {
  return OPTION_STYLE[opt] || {}
}

const current = () => (Array.isArray(props.node.value) ? props.node.value : [])

function submit(list) {
  emit('save', props.node.path, list)
}

function updateItem(index, value) {
  const list = [...current()]
  list[index] = value
  submit(list)
}

function removeItem(index) {
  const list = [...current()]
  list.splice(index, 1)
  submit(list)
}

function addItem() {
  const value = newValue.value.trim()
  if (!value) return
  submit([...current(), value])
  newValue.value = ''
}
</script>

<template>
  <div class="config-list" :data-path="node.path">
    <el-checkbox-group
      v-if="isMultiSelect"
      :model-value="current()"
      @update:model-value="(v) => submit(v)"
    >
      <el-checkbox v-for="opt in options" :key="String(opt)" :label="opt">
        <span class="config-list__opt" :style="optionStyle(opt)">{{ optionLabel(opt) }}</span>
      </el-checkbox>
    </el-checkbox-group>

    <template v-else>
      <div v-for="(item, index) in current()" :key="index" class="config-list__row">
        <ConfigFieldControl
          :field="{ type: 'str', name: String(index) }"
          size="small"
          :model-value="String(item)"
          @update:model-value="(v) => updateItem(index, v)"
        />
        <el-button size="small" text type="danger" @click="removeItem(index)">删除</el-button>
      </div>

      <div class="config-list__row config-list__row--add">
        <el-input v-model="newValue" size="small" placeholder="新值" @keyup.enter="addItem" />
        <el-button size="small" type="primary" :disabled="!newValue.trim()" @click="addItem">新增</el-button>
      </div>
    </template>
  </div>
</template>

<style scoped>
.config-list__row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
  max-width: 520px;
}
.config-list__row--add {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px dashed var(--pymud-ui-border);
}
</style>
