<script setup>
// 配置页左侧分类栏：按 category 归组，显示每段的字段数量。
//
// 数量徽标用「叶子节点数」——段节点本身不算一个字段。
//
// 末位是**静态**的「关于」项：它不是配置项（没有可写路径、没有来源语义），
// 因此不进 schema，由本组件单独渲染。分隔线把它与配置分类隔开——
// 它是「信息」而不是「设置」，混在一起会让人误以为可改。
import { computed } from 'vue'

import { ABOUT_CATEGORY, groupByCategory, nodeCount } from './configTree.js'

const props = defineProps({
  sections: { type: Array, default: () => [] },
  activeCategory: { type: String, default: '' },
})
const emit = defineEmits(['select'])

const groups = computed(() => {
  const result = []
  for (const [category, sectionList] of Object.entries(groupByCategory(props.sections))) {
    result.push({
      category,
      count: sectionList.reduce((sum, section) => sum + nodeCount(section.children || []), 0),
      paths: sectionList.map((section) => section.path),
    })
  }
  return result
})

function select(category) {
  emit('select', category)
}
</script>

<template>
  <nav class="config-sidebar">
    <button
      v-for="item in groups"
      :key="item.category"
      type="button"
      class="config-sidebar__item"
      :class="{ 'is-active': item.category === activeCategory }"
      @click="select(item.category)"
    >
      <span class="config-sidebar__name">{{ item.category }}</span>
      <span class="config-sidebar__count">{{ item.count }}</span>
    </button>

    <hr class="config-sidebar__sep" />

    <button
      type="button"
      class="config-sidebar__item config-sidebar__item--about"
      :class="{ 'is-active': ABOUT_CATEGORY === activeCategory }"
      @click="select(ABOUT_CATEGORY)"
    >
      <span class="config-sidebar__name">关于</span>
    </button>
  </nav>
</template>

<style scoped>
.config-sidebar {
  width: 180px;
  flex: 0 0 180px;
  border-right: 1px solid var(--pymud-ui-border);
  background: var(--pymud-ui-surface);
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
  color: var(--pymud-ui-fg);
  font-size: 13px;
  text-align: left;
  cursor: pointer;
}
.config-sidebar__item:hover {
  background: var(--pymud-ui-surface-2);
}
.config-sidebar__item.is-active {
  background: var(--pymud-ui-surface-2);
  color: var(--pymud-ui-fg-strong);
}
.config-sidebar__count {
  font-size: 11px;
  color: var(--pymud-ui-dim);
}
.config-sidebar__sep {
  margin: 10px 14px;
  border: 0;
  border-top: 1px solid var(--pymud-ui-border);
}
</style>
