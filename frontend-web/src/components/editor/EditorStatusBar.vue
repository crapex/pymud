<script setup>
defineProps({
  tab: { type: Object, default: null }, language: { type: String, default: '纯文本' },
  cursor: { type: Object, default: () => ({ line: 1, column: 1 }) },
  fontSize: { type: Number, default: 14 }, loggedIn: { type: Boolean, default: false },
})
</script>

<template>
  <footer class="flex min-h-6 shrink-0 items-center gap-4 overflow-x-auto whitespace-nowrap border-t border-[#3c3c3c] bg-[#007acc] px-3 text-xs text-white" role="status">
    <span class="mr-auto">{{ tab?.path || '未打开文件' }}</span>
    <span>{{ language }}</span><span>行 {{ cursor.line }}，列 {{ cursor.column }}</span>
    <span>{{ fontSize }}px</span><span>{{ tab ? (tab.dirty ? '有未保存' : '已保存') : '未打开文件' }}</span>
    <span>{{ loggedIn ? '已登录' : '未登录' }}</span>
  </footer>
</template>
