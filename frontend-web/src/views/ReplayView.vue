<script setup>
// 日志回放页（/replay）：独立路由、只读终端、数据全部来自持久化会话库。
// 状态（会话 / 筛选 / 搜索 / 视图开关 / 定位 seq）写入 URL，刷新与分享可复现现场。
//
// **M6 迁移**（专文 §7.6）：终端宿主已从 xterm.js 换成**新引擎**
// （`components/ReplayTerminal.vue` + `terminal/view/mount.ts`）→ 回放与实时
// 终端**同一套渲染口径**（宽度裁决第一层 + 行来源层 + 渲染层反查）。
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useReplayStore, setReplayRenderContext } from '../stores/replay.js'
import { useConfigStore } from '../stores/config.js'
import { toLineRecords } from '../composables/useMudSocket.js'
import { useThemeVars } from '../composables/useThemeVars.js'
import {
  clearSessionEvents,
  clearSessionLoggerLogs,
  deleteSessionEvents,
  deleteSessionLoggerLogs,
  fetchPersistedSessions,
} from '../api/events.js'
import { downloadExport } from '../api/export.js'
import { compactAllStorage } from '../api/storage.js'
import { renderExport } from '../utils/replayRender.js'
import { setPageTitle } from '../appTitle.js'
import ReplayToolbar from '../components/ReplayToolbar.vue'
import ReplayTerminal from '../components/ReplayTerminal.vue'
import LogsSourcePanel from '../components/LogsSourcePanel.vue'
import BroadcastHistoryPanel from '../components/BroadcastHistoryPanel.vue'

const route = useRoute()
const router = useRouter()
const store = useReplayStore()
const config = useConfigStore()
// 主题变量挂在回放页根节点上：页面底色 / 文字 / 边框等跟随终端主题的亮暗档位。
const themeVars = useThemeVars()

const terminalRef = ref(null)
const persisted = ref([])
const exporting = ref(false)
const locationSeq = ref(null)
const urlReady = ref(false)
const mutating = ref(false)
const storageBusy = ref(false)
const storageResult = ref(null)

/** 服务端日志 / 广播历史筛选（各自命名空间，写入 URL 时不与终端筛选冲突）。 */
function readLogsFilters(query) {
  return {
    level: typeof query.log_level === 'string' ? query.log_level : '',
    logger: typeof query.log_logger === 'string' ? query.log_logger : '',
    keyword: typeof query.log_keyword === 'string' ? query.log_keyword : '',
    request_id: typeof query.log_request_id === 'string' ? query.log_request_id : '',
    since: typeof query.log_since === 'string' ? query.log_since : '',
    until: typeof query.log_until === 'string' ? query.log_until : '',
  }
}

function readBroadcastFilters(query) {
  return {
    session: typeof query.bsession === 'string' ? query.bsession : '',
    panel: typeof query.bpanel === 'string' ? query.bpanel : '',
    q: typeof query.bq === 'string' ? query.bq : '',
    since: typeof query.bsince === 'string' ? query.bsince : '',
    until: typeof query.buntil === 'string' ? query.buntil : '',
  }
}

const logsFilters = ref(readLogsFilters(route.query || {}))
const broadcastFilters = ref(readBroadcastFilters(route.query || {}))

// setup 阶段就把非终端来源同步进 store，避免首帧误挂载终端
if (route.query?.src === 'logs' || route.query?.src === 'broadcast') {
  store.source = route.query.src
}

const sessionOptions = computed(() => {
  const list = [...persisted.value]
  if (store.session && !list.some((item) => item.name === store.session)) {
    list.unshift({
      name: store.session,
      rows: store.source === 'events' ? store.total : 0,
      logger_rows: store.source === 'logger' ? store.total : 0,
    })
  }
  return list
})

const seqText = computed(() => {
  if (!store.items.length) return '无记录'
  const { min, max } = store.seqRange
  return `已载入 seq ${min}–${max}`
})

// 当前选定的历史会话库（从列表里取大小 / 错误等概况）
const currentPersisted = computed(() => {
  if (!store.session) return null
  return persisted.value.find((item) => item.name === store.session) || null
})

const dbSizeText = computed(() => {
  const item = currentPersisted.value
  if (!item || !Number.isFinite(Number(item.size_bytes))) return '—'
  return formatBytes(Number(item.size_bytes))
})

