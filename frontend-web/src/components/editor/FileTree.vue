<script>
const DB_EXTS = ['.db', '.sqlite', '.sqlite3']

export function isDbPath(path) {
  const lower = String(path || '').toLowerCase()
  return DB_EXTS.some(ext => lower.endsWith(ext))
}

function isHiddenPath(path) {
  return String(path || '').split('/').some(seg => seg.startsWith('.') || seg === '__pycache__')
}

export function buildTree(files) {
  const root = []
  for (const file of files) {
    if (isHiddenPath(file.path)) continue
    const parts = file.path.split('/')
    let children = root
    parts.forEach((name, index) => {
      const path = parts.slice(0, index + 1).join('/')
      let node = children.find(node => node.name === name)
      if (!node) {
        node = index < parts.length - 1 ? { name, path, children: [] } : { ...file, name }
        children.push(node)
      }
      children = node.children
    })
  }
  const sort = nodes => {
    nodes.sort((a, b) => Number(!!b.children) - Number(!!a.children) || a.name.localeCompare(b.name))
    for (const node of nodes) if (node.children) sort(node.children)
    return nodes
  }
  return sort(root)
}
</script>

<script setup>
import { computed, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { storeToRefs } from 'pinia'
import { useEditorStore } from '../../stores/editor.js'
const { rootName, rootPath } = storeToRefs(useEditorStore())
const props = defineProps({ files: { type: Array, default: () => [] }, activePath: { type: String, default: null } })
const emit = defineEmits(['open'])
const rootOpen = ref(true)
const expanded = reactive(new Map())
const rows = computed(() => {
  const result = []
  function visit(nodes, depth) {
    for (const node of nodes) {
      const open = expanded.get(node.path) ?? false
      result.push({ ...node, depth, open })
      if (node.children && open) visit(node.children, depth + 1)
    }
  }
  if (rootOpen.value) visit(buildTree(props.files), 0)
  return result
})
function isDb(node) {
  return !node.children && isDbPath(node.path)
}
function pick(node) {
  if (node.children) {
    expanded.set(node.path, !node.open)
    return
  }
  if (isDb(node)) {
    emit('open', node.path)
    return
  }
  if (node.editable === false) {
    ElMessage.warning('不支持编辑该类型')
    return
  }
  emit('open', node.path)
}
function titleOf(node) {
  if (node.children) return node.path
  if (isDb(node)) return node.path
  if (node.editable === false) return '不支持编辑该类型'
  return node.path
}
function disabledOf(node) {
  return !node.children && node.editable === false && !isDb(node)
}
</script>

<template>
  <nav aria-label="文件资源管理器" class="h-full overflow-auto bg-[#252526] py-2 text-[13px]">
    <button class="w-full px-3 py-1 text-left font-bold" :title="rootPath" :aria-expanded="rootOpen" @click="rootOpen = !rootOpen">{{ rootOpen ? '▾' : '▸' }} {{ rootName }}</button>
    <button v-for="node in rows" :key="node.path" :data-path="node.path" :title="titleOf(node)" :aria-disabled="disabledOf(node) ? 'true' : undefined" :aria-expanded="node.children ? node.open : undefined" class="block w-full whitespace-nowrap py-1 pr-3 text-left hover:bg-[#2a2d2e]" :class="[disabledOf(node) ? 'text-[#858585] cursor-not-allowed' : '', node.path === activePath ? 'bg-[#04395e]' : '']" :style="{ paddingLeft: `${20 + node.depth * 16}px` }" @click="pick(node)">
      {{ node.children ? (node.open ? '▾' : '▸') : (isDb(node) ? '🗄' : '·') }} {{ node.name }}
    </button>
  </nav>
</template>
