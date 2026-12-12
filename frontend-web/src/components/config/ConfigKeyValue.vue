<script setup>
// 键值对编辑器：``mapping[str, scalar]``（如 styles.custom / network.proxies）。
//
// 每个键一行，改键值 → save(路径, 值)；删键 → remove(路径)；新增键 → save(父路径.新键, 值)。
import { ref } from 'vue'

const props = defineProps({
  node: { type: Object, required: true },
})
const emit = defineEmits(['save', 'remove'])

const 新键 = ref('')
const 新值 = ref('')

const 条目 = () => props.node.children || []

function 改值(path, value) {
  emit('save', path, value)
}

function 删键(path) {
  emit('remove', path)
}

function 新增() {
  const key = 新键.value.trim()
  if (!key) return
  emit('save', `${props.node.path}.${key}`, 新值.value)
  新键.value = ''
  新值.value = ''
}
</script>

<template>
  <div class="config-kv">
    <div v-for="项 in 条目()" :key="项.path" class="config-kv__row">
      <span class="config-kv__key">{{ 项.name }}</span>
      <el-input
        :model-value="项.value ?? ''"
        size="small"
        @update:model-value="(v) => 改值(项.path, v)"
      />
      <el-button size="small" text type="danger" @click="删键(项.path)">删除</el-button>
    </div>

    <div class="config-kv__row config-kv__row--add">
      <el-input v-model="新键" size="small" placeholder="新键名" />
      <el-input v-model="新值" size="small" placeholder="新值" />
      <el-button size="small" type="primary" :disabled="!新键.trim()" @click="新增">新增</el-button>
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
  color: #b5b5b5;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.config-kv__row--add {
  margin-top: 10px;
  padding-top: 8px;
  border-top: 1px dashed #3a3a3a;
}
</style>
