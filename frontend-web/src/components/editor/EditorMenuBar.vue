<script setup>
// 编辑器顶栏菜单：用原生 <details>/<summary> 实现下拉（浏览器原生语义 + 无障碍）。
//
// 展开状态由 Vue 接管（openMenu 记录当前展开的菜单名），不用 details 的原生开合：
//   1) 需要「已弹出时 hover 另一个菜单直接切过去」（与主页面 MenuBar.vue 同款交互），
//      原生 details 各管各的，跨菜单切换得手工改 open 属性，容易和原生行为打架；
//   2) 展开态要单一来源：open 属性被程序改写时浏览器也会派发 toggle 事件，
//      状态只有 openMenu 一份，就不会出现「DOM 开着、状态说关着」。
//
// 交互约定（与主页面 MenuBar.vue 的 hoverTop 一致）：
//   1) 已弹出状态下 hover 另一个顶级菜单 → 下拉直接切到那个菜单；
//   2) 没有弹出状态下 hover 顶级菜单 → 不打开（不做「hover 即打开」）；
//   3) 点击仍是开/关切换；鼠标移出整条菜单栏 → 全部关闭。
import { computed, ref } from 'vue'
import { shortcutLabel } from '../../utils/shortcuts.js'

const emit = defineEmits(['action'])

const props = defineProps({
  // 当前编辑文件的相对路径（来自编辑器 store）；用于判断「重新加载本文件」是否可用。
  activePath: { type: String, default: '' },
})

const menus = [
  { label: '文件', items: [['new', '新建文件…'], ['rename', '重命名当前文件…'], ['delete', '删除当前文件…'], ['save', '保存', shortcutLabel('save')], ['reload', '重新加载当前脚本', shortcutLabel('reload')], ['refresh', '刷新']] },
  { label: '编辑', items: [['undo', '撤销'], ['redo', '重做'], ['find', '查找', shortcutLabel('find')], ['replace', '替换', shortcutLabel('replace')]] },
  { label: '选择', items: [['selectAll', '全选']] },
  { label: '查看', items: [['zoomIn', '放大字号'], ['zoomOut', '缩小字号']] },
]

// 「重新加载当前脚本」只对 .py 生效：后端按脚本模块重载。
const canReload = computed(() => (props.activePath || '').toLowerCase().endsWith('.py'))

// 置灰不可点的动作（菜单项仍然显示）。
function isUnavailable(action) {
  return action === 'reload' && !canReload.value
}

// 当前展开的菜单名（空串 = 全关）。
const openMenu = ref('')

function toggle(label) {
  openMenu.value = openMenu.value === label ? '' : label
}

// 已弹出时 hover 另一个菜单 → 直接切过去；没弹出时不动（否则鼠标扫过就到处弹出）。
function hover(label) {
  if (!openMenu.value || openMenu.value === label) return
  openMenu.value = label
}

function closeMenus() {
  openMenu.value = ''
}

// 焦点移出菜单栏才关：焦点还在栏内（比如 Tab 进已展开的下拉项）时保持展开。
function onFocusOut(event) {
  if (event.currentTarget.contains(event.relatedTarget)) return
  closeMenus()
}

function pick(action) {
  // 置灰项：不关菜单、不发动作
  if (isUnavailable(action)) return
  closeMenus()
  emit('action', action)
}
</script>

<template>
  <header class="flex h-8 shrink-0 gap-1 border-b border-[#3c3c3c] bg-[#333333] px-2 text-[13px]" @focusout="onFocusOut" @mouseleave="closeMenus" @keydown.esc="closeMenus">
    <!--
      open 由 openMenu 单向驱动；summary 的 click 用 .prevent 挡掉 details 的原生开合，
      否则原生 toggle 与 Vue 状态会各改一次（点一次开关两次）。
    -->
    <details v-for="menu in menus" :key="menu.label" class="relative" :open="openMenu === menu.label">
      <summary class="cursor-pointer list-none px-3 py-1 hover:bg-[#454545]" @click.prevent="toggle(menu.label)" @mouseenter="hover(menu.label)">{{ menu.label }}</summary>
      <div class="absolute left-0 top-full z-30 min-w-56 border border-[#3c3c3c] bg-[#252526] py-1 shadow-lg">
        <button v-for="[action, label, shortcut] in menu.items" :key="action" :data-action="action" :disabled="isUnavailable(action)" :aria-disabled="isUnavailable(action) ? 'true' : undefined" :class="['flex w-full justify-between gap-6 px-4 py-1.5 text-left hover:bg-[#04395e]', isUnavailable(action) && 'opacity-50 cursor-not-allowed hover:bg-transparent']" @click="pick(action)">{{ label }}<span class="text-[#858585]">{{ shortcut }}</span></button>
      </div>
    </details>
    <span class="ml-auto self-center text-[#aaaaaa]">pymud · 文件编辑器</span>
  </header>
</template>
