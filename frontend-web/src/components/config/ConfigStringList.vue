<script setup>
// 字符串列表编辑器：``list[str]``（如 fastapi.cors_allow_origins / network.ip_list）。
//
// 列表**整体**才是可写单位——后端按整块替换落盘，不支持按下标改单项。
import { ref } from 'vue'

const props = defineProps({
  node: { type: Object, required: true },
})
const emit = defineEmits(['save'])

const 新值 = ref('')

const 当前 = () => (Array.isArray(props.node.value) ? props.node.value : [])

function 提交(列表) {
  emit('save', props.node.path, 列表)
}

function 改项(序号, 值) {
  const 列表 = [...当前()]
  列表[序号] = 值
  提交(列表)
}

function 删项(序号) {
  const 列表 = [...当前()]
  列表.splice(序号, 1)
  提交(列表)
}

function 加项() {
  const 值 = 新值.value.trim()
  if (!值) return
  提交([...当前(), 值])
  新值.value = ''
}
</script>

<template>
  <div class="config-list">
    <div v-for="(项, 序号) in 当前()" :key="序号" class="config-list__row">
      <el-input
        :model-value="String(项)"
        size="small"
        @update:model-value="(v) => 改项(序号, v)"
      />
      <el-button size="small" text type="danger" @click="删项(序号)">删除</el-button>
    </div>

    <div class="config-list__row config-list__row--add">
      <el-input v-model="新值" size="small" placeholder="新值" @keyup.enter="加项" />
      <el-button size="small" type="primary" :disabled="!新值.trim()" @click="加项">新增</el-button>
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