/** 字节数格式化（与日志页一致）。 */
function formatBytes(bytes) {
  const n = Number(bytes) || 0
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / 1024 / 1024).toFixed(2)} MB`
}

/** 本地时间输入（datetime-local）→ UTC ISO8601 字符串；空值返回空串。 */
function toIsoUtc(localText) {
  if (!localText) return ''
  const date = new Date(localText)
  if (Number.isNaN(date.getTime())) return ''
  return date.toISOString()
}

/** 从 URL query 读出筛选/视图状态。 */
function readQueryState(query) {
  return {
    session: typeof query.session === 'string' ? query.session : '',
    source: ['logger', 'logs', 'broadcast'].includes(query.src) ? query.src : 'events',
    logger: typeof query.logger === 'string' ? query.logger : '',
    loggerRun: typeof query.logger_run === 'string' ? query.logger_run : '',
    logs: readLogsFilters(query),
    broadcast: readBroadcastFilters(query),
    filters: {
      since: typeof query.since === 'string' ? query.since : '',
      until: typeof query.until === 'string' ? query.until : '',
      kinds: typeof query.kind === 'string' && query.kind
        ? query.kind.split(',').filter(Boolean)
        : [],
    },
    timestamps: ['ms', 's', 'off'].includes(query.ts) ? query.ts : 'ms',
    rawView: query.raw === '1',
    display: {
      client_input: query.input !== '0',
      watcher_debug: query.watcher !== '0',
      gmcp_info: query.gmcp !== '0',
      msdp_info: query.msdp !== '0',
      mssp_info: query.mssp !== '0',
    },
    search: {
      query: typeof query.q === 'string' ? query.q : '',
      mode: query.qm === 'raw' ? 'raw' : 'text',
      scope: query.qs === 'global' ? 'global' : 'loaded',
    },
    seq: Number.isFinite(Number(query.seq)) && query.seq ? Number(query.seq) : null,
  }
}

/** 当前状态 → URL query（默认值省略，保持链接短）。 */
function buildQuery() {
  const query = {}
  const isSessionSource = store.source === 'events' || store.source === 'logger'
  if (store.source !== 'events') query.src = store.source
  if (isSessionSource) {
    if (store.session) query.session = store.session
    if (store.source === 'logger' && store.logger) query.logger = store.logger
    if (store.source === 'logger' && store.loggerRun) query.logger_run = store.loggerRun
    if (store.filters.since) query.since = store.filters.since
    if (store.filters.until) query.until = store.filters.until
    if (store.source === 'events' && store.filters.kinds.length) query.kind = store.filters.kinds.join(',')
    if (store.timestamps !== 'ms') query.ts = store.timestamps
    if (store.rawView) query.raw = '1'
    if (!store.display.client_input) query.input = '0'
    if (!store.display.watcher_debug) query.watcher = '0'
    if (!store.display.gmcp_info) query.gmcp = '0'
    if (!store.display.msdp_info) query.msdp = '0'
    if (!store.display.mssp_info) query.mssp = '0'
    if (store.search.query) {
      query.q = store.search.query
      if (store.search.mode !== 'text') query.qm = store.search.mode
      if (store.search.scope !== 'loaded') query.qs = store.search.scope
    }
    if (locationSeq.value != null) query.seq = String(locationSeq.value)
  } else if (store.source === 'logs') {
    const f = logsFilters.value || {}
    if (f.level) query.log_level = f.level
    if (f.logger) query.log_logger = f.logger
    if (f.keyword) query.log_keyword = f.keyword
    if (f.request_id) query.log_request_id = f.request_id
    if (f.since) query.log_since = f.since
    if (f.until) query.log_until = f.until
  } else if (store.source === 'broadcast') {
    const f = broadcastFilters.value || {}
    if (f.session) query.bsession = f.session
    if (f.panel) query.bpanel = f.panel
    if (f.q) query.bq = f.q
    if (f.since) query.bsince = f.since
    if (f.until) query.buntil = f.until
  }
  return query
}

function syncUrl() {
  if (!urlReady.value) return
  const next = buildQuery()
  const current = route.query || {}
  const same = JSON.stringify(next) === JSON.stringify(
    Object.fromEntries(Object.entries(current).filter(([, v]) => v !== undefined))
  )
  if (same) return
  // 同路由 query 同步也会触发 router.afterEach → 它会把标题重置成静态 meta.title；
  // 这里在导航完成后按当前会话名再写一次，避免标题丢掉会话名。
  Promise.resolve(router.replace({ query: next }))
    .then(syncPageTitle)
    .catch(() => {})
}

async function refreshPersisted() {
  const data = await fetchPersistedSessions()
  if (data) persisted.value = data
}

async function selectSession(name) {
  const target = name || ''
  locationSeq.value = null
  store.clearSearch()
  // 切换会话保留当前筛选与视图开关（协议现场不丢）
  await store.open(target, {
    source: store.source,
    filters: { ...store.filters, kinds: [...store.filters.kinds] },
    timestamps: store.timestamps,
    rawView: store.rawView,
    showTriggerMarks: store.showTriggerMarks,
    display: { ...store.display },
  })
}

async function onManualSession(name) {
  await selectSession(name)
}

async function onSearch(payload) {
  const { query, mode, scope } = payload || {}
  const results = await store.searchFor(query, mode, scope)
  if (!results.length) return
  store.search.index = 0
  await locateSeq(results[0])
}

async function locateSeq(seq) {
  if (seq == null) return
  locationSeq.value = seq
  const { min, max } = store.seqRange
  const loaded = store.items.length > 0 && seq >= min && seq <= max
  if (!loaded) {
    await store.jumpToSeq(seq)
  }
  await nextTick()
  // 等终端把这一帧重写完（内容变了 → 行区间要重算 → 才能定位）。
  await new Promise((resolve) => requestAnimationFrame(() => resolve()))
  const terminal = terminalRef.value
  if (!terminal) return
  const s = store.search
  // ⚠️ v2 的回放终端**没有** xterm 的 SearchAddon：命中定位统一走
  //   「滚到该 seq 所在行 + 行级高亮」（搜索本身在 items 层做，见
  //   `stores/replay.js` 的 `searchFor`）。
  terminal.scrollToSeq(seq)
  terminal.highlightSeq(seq)
}

async function stepSearch(delta) {
  const s = store.search
  if (!s.results.length) return
  const total = s.results.length
  const base = s.index < 0 ? 0 : s.index
  const next = (base + delta + total) % total
  s.index = next
  await locateSeq(s.results[next])
}

function clearSearch() {
  store.clearSearch()
  terminalRef.value?.clearSearch?.()
}

async function onJump(seq) {
  if (!Number.isFinite(seq)) return
  const found = await store.jumpToSeq(seq)
  if (!found) {
    ElMessage.warning?.(`未找到 seq ${seq}（可能不在当前筛选条件内）`)
    return
  }
  await nextTick()
  await new Promise((resolve) => requestAnimationFrame(() => resolve()))
  terminalRef.value?.scrollToSeq(seq)
  terminalRef.value?.highlightSeq(seq)
  locationSeq.value = seq
}

/** 当前筛选/全库搜索条件能否作为删除条件（至少一个）。 */
function hasDeleteCondition() {
  return !!(
    store.filters.since
    || store.filters.until
    || store.filters.kinds.length
    || store.logger
    || store.loggerRun
    || store.search.query
  )
}

/** 删除当前筛选命中的记录（与日志页「删除筛选结果」同款语义）。 */
async function onDeleteFiltered() {
  if (!store.session || mutating.value) return
  if (!hasDeleteCondition()) {
    ElMessage.warning('请先设置至少一个筛选条件（时间 / 类型 / 搜索词），再删除命中的记录')
    return
  }
  const params = {
    since: store.filters.since || undefined,
    until: store.filters.until || undefined,
  }
  if (store.source === 'events' && store.filters.kinds.length) {
    params.kind = store.filters.kinds
  }
  if (store.source === 'logger') {
    if (store.logger) params.logger = store.logger
    if (store.loggerRun) params.run = store.loggerRun
  }
  if (store.search.query) {
    // 搜索词是当前筛选条件之一（无论窗口内还是全库检索），后端按同语义删除
    params.q = store.search.query
    params.q_mode = store.search.mode
  }
  mutating.value = true
  try {
    const data = store.source === 'logger'
      ? await deleteSessionLoggerLogs(store.session, params)
      : await deleteSessionEvents(store.session, params)
    ElMessage.success(`已删除 ${data?.deleted || 0} 条记录`)
    locationSeq.value = null
    store.clearSearch()
    await store.loadInitial()
    await refreshPersisted()
  } catch (e) {
    ElMessage.error(e?.message || '删除记录失败')
  } finally {
    mutating.value = false
  }
}

/** 清空当前会话库的全部记录：不可恢复，必须二次确认。 */
async function onClearAll() {
  if (!store.session || mutating.value) return
  try {
    const label = store.source === 'logger' ? 'Logger 日志' : '回放记录'
    await ElMessageBox.confirm(
      `将清空会话库「${store.session}」的全部${label}，且无法恢复。确定继续吗？`,
      '清空当前会话库',
      { type: 'warning', confirmButtonText: '清空', cancelButtonText: '取消' }
    )
  } catch {
    return // 用户取消
  }
  mutating.value = true
  try {
    const data = store.source === 'logger'
      ? await clearSessionLoggerLogs(store.session)
      : await clearSessionEvents(store.session)
    ElMessage.success(`已清空 ${data?.deleted || 0} 条记录`)
    locationSeq.value = null
    store.clearSearch()
    await store.loadInitial()
    await refreshPersisted()
  } catch (e) {
    ElMessage.error(e?.message || '清空会话库失败')
  } finally {
    mutating.value = false
  }
}

/** 回收全部受管数据库空间（app / 独立日志库 / 会话库），展示逐库结果。 */
async function onCompactAllStorage() {
  if (storageBusy.value) return
  storageBusy.value = true
  try {
    const data = await compactAllStorage()
    storageResult.value = data || null
    const failed = Number(data?.summary?.failed || 0)
    if (failed > 0) {
      ElMessage.warning?.(`已回收 ${formatBytes(data?.summary?.reclaimed || 0)}，其中 ${failed} 个数据库失败`)
    } else {
      ElMessage.success?.(`已回收 ${formatBytes(data?.summary?.reclaimed || 0)} 空间`)
    }
  } catch (e) {
    ElMessage.error?.(e?.message || '回收数据库空间失败')
  } finally {
    storageBusy.value = false
  }
}

/**
 * 手动向前翻一页（状态条按钮）。
 *
 * 终端滚到顶部会自动加载，但内容不足一屏时滚不动；这里给一个显式入口。
 */
async function onLoadOlder() {
  if (!store.session || store.loading || !store.hasMore) return
  await store.loadOlder()
}

/**
 * 手动加载更新的记录（状态条按钮）。
 *
 * 只有跳转到较早的 seq 之后才有更新的记录可载（首屏取的就是最新一页）。
 */
async function onLoadNewer() {
  if (!store.session || store.loading || !store.hasNewer) return
  await store.loadNewer()
}

function triggerDownload(blob, filename) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}

async function onExport({ scope, format }) {
  if (!store.session || exporting.value) return
  exporting.value = true
  try {
    if (scope === 'loaded') {
      const content = renderExport(store.items, format)
      const prefix = store.source === 'logger' ? 'logger-' : ''
      triggerDownload(new Blob([content], { type: 'text/plain;charset=utf-8' }), `${store.session}-${prefix}loaded.${format}`)
      return
    }
    const params = {
      source: store.source,
      format,
      session: store.session,
      since: store.filters.since || undefined,
      until: store.filters.until || undefined,
    }
    if (store.source === 'events' && store.filters.kinds.length) {
      params.kind = store.filters.kinds
    }
    if (store.source === 'logger') {
      if (store.logger) params.logger = store.logger
      if (store.loggerRun) params.run = store.loggerRun
    }
    // 全库检索条件下的「导出全部」带上搜索条件
    if (store.search.query && store.search.scope === 'global') {
      params.q = store.search.query
      params.q_mode = store.search.mode
    }
    const { blob, filename } = await downloadExport(params)
    triggerDownload(blob, filename)
  } catch (e) {
    ElMessage.error?.(e?.message || '导出失败')
  } finally {
    exporting.value = false
  }
}

/** 页面标题带当前会话名（路由 afterEach 先写入「日志回放」基础名）。 */
function syncPageTitle() {
  setPageTitle(store.session ? `日志回放 - ${store.session}` : '日志回放')
}

watch(
  () => store.session,
  syncPageTitle,
  { immediate: true },
)

// 状态变化 → 写回 URL
watch(
  () => [
    store.session,
    store.source,
    store.logger,
    store.loggerRun,
    store.filters.since,
    store.filters.until,
    store.filters.kinds.join(','),
    store.timestamps,
    store.rawView,
    store.display.client_input,
    store.display.watcher_debug,
    store.display.gmcp_info,
    store.display.msdp_info,
    store.display.mssp_info,
    store.search.query,
    store.search.mode,
    store.search.scope,
    locationSeq.value,
    logsFilters.value.level,
    logsFilters.value.logger,
    logsFilters.value.keyword,
    logsFilters.value.request_id,
    logsFilters.value.since,
    logsFilters.value.until,
    broadcastFilters.value.session,
    broadcastFilters.value.panel,
    broadcastFilters.value.q,
    broadcastFilters.value.since,
    broadcastFilters.value.until,
  ],
  syncUrl,
)

onMounted(async () => {
  // 样式（frameConfig）没到位前渲染会得到错误默认值 —— 等它加载完再注入上下文
  await config.loadStyles()
  setReplayRenderContext(config.frameConfig, toLineRecords)
  await refreshPersisted()

  const state = readQueryState(route.query || {})
  logsFilters.value = { ...state.logs }
  broadcastFilters.value = { ...state.broadcast }

  if (state.source === 'logs' || state.source === 'broadcast') {
    // 服务端日志 / 广播历史由各自面板取数，不加载会话库
    store.source = state.source
    store.loaded = true
  } else {
    const initial = state.session || persisted.value[0]?.name || ''
    if (initial) {
      await store.open(initial, {
        source: state.source,
        logger: state.logger,
        loggerRun: state.loggerRun,
        filters: state.filters,
        timestamps: state.timestamps,
        rawView: state.rawView,
        display: state.display,
      })
    }
    if (state.search.query) {
      const results = await store.searchFor(state.search.query, state.search.mode, state.search.scope)
      if (results.length) store.search.index = 0
    }
    urlReady.value = true
    if (state.seq != null) {
      await onJump(state.seq)
    }
    return
  }
  urlReady.value = true
})
</script>

<template>
  <div :style="themeVars" class="flex h-screen min-h-0 flex-col bg-[var(--pymud-window-bg)] text-[13px] text-[var(--pymud-ui-fg)]">
    <ReplayToolbar
      :persisted="sessionOptions"
      :session="store.session || ''"
      :loading="store.loading"
      :exporting="exporting"
      :storage-busy="storageBusy"
      @select-session="selectSession"
      @manual-session="onManualSession"
      @refresh="refreshPersisted"
      @search="onSearch"
      @search-prev="stepSearch(-1)"
      @search-next="stepSearch(1)"
      @clear-search="clearSearch"
      @export="onExport"
      @jump="onJump"
      @delete-filtered="onDeleteFiltered"
      @clear-all="onClearAll"
      @compact-all="onCompactAllStorage"
    />

    <!-- 全库回收结果（逐库 before/after/error + 汇总） -->
    <div
      v-if="storageResult"
      data-testid="storage-result"
      class="border-b border-[var(--pymud-ui-border)] bg-[var(--pymud-ui-surface)] px-3 py-1.5 text-[12px]"
    >
      <div class="mb-1 flex flex-wrap items-center gap-3">
        <span>
          全库回收完成：{{ storageResult.summary?.count ?? 0 }} 个库，
          失败 {{ storageResult.summary?.failed ?? 0 }} 个，
          共回收 {{ formatBytes(storageResult.summary?.reclaimed || 0) }}
        </span>
        <button
          type="button"
          data-testid="storage-result-close"
          class="border border-[var(--pymud-ui-border)] px-1.5 py-0.5 hover:bg-[var(--pymud-ui-surface-2)]"
          @click="storageResult = null"
        >关闭</button>
      </div>
      <div
        v-for="item in (storageResult.items || [])"
        :key="item.path"
        data-testid="storage-result-item"
        class="text-[var(--pymud-ui-dim)]"
      >
        {{ item.kind }} · {{ item.name }} ·
        <template v-if="item.error">失败：{{ item.error }}</template>
        <template v-else>
          {{ formatBytes(item.size_before) }} → {{ formatBytes(item.size_after) }}
          （回收 {{ formatBytes(item.reclaimed) }}）
        </template>
      </div>
    </div>

    <div
      v-if="store.source === 'logs'"
      class="min-h-0 flex-1"
    >
      <LogsSourcePanel v-model:filters="logsFilters" />
    </div>

    <div
      v-else-if="store.source === 'broadcast'"
      class="min-h-0 flex-1"
    >
      <BroadcastHistoryPanel v-model:filters="broadcastFilters" />
    </div>

    <template v-else>
    <p
      v-if="store.error"
      data-testid="replay-error"
      class="border-b border-[var(--pymud-ui-border)] bg-[var(--pymud-ui-danger-bg)] px-3 py-1 text-[12px] text-[var(--pymud-ui-danger)]"
    >
      {{ store.error }}
    </p>

    <!-- 全库搜索命中列表（仅全局搜索时显示） -->
    <div
      v-if="store.search.scope === 'global' && store.search.hits.length"
      data-testid="replay-global-hits"
      class="max-h-32 shrink-0 overflow-y-auto border-b border-[var(--pymud-ui-border)] bg-[var(--pymud-ui-surface)] px-3 py-1 text-[12px]"
    >
      <div class="mb-1 text-[var(--pymud-ui-dim)]">全库命中 {{ store.search.total }} 条（点击定位）</div>
      <button
        v-for="hit in store.search.hits"
        :key="hit.seq"
        type="button"
        class="mr-2 mb-1 inline-block rounded border px-1.5 py-0.5"
        :class="hit.seq === locationSeq
          ? 'border-[var(--pymud-ui-accent-2)] bg-[var(--pymud-ui-accent-2)] text-white'
          : 'border-[var(--pymud-ui-border)] hover:bg-[var(--pymud-ui-surface-2)]'"
        :data-testid="`replay-hit-${hit.seq}`"
        @click="locateSeq(hit.seq)"
      >#{{ hit.seq }} {{ hit.kind }}</button>
    </div>

    <div class="min-h-0 flex-1">
      <ReplayTerminal ref="terminalRef" />
    </div>

    <div
      class="flex flex-wrap items-center gap-x-4 border-t border-[var(--pymud-ui-border)] bg-[var(--pymud-ui-surface)] px-3 py-1 text-[12px] text-[var(--pymud-ui-dim)]"
      data-testid="replay-status"
    >
      <span data-testid="replay-seq-range">{{ seqText }}</span>
      <span data-testid="replay-total">共 {{ store.total }} 条</span>
      <span data-testid="replay-db-size">数据库 {{ dbSizeText }}</span>
      <span v-if="store.loading" data-testid="replay-loading">正在加载…</span>
      <button
        v-if="store.hasMore"
        type="button"
        data-testid="replay-has-more"
        class="underline decoration-dotted underline-offset-2 hover:text-[var(--pymud-ui-fg)]"
        title="滚动到顶部会自动加载更早记录；也可点击此处立即加载"
        @click="onLoadOlder"
      >向上滚动可加载更早记录</button>
      <button
        v-if="store.hasNewer"
        type="button"
        data-testid="replay-has-newer"
        class="underline decoration-dotted underline-offset-2 hover:text-[var(--pymud-ui-fg)]"
        title="滚动到底部会自动加载更新的记录；也可点击此处立即加载"
        @click="onLoadNewer"
      >向下滚动可加载更新记录</button>
      <span v-if="store.loaded && !store.persistence" data-testid="replay-no-persistence">
        未找到该会话的持久化库（可能未开启 trace 落库）
        <a href="/config" target="_blank" class="text-[var(--pymud-ui-accent)] hover:underline">去配置</a>
      </span>
      <span v-else-if="store.loaded && !store.items.length" data-testid="replay-empty-hint">
        没有匹配的记录；若尚未开启持久化 trace，请在
        <a href="/config" target="_blank" class="text-[var(--pymud-ui-accent)] hover:underline">配置 → persistence</a>
        中开启 trace_enabled
      </span>
    </div>
    </template>
  </div>
</template>
