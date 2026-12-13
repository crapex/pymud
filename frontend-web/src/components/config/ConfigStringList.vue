<script setup>
// 字符串列表编辑器：``list[str]``（如 fastapi.cors_allow_origins / network.ip_list）。
//
// 列表**整体**才是可写单位——后端按整块替换落盘，不支持按下标改单项。
import { ref } from 'vue'

import ConfigFieldControl from './ConfigFieldControl.vue'

const props = defineProps({
  node: { type: Object, required: true },
})
const emit = defineEmits(['save'])

const newValue = ref('')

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
  border-top: 1px dashed #3a3a3a;
}
</style>
