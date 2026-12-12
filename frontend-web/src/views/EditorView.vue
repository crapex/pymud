<script setup>
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import EditorMenuBar from '../components/editor/EditorMenuBar.vue'
import EditorStatusBar from '../components/editor/EditorStatusBar.vue'
import FileTree from '../components/editor/FileTree.vue'
import EditorTabs from '../components/editor/EditorTabs.vue'
import CodeEditor from '../components/editor/CodeEditor.vue'
import SqlitePanel from '../components/editor/SqlitePanel.vue'
import Splitter from '../components/Splitter.vue'
import { languageFor } from '../components/editor/editorTheme.js'
import { useEditorStore, isDbPath } from '../stores/editor.js'
import { useAuthStore } from '../stores/auth.js'
import { listFiles, uploadFile } from '../api/files.js'
import { fetchPref, savePref } from '../api/prefs.js'
import { reloadScript } from '../api/scripts.js'
import { matchesShortcut, isInEditor } from '../utils/shortcuts.js'

const store = useEditorStore()
const auth = useAuthStore()
const files = ref([])
const treeWidth = ref(320)
const fontSize = ref(14)
const editors = new Map()
const language = computed(() => {
  if (store.activeTab?.kind === 'sqlite') return 'SQLite'
  return languageFor(store.activePath || '').name
})
let timer
let widthChanged = false
let alive = true

