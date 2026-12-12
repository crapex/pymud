<script setup>
// 模型列表编辑器：``list[model]``（如 client.frontend.right_panels）。
//
// 列表整体是可写单位：改一项 → 复制整份列表、改掉那一项、整份提交。
// 每一项的字段清单来自后端 node.items[i].children。
import { ref } from 'vue'

const props = defineProps({
  node: { type: Object, required: true },
})
const emit = defineEmits(['save'])

const 展开 = ref('')

const 条目 = () => (Array.isArray(props.node.items) ? props.node.items : [])
const 当前值 = () => (Array.isArray(props.node.value) ? props.node.value : [])

function 提交(列表) {
  emit('save', props.node.path, 列表)
}

function 改字段(序号, 字段名, 值) {
  const 列表 = 当前值().map((项) => ({ ...项 }))
  列表[序号] = { ...列表[序号], [字段名]: 值 }
  提交(列表)
}

function 删项(序号) {
  const 列表 = [...当前值()]
  列表.splice(序号, 1)
  提交(列表)
}

function 加项() {
  const 空 = {}
  for (const 字段 of 条目()[0]?.children || []) {
    空[字段.name] = 字段.default ?? null
  }
  提交([...当前值(), 空])
}

function 切换(序号) {
  展开.value = 展开.value === String(序号) ? '' : String(序号)
}
</script>

<template>
  <div class="config-mlist">
    <div v-for="(项, 序号) in 条目()" :key="项.path" class="config-mlist__item">
      <div class="config-mlist__head">
        <span class="config-mlist__name">{{ 项.name }}</span>
        <span class="config-mlist__title">{{ 项.label }}</span>
        <el-button size="small" text @click="切换(序号)">
          {{ 展开 === String(序号) ? '收起' : '展开' }}
        </el-button>
        <el-button size="small" text type="danger" @click="删项(序号)">删除</el-button>
      </div>
      <div v-if="展开 === String(序号)" class="config-mlist__body">
        <div v-for="字段 in 项.children || []" :key="字段.path" class="config-mlist__field">
          <span class="config-mlist__label">{{ 字段.label || 字段.name }}</span>
          <el-input
            :model-value="字段.value ?? ''"
            size="small"
            @update:model-value="(v) => 改字段(序号, 字段.name, v)"
          />
        </div>
      </div>
    </div>

    <el-button size="small" type="primary" class="config-mlist__add" @click="加项">新增一项</el-button>
  </div>
</template>

<style scoped>
.config-mlist__item {
  border: 1px solid #333;
  border-radius: 4px;
  margin-bottom: 6px;
  padding: 6px 10px;
}
.config-mlist__head {
  display: flex;
  align-items: center;
  gap: 10px;
}
.config-mlist__name {
  font-size: 12px;
  color: #858585;
}
.config-mlist__title {
  flex: 1;
  font-size: 13px;
  color: #e5e5e5;
}
.config-mlist__body {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px dashed #3a3a3a;
}
.config-mlist__field {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
  max-width: 520px;
}
.config-mlist__label {
  width: 140px;
  flex: 0 0 140px;
  font-size: 12px;
  color: #b5b5b5;
}
.config-mlist__add {
  margin-top: 8px;
}
</style>
