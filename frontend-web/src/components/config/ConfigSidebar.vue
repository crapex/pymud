<script setup>
// 配置页左侧分类栏：按 category 归组，显示每段的字段数量。
//
// 数量徽标用「叶子节点数」——段节点本身不算一个字段。
import { computed } from 'vue'

import { groupByCategory, nodeCount } from './configTree.js'

const props = defineProps({
  sections: { type: Array, default: () => [] },
  activeCategory: { type: String, default: '' },
})
const emit = defineEmits(['select'])

const 分组 = computed(() => {
  const 结果 = []
  for (const [分类, 段列表] of Object.entries(groupByCategory(props.sections))) {
    结果.push({
      分类,
      数量: 段列表.reduce((和, 段) => 和 + nodeCount(段.children || []), 0),
      段路径: 段列表.map((段) => 段.path),
    })
  }
  return 结果
})

function 选中(分类) {
  emit('select', 分类)
}
</script>

<template>
  <nav class="config-sidebar">
    <button
      v-for="项 in 分组"
      :key="项.分类"
      type="button"
      class="config-sidebar__item"
      :class="{ 'is-active': 项.分类 === activeCategory }"
      @click="选中(项.分类)"
    >
      <span class="config-sidebar__name">{{ 项.分类 }}</span>
      <span class="config-sidebar__count">{{ 项.数量 }}</span>
    </button>
  </nav>
</template>

<style scoped>
.config-sidebar {
  width: 180px;
  flex: 0 0 180px;
  border-right: 1px solid #2f2f2f;
  background: #252526;
  overflow-y: auto;
  padding: 8px 0;
}
.config-sidebar__item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  padding: 6px 14px;
  border: 0;
  background: transparent;
  color: #cccccc;
  font-size: 13px;
  text-align: left;
  cursor: pointer;
}
.config-sidebar__item:hover {
  background: #2d2d30;
}
.config-sidebar__item.is-active {
  background: #37373d;
  color: #ffffff;
}
.config-sidebar__count {
  font-size: 11px;
  color: #858585;
}
</style>
