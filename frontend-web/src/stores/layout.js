import { effectScope, onScopeDispose, ref, watch } from 'vue'
import { defineStore } from 'pinia'
import { usePanelsStore } from './panels.js'
import { usePanesStore } from './panes.js'
import { useAuthStore } from './auth.js'
import { fetchPref, savePref } from '../api/prefs.js'

const STORAGE_KEY = 'pymud.layout.v1'
const PREF_KEY = 'ui.layout'
const isObject = value => value !== null && typeof value === 'object' && !Array.isArray(value)
const isRecord = record => isObject(record) && isObject(record.value) && Number.isFinite(record.updated_at) && record.updated_at >= 0
const sameSnapshot = (local, server) =>
  local.sidebarWidth === server.sidebarWidth &&
  local.sidebarCollapsed === server.sidebarCollapsed &&
  local.statusHeight === server.statusHeight &&
  Boolean(local.overviewCollapsed) === Boolean(server.overviewCollapsed) &&
  isObject(server.panelSizes) &&
  Object.keys(local.panelSizes).length === Object.keys(server.panelSizes).length &&
  Object.entries(local.panelSizes).every(([id, size]) => server.panelSizes[id] === size)

export const useLayoutStore = defineStore('layout', () => {
  const panels = usePanelsStore()
  const panes = usePanesStore()
  const auth = useAuthStore()
  // Overview 折叠态属于布局偏好：旧快照缺该字段按展开（false）处理
  const overviewCollapsed = ref(false)
  const scope = effectScope()
  let applying = false
  let started = false
  let timer
  let revision = 0
  let hydration = 0
  let updatedAt = 0

  function snapshot() {
    return {
      sidebarWidth: panels.width,
      sidebarCollapsed: panels.collapsed,
      statusHeight: panes.statusHeight,
      overviewCollapsed: overviewCollapsed.value,
      panelSizes: { ...panels.panelSizes },
    }
  }

  function apply(snap) {
    snap = isObject(snap) ? snap : {}
    applying = true
    try {
      panels.setWidth(Number.isFinite(snap.sidebarWidth) ? snap.sidebarWidth : 320)
      panels.setCollapsed(typeof snap.sidebarCollapsed === 'boolean' ? snap.sidebarCollapsed : false)
      if (Number.isFinite(snap.statusHeight) && snap.statusHeight > 0) panes.setStatusHeight(snap.statusHeight)
      else panes.statusHeight = 0
      overviewCollapsed.value = snap.overviewCollapsed === true
      panels.panelSizes = isObject(snap.panelSizes)
        ? Object.fromEntries(Object.entries(snap.panelSizes).filter(([, size]) => Number.isFinite(size) && size >= 60))
        : {}
    } finally {
      applying = false
    }
  }

  function writeLocal(record) {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(record))
    } catch (error) {
      console.warn('布局本地保存失败：', error)
    }
  }

  async function upload(value, version) {
    const token = auth.access
    const saved = await savePref(PREF_KEY, value)
    // 请求途中若发生新拖动或切换登录态，旧响应不能覆盖新快照。
    if (version !== revision || auth.access !== token || !isRecord(saved)) return
    updatedAt = saved.updated_at
    writeLocal({ value, updated_at: updatedAt })
  }

  async function hydrate() {
    const request = ++hydration
    const version = revision
    try {
      const local = JSON.parse(localStorage.getItem(STORAGE_KEY))
      if (!timer && isRecord(local)) {
        apply(local.value)
        updatedAt = local.updated_at
      }
    } catch (error) {
      console.warn('布局本地读取失败：', error)
    }
    if (!auth.access) return
    const token = auth.access
    try {
      const server = await fetchPref(PREF_KEY)
      if (request !== hydration || version !== revision || token !== auth.access) return
      if (server === null) {
        await upload(snapshot(), version)
      } else if (isRecord(server) && server.updated_at > updatedAt) {
        clearTimeout(timer)
        timer = undefined
        apply(server.value)
        updatedAt = server.updated_at
        writeLocal({ value: snapshot(), updated_at: updatedAt })
      } else if (isRecord(server) && !sameSnapshot(snapshot(), server.value)) {
        await upload(snapshot(), version)
      }
    } catch (error) {
      console.warn('布局服务端同步失败，继续使用本地布局：', error)
    }
  }

  async function flush() {
    if (timer === undefined) return
    clearTimeout(timer)
    timer = undefined
    const value = snapshot()
    const version = revision
    writeLocal({ value, updated_at: updatedAt })
    if (!auth.access) return
    try {
      await upload(value, version)
    } catch (error) {
      console.warn('布局服务端保存失败，已保留本地布局：', error)
    }
  }

  function persist() {
    if (applying) return
    updatedAt = Date.now()
    ++revision
    clearTimeout(timer)
    timer = setTimeout(flush, 600)
  }

  function flushHidden() {
    if (document.visibilityState === 'hidden') void flush()
  }

  function start() {
    if (started) return
    started = true
    const store = useLayoutStore()
    // 同步监听让 apply 的抑制标志覆盖写回全过程，避免排队后自触发。
    scope.run(() => watch(
      () => [panels.width, panels.collapsed, panels.panelSizes, panes.statusHeight, overviewCollapsed.value],
      () => { if (!applying) store.persist() },
      { deep: true, flush: 'sync' },
    ))
  }

  window.addEventListener('beforeunload', flush)
  document.addEventListener('visibilitychange', flushHidden)
  onScopeDispose(() => {
    clearTimeout(timer)
    window.removeEventListener('beforeunload', flush)
    document.removeEventListener('visibilitychange', flushHidden)
  })
  function toggleOverviewCollapsed() {
    overviewCollapsed.value = !overviewCollapsed.value
  }

  return { overviewCollapsed, toggleOverviewCollapsed, snapshot, apply, hydrate, persist, start }
})
