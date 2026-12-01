<script setup>
const emit = defineEmits(['action'])
const menus = [
  { label: '文件', items: [['new', '新建文件…'], ['rename', '重命名当前文件…'], ['delete', '删除当前文件…'], ['save', '保存', 'Ctrl+S'], ['refresh', '刷新']] },
  { label: '编辑', items: [['undo', '撤销'], ['redo', '重做'], ['find', '查找', 'Ctrl+F'], ['replace', '替换', 'Ctrl+H']] },
  { label: '选择', items: [['selectAll', '全选']] },
  { label: '查看', items: [['zoomIn', '放大字号'], ['zoomOut', '缩小字号']] },
]
function pick(event, action) {
  event.currentTarget.closest('details').open = false
  emit('action', action)
}
function closeMenus(event) {
  if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.querySelectorAll('details').forEach(menu => { menu.open = false })
}
function toggle(event) {
  if (event.target.open) event.currentTarget.querySelectorAll('details').forEach(menu => { if (menu !== event.target) menu.open = false })
}
</script>

<template>
  <header class="flex h-8 shrink-0 gap-1 border-b border-[#3c3c3c] bg-[#333333] px-2 text-[13px]" @focusout="closeMenus" @mouseleave="closeMenus" @keydown.esc="event => event.currentTarget.querySelectorAll('details').forEach(menu => { menu.open = false })" @toggle.capture="toggle">
    <details v-for="menu in menus" :key="menu.label" class="relative">
      <summary class="cursor-pointer list-none px-3 py-1 hover:bg-[#454545]">{{ menu.label }}</summary>
      <div class="absolute left-0 top-full z-30 min-w-56 border border-[#3c3c3c] bg-[#252526] py-1 shadow-lg">
        <button v-for="[action, label, shortcut] in menu.items" :key="action" :data-action="action" class="flex w-full justify-between gap-6 px-4 py-1.5 text-left hover:bg-[#04395e]" @click="pick($event, action)">{{ label }}<span class="text-[#858585]">{{ shortcut }}</span></button>
      </div>
    </details>
    <span class="ml-auto self-center text-[#aaaaaa]">pymud · 文件编辑器</span>
  </header>
</template>
