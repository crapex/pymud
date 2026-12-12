import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import * as files from '../api/files.js'

export function isDbPath(path) {
  const lower = String(path || '').toLowerCase()
  return ['.db', '.sqlite', '.sqlite3'].some(ext => lower.endsWith(ext))
}

export const useEditorStore = defineStore('editor', () => {
  const rootPath = ref('')
  const rootName = ref('')
  const tabs = ref([])
  const activePath = ref(null)
  const activeTab = computed(() => tabs.value.find(tab => tab.path === activePath.value))
  const dirty = computed(() => tabs.value.some(tab => tab.dirty && tab.kind !== 'sqlite'))
  const opening = new Map()
  const locks = new Set()
  let generation = 0
  let nextId = 0

  async function loadRoot() {
    try {
      const root = await files.fetchFilesRoot()
      rootPath.value = root.path
      rootName.value = root.name
    } catch {
      rootPath.value = ''
      rootName.value = '根目录'
    }
  }
  function select(path) {
    if (tabs.value.some(tab => tab.path === path)) activePath.value = path
  }
  async function open(path) {
    if (isDbPath(path)) return openDatabase(path)
    if (tabs.value.some(tab => tab.path === path)) return select(path)
    if (opening.has(path)) return opening.get(path)
    const version = generation
    const task = (async () => {
      await files.lockFile(path)
      locks.add(path)
      try {
        const { content } = await files.readFile(path)
        if (version !== generation) { await unlock(path); return }
        tabs.value.push({ id: ++nextId, path, content, savedContent: content, dirty: false, busy: false, cursor: { line: 1, column: 1 }, kind: 'text' })
        activePath.value = path
      } catch (error) {
        await unlock(path).catch(() => {})
        throw error
      }
    })()
    opening.set(path, task)
    try { return await task } finally { opening.delete(path) }
  }
  async function openDatabase(path) {
    if (tabs.value.some(tab => tab.path === path)) return select(path)
    tabs.value.push({ id: ++nextId, path, kind: 'sqlite', dirty: false, busy: false })
    activePath.value = path
  }
  async function unlock(path, opts) {
    if (!locks.has(path)) return
    await files.unlockFile(path, ...(opts ? [opts] : []))
    locks.delete(path)
  }
  function update(path, content) {
    const tab = tabs.value.find(tab => tab.path === path)
    if (!tab || tab.kind === 'sqlite') return
    tab.content = content
    tab.dirty = tab.content !== tab.savedContent
  }
  async function save(path = activePath.value) {
    const tab = tabs.value.find(tab => tab.path === path)
    if (!tab || tab.busy || tab.kind === 'sqlite') return false
    tab.busy = true
    const content = tab.content
    try {
      await files.lockFile(path)
      locks.add(path)
      await files.saveFile(path, content)
      tab.savedContent = content
      tab.dirty = tab.content !== content
      return !tab.dirty
    } finally { tab.busy = false }
  }
  function remove(path) {
    const index = tabs.value.findIndex(tab => tab.path === path)
    if (index < 0) return
    tabs.value.splice(index, 1)
    if (activePath.value === path) activePath.value = tabs.value[Math.min(index, tabs.value.length - 1)]?.path ?? null
  }
  async function close(path, confirm) {
    const tab = tabs.value.find(tab => tab.path === path)
    if (!tab || tab.busy) return false
    if (tab.kind === 'sqlite') {
      remove(path)
      return true
    }
    if (tab.dirty) {
      const decision = confirm ? await confirm(tab) : 'cancel'
      if (decision === 'cancel') return false
      if (decision === 'save' && !await save(path)) return false
    }
    await unlock(path)
    remove(path)
    return true
  }
  async function rename(to) {
    const tab = activeTab.value
    if (!tab || tab.busy || tab.path === to || tab.kind === 'sqlite') return
    if (tabs.value.some(other => other.path === to)) throw new Error('目标文件已打开')
    const from = tab.path
    tab.busy = true
    try {
      await files.renameFile(from, to)
      // 服务端重命名释放旧锁；先更新真实路径，即使新锁失败也不能丢失编辑内容。
      locks.delete(from)
      tab.path = to; activePath.value = to
      await files.lockFile(to)
      locks.add(to)
    } finally { tab.busy = false }
  }
  async function deleteCurrent() {
    const tab = activeTab.value
    if (!tab || tab.busy || tab.kind === 'sqlite') return
    tab.busy = true
    try {
      await files.deleteFile(tab.path)
      // 删除成功后仍尝试解锁；解锁失败留在待释放集合，离页时再试。
      await unlock(tab.path).catch(() => {})
      remove(tab.path)
    } finally { tab.busy = false }
  }
  async function releaseAll(opts) {
    ++generation
    return Promise.allSettled([...locks].map(path => unlock(path, opts)))
  }
  async function dispose() {
    await releaseAll()
    tabs.value = []; activePath.value = null
  }
  return { rootPath, rootName, loadRoot, tabs, activePath, activeTab, dirty, open, openDatabase, select, update, save, close, rename, deleteCurrent, releaseAll, dispose }
})