async function run(action) {
  try { return await action() } catch (error) {
    if (error !== 'cancel' && error !== 'close') ElMessage.error(error.message || '操作失败')
  }
}
async function refresh() {
  void store.loadRoot()
  const result = await listFiles()
  if (alive) files.value = result
}
function resize(delta) {
  widthChanged = true
  treeWidth.value = Math.max(180, Math.min(600, treeWidth.value + delta))
  clearTimeout(timer)
  timer = setTimeout(() => { timer = undefined; void run(() => savePref('ui.editor', { treeWidth: treeWidth.value })) }, 600)
}
async function confirmClose(tab) {
  try {
    await ElMessageBox.confirm(`保存对「${tab.path}」的修改？`, '未保存的文件', {
      confirmButtonText: '保存', cancelButtonText: '不保存', distinguishCancelAndClose: true,
      showClose: true, closeOnClickModal: false,
    })
    return 'save'
  } catch (action) {
    return action === 'cancel' ? 'discard' : 'cancel'
  }
}
function validPath(path) {
  return !!path && !path.startsWith('/') && !path.includes('\\') && !path.split('/').some(part => !part || part === '.' || part === '..')
}
async function promptPath(title, initial = '') {
  const { value } = await ElMessageBox.prompt(`请输入相对 ${store.rootName} 的文件路径`, title, {
    inputValue: initial, confirmButtonText: '确定', cancelButtonText: '取消',
    inputValidator: value => validPath(value) || '请输入有效的相对路径，不允许空段或上级目录',
  })
  if (!validPath(value)) throw new Error('请输入有效的相对路径')
  return value
}
function openPath(path) {
  return run(() => store.open(path))
}
async function action(name) {
  await run(async () => {
    switch (name) {
      case 'save': return store.save()
      case 'refresh': return refresh()
      case 'reload': {
        const rel = store.activePath
        if (!rel || store.activeTab?.kind === 'sqlite') return
        // 只对 .py 生效；非 .py 时菜单项已置灰，这里再兜一层。
        if (!rel.toLowerCase().endsWith('.py')) return
        // 传相对路径（相对于沙箱根目录），后端用它匹配模块的 relativeFilename；
        // 后端那个值带前导 /，这里补上前导斜杠保持一致。
        await reloadScript(`/${rel.replace(/^\/+/, '')}`)
        ElMessage.success('已提交脚本重载请求')
        return
      }
      case 'new': {
        const path = await promptPath('新建文件')
        // 上传可能覆盖同名文件，新建必须先确认服务端列表中不存在。
        const current = await listFiles()
        if (current.some(file => file.path === path)) throw new Error('文件已存在，请打开文件编辑')
        await uploadFile(path, '')
        await refresh()
        return store.open(path)
      }
      case 'rename': {
        if (!store.activeTab || store.activeTab.busy || store.activeTab.kind === 'sqlite') return
        const path = await promptPath('重命名当前文件', store.activePath)
        if (path === store.activePath) return
        const current = await listFiles()
        if (current.some(file => file.path === path)) throw new Error('目标文件已存在')
        await store.rename(path)
        return refresh()
      }
      case 'delete':
        if (!store.activeTab || store.activeTab.busy || store.activeTab.kind === 'sqlite') return
        await ElMessageBox.confirm(`永久删除「${store.activePath}」？未保存的修改也将丢弃。`, '删除文件', { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' })
        await store.deleteCurrent()
        return refresh()
      case 'zoomIn': fontSize.value = Math.min(32, fontSize.value + 1); return
      case 'zoomOut': fontSize.value = Math.max(10, fontSize.value - 1); return
      default: return editors.get(store.activeTab?.id)?.command(name)
    }
  })
}
function beforeUnload(event) {
  if (!store.dirty) return
  event.preventDefault()
  event.returnValue = ''
}
function pageHide() { void store.releaseAll({ keepalive: true }) }
function keydown(event) {
  // 焦点在 CodeMirror 内部时由它的 Mod-s 独占处理：事件仍会冒泡到 window，
  // 这里再拦一次就会保存两次。
  if (isInEditor(event)) return
  if (matchesShortcut(event, 'save')) {
    event.preventDefault()
    void action('save')
  }
}
onBeforeRouteLeave(async () => {
  for (const tab of [...store.tabs]) {
    if (tab.dirty && tab.kind !== 'sqlite') {
      const decision = await confirmClose(tab)
      if (decision === 'cancel') return false
      if (decision === 'save') {
        try { if (!await store.save(tab.path)) return false } catch (error) { ElMessage.error(error.message); return false }
      }
    }
  }
  await store.releaseAll()
  return true
})
onMounted(() => {
  void run(refresh)
  void run(async () => {
    const pref = await fetchPref('ui.editor')
    if (alive && !widthChanged && Number.isFinite(pref?.value?.treeWidth)) treeWidth.value = Math.max(180, Math.min(600, pref.value.treeWidth))
  })
  window.addEventListener('beforeunload', beforeUnload)
  window.addEventListener('pagehide', pageHide)
  window.addEventListener('keydown', keydown)
})
onBeforeUnmount(() => {
  alive = false
  if (timer !== undefined) {
    clearTimeout(timer)
    void run(() => savePref('ui.editor', { treeWidth: treeWidth.value }))
  }
  window.removeEventListener('beforeunload', beforeUnload)
  window.removeEventListener('pagehide', pageHide)
  window.removeEventListener('keydown', keydown)
  void store.dispose()
})
</script>

<template>
  <main class="flex h-dvh flex-col overflow-hidden bg-[#1e1e1e] text-[#d4d4d4]">
    <EditorMenuBar :active-path="store.activeTab?.kind === 'sqlite' ? '' : store.activePath" @action="action" />
    <div class="flex min-h-0 flex-1">
      <aside class="shrink-0" :style="{ width: `${treeWidth}px` }">
        <FileTree :files="files" :active-path="store.activePath" @open="openPath" />
      </aside>
      <Splitter orientation="v" @delta="resize" />
      <section class="flex min-w-0 flex-1 flex-col" aria-label="文件编辑工作区">
        <EditorTabs :tabs="store.tabs" :active-path="store.activePath" @select="store.select" @close="path => run(() => store.close(path, confirmClose))" />
        <div class="min-h-0 flex-1">
          <template v-for="tab in store.tabs" :key="tab.id">
            <SqlitePanel v-if="tab.kind === 'sqlite'" v-show="tab.path === store.activePath" :path="tab.path" />
            <CodeEditor v-else v-show="tab.path === store.activePath" :ref="editor => editor ? editors.set(tab.id, editor) : editors.delete(tab.id)" :path="tab.path" :content="tab.content" :active="tab.path === store.activePath" :font-size="fontSize" @change="content => store.update(tab.path, content)" @cursor="cursor => tab.cursor = cursor" @save="action('save')" @reload="action('reload')" />
          </template>
          <div v-if="!store.tabs.length" class="flex h-full items-center justify-center text-sm text-[#858585]">从左侧选择文件开始编辑</div>
        </div>
      </section>
    </div>
    <EditorStatusBar :tab="store.activeTab?.kind === 'sqlite' ? { ...store.activeTab, dirty: false } : store.activeTab" :language="language" :cursor="store.activeTab?.kind === 'sqlite' ? { line: 1, column: 1 } : store.activeTab?.cursor" :font-size="fontSize" :logged-in="!!(auth.access || auth.refresh)" />
  </main>
</template>
