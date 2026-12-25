<script setup>
// 键值对编辑器：``mapping[str, scalar]``（如 terminal.theme_custom.colors / network.proxies）。
//
// 每个键一行，改键值 → save(路径, 值)；删键 → remove(路径)；新增键 → save(父路径.新键, 值)。
import { ref } from 'vue'

import ConfigFieldControl from './ConfigFieldControl.vue'

const props = defineProps({
  node: { type: Object, required: true },
})
const emit = defineEmits(['save', 'remove'])

const newKey = ref('')
const newValue = ref('')

const entries = () => props.node.children || []

function updateValue(path, value) {
  emit('save', path, value)
}

function removeKey(path) {
  emit('remove', path)
}

function addEntry() {
  const key = newKey.value.trim()
  if (!key) return
  emit('save', `${props.node.path}.${key}`, newValue.value)
  newKey.value = ''
  newValue.value = ''
}
</script>

<template>
  <div class="config-kv" :data-path="node.path">
    <div v-for="entry in entries()" :key="entry.path" class="config-kv__row">
      <span class="config-kv__key">{{ entry.name }}</span>
      <ConfigFieldControl
        :field="entry"
        size="small"
        :model-value="entry.value ?? ''"
        @update:model-value="(v) => updateValue(entry.path, v)"
      />
      <el-button size="small" text type="danger" @click="removeKey(entry.path)">删除</el-button>
    </div>

    <div class="config-kv__row config-kv__row--add">
      <el-input v-model="newKey" size="small" placeholder="新键名" />
      <el-input v-model="newValue" size="small" placeholder="新值" />
      <el-button size="small" type="primary" :disabled="!newKey.trim()" @click="addEntry">新增</el-button>
    </div>
  </div>
</template>

<style scoped>
.config-kv__row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}
.config-kv__key {
  width: 140px;
  flex: 0 0 140px;
  font-size: 12px;
  color: var(--pymud-ui-dim-2);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.config-kv__row--add {
  margin-top: 10px;
  padding-top: 8px;
  border-top: 1px dashed var(--pymud-ui-border);
}
</style>
