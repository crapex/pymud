<script setup>
// 容器项编辑器：``mapping[str, model]``（sessions / preset_servers 等）。
//
// 三种操作（D12）：
//   改 —— 改已有项里的某个字段 → save(项路径.字段, 值)（叶子级写盘，不动同项其它字段）
//   增 —— 新增一项 → save(父路径.新键, 整项字典)（字段清单来自后端 item_fields）
//   删 —— 删掉一项 → remove(项路径)（只动用户配置层，基线里有则回落基线）
import { ref } from 'vue'

const props = defineProps({
  node: { type: Object, required: true },
})
const emit = defineEmits(['save', 'remove'])

const 展开 = ref('')
const 新键 = ref('')
const 新项 = ref({})

const 条目 = () => props.node.children || []
const 字段清单 = () => props.node.item_fields || []

function 改字段(项路径, 字段名, 值) {
  emit('save', `${项路径}.${字段名}`, 值)
}

function 删项(项路径) {
  emit('remove', 项路径)
}

function 切换(项路径) {
  展开.value = 展开.value === 项路径 ? '' : 项路径
}

function 加项() {
  const key = 新键.value.trim()
  if (!key) return
  const 值 = { ...新项.value }
  for (const 字段 of 字段清单()) {
    if (!(字段.name in 值)) 值[字段.name] = 字段.default ?? null
  }
  emit('save', `${props.node.path}.${key}`, 值)
  新键.value = ''
  新项.value = {}
}
</script>

<template>
  <div class="config-mmap">
    <div v-for="项 in 条目()" :key="项.path" class="config-mmap__item">
      <div class="config-mmap__head">
        <span class="config-mmap__name">{{ 项.name }}</span>
        <el-button size="small" text @click="切换(项.path)">
          {{ 展开 === 项.path ? '收起' : '展开' }}
        </el-button>
        <el-button size="small" text type="danger" @click="删项(项.path)">删除</el-button>
      </div>
      <div v-if="展开 === 项.path" class="config-mmap__body">
        <div v-for="字段 in 项.children || []" :key="字段.path" class="config-mmap__field">
          <span class="config-mmap__label">{{ 字段.label || 字段.name }}</span>
          <el-switch
            v-if="字段.type === 'bool'"
            :model-value="字段.value"
            @update:model-value="(v) => 改字段(项.path, 字段.name, v)"
          />
          <el-input-number
            v-else-if="字段.type === 'int' || 字段.type === 'float'"
            :model-value="字段.value"
            controls-position="right"
            @update:model-value="(v) => 改字段(项.path, 字段.name, v)"
          />
          <el-input
            v-else
            :model-value="字段.value ?? ''"
            size="small"
            @update:model-value="(v) => 改字段(项.path, 字段.name, v)"
          />
        </div>
      </div>
    </div>

    <div v-if="字段清单().length" class="config-mmap__add">
      <div class="config-mmap__add-head">新增一项</div>
      <div class="config-mmap__field">
        <span class="config-mmap__label">名称</span>
        <el-input v-model="新键" size="small" placeholder="项名（如服务器名）" />
      </div>
      <div v-for="字段 in 字段清单()" :key="字段.name" class="config-mmap__field">
        <span class="config-mmap__label">{{ 字段.label || 字段.name }}</span>
        <el-switch
          v-if="字段.type === 'bool'"
          v-model="新项[字段.name]"
          @update:model-value="(v) => (新项[字段.name] = v)"
        />
        <el-input-number
          v-else-if="字段.type === 'int' || 字段.type === 'float'"
          v-model="新项[字段.name]"
          controls-position="right"
        />
        <el-input v-else v-model="新项[字段.name]" size="small" />
      </div>
      <el-button size="small" type="primary" :disabled="!新键.trim()" @click="加项">新增</el-button>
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
