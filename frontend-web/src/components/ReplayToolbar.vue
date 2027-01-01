<script setup>
// 回放页工具条：会话选择 / 时间范围 / kind 筛选 / 搜索 / 显示项 / 时间戳 / 导出 / 跳转 / 库管理。
import { computed, ref, watch } from 'vue'
import { useReplayStore } from '../stores/replay.js'

const props = defineProps({
  persisted: { type: Array, default: () => [] },
  session: { type: String, default: '' },
  loading: { type: Boolean, default: false },
  exporting: { type: Boolean, default: false },
  storageBusy: { type: Boolean, default: false },
})

const emit = defineEmits([
  'select-session',
  'manual-session',
  'refresh',
  'search',
  'search-prev',
  'search-next',
  'clear-search',
  'export',
  'jump',
  'delete-filtered',
  'clear-all',
  'compact-all',
])

const store = useReplayStore()
// 会话库相关的工具条控件只对 events / logger 有意义；logs / broadcast 由各自面板负责筛选
const isSessionSource = computed(() => store.source === 'events' || store.source === 'logger')

const KIND_OPTIONS = [
  { value: 'server_text', label: '服务端文本' },
  { value: 'client_input', label: '客户端输入' },
  { value: 'info', label: '信息' },
  { value: 'server_gmcp', label: 'GMCP' },
  { value: 'server_msdp', label: 'MSDP' },
  { value: 'server_mssp', label: 'MSSP' },
  { value: 'watcher_fired', label: 'Watcher' },
  { value: 'telnet_command', label: 'Telnet 命令' },
  { value: 'connection_opened', label: '连接' },
  { value: 'connection_closed', label: '断开' },
]

const loggerNames = computed(() => {
  const names = new Set()
  for (const row of store.loggerIndex || []) {
    if (row?.logger) names.add(row.logger)
  }
  return [...names]
})

const runOptions = computed(() => {
  const rows = store.loggerIndex || []
  const filtered = store.logger ? rows.filter((row) => row.logger === store.logger) : rows
  return [...new Set(filtered.map((row) => row.run).filter(Boolean))]
})

function changeSource(event) {
  store.setSource(event.target.value)
}

/** 会话下拉的条数：logger 来源显示 logger_logs 行数，事件回放显示 traces 行数。 */
function itemCount(item) {
  if (store.source === 'logger') return item?.logger_rows ?? 0
  return item?.rows ?? 0
}

function changeLogger(event) {
  store.setLogger(event.target.value)
}

function changeLoggerRun(event) {
  store.setLoggerRun(event.target.value)
}

const since = ref('')
const until = ref('')
const manualName = ref('')
const searchText = ref('')
const searchMode = ref('text')
const searchScope = ref('loaded')
const exportFormat = ref('ansi')
const jumpSeq = ref('')

// 外部（URL 恢复 / 重置）改动筛选条件时同步到输入框
watch(
  () => [store.filters.since, store.filters.until],
  ([s, u]) => {
    if ((s || '') !== since.value) since.value = s || ''
    if ((u || '') !== until.value) until.value = u || ''
  },
  { immediate: true },
)

watch(
  () => store.search.query,
  (value) => {
    if ((value || '') !== searchText.value) searchText.value = value || ''
  },
)

watch(
  () => store.search.mode,
  (value) => {
    if (value) searchMode.value = value
  },
)

function applyTimeRange() {
  store.setFilters({ since: since.value || '', until: until.value || '' })
}

function toggleKind(kind) {
  const current = store.filters.kinds || []
  const next = current.includes(kind)
    ? current.filter((item) => item !== kind)
    : [...current, kind]
  store.setFilters({ kinds: next })
}

function submitManual() {
  const name = manualName.value.trim()
  if (!name) return
  emit('manual-session', name)
}

function submitSearch() {
  emit('search', {
    query: searchText.value,
    mode: searchMode.value,
    scope: searchScope.value,
  })
}

function submitJump() {
  const seq = Number(jumpSeq.value)
  if (!Number.isFinite(seq)) return
  emit('jump', seq)
}

function submitExport(scope) {
  emit('export', { scope, format: exportFormat.value })
}
</script>

<template>
  <div
    class="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-[var(--pymud-ui-border)] bg-[var(--pymud-ui-surface)] px-3 py-1.5 text-[12px] text-[var(--pymud-ui-fg)]"
    data-testid="replay-toolbar"
  >
    <!-- 日志来源：events = trace 事件回放；logger = 命名 Logger 日志 -->
    <label class="flex items-center gap-1">
      <span class="text-[var(--pymud-ui-dim)]">来源</span>
      <select
        :value="store.source"
        data-testid="replay-source"
        class="border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-1 py-0.5 text-[var(--pymud-ui-fg)]"
        @change="changeSource"
      >
        <option value="events">事件回放</option>
        <option value="logger">Logger 日志</option>
        <option value="logs">服务端日志</option>
        <option value="broadcast">广播历史</option>
      </select>
    </label>
    <!-- 页头统一维护入口：回收全部受管数据库空间（app / 独立日志库 / 会话库） -->
    <span class="flex items-center gap-1">
      <button
        type="button"
        data-testid="replay-storage-compact"
        class="border border-[var(--pymud-ui-border)] px-1.5 py-0.5 hover:bg-[var(--pymud-ui-surface-2)] disabled:opacity-50"
        :disabled="storageBusy"
        title="对全部受管 SQLite 库执行 checkpoint + VACUUM"
        @click="emit('compact-all')"
      >{{ storageBusy ? '回收中…' : '回收全部数据库空间' }}</button>
    </span>

    <template v-if="isSessionSource">
    <!-- 会话选择 -->
    <label class="flex items-center gap-1">
      <span class="text-[var(--pymud-ui-dim)]">会话</span>
      <select
        :value="session"
        data-testid="replay-session-select"
        class="max-w-40 border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-1 py-0.5 text-[var(--pymud-ui-fg)]"
        @change="emit('select-session', $event.target.value)"
      >
        <option v-if="!session" value="">（选择）</option>
        <option v-for="item in persisted" :key="item.name" :value="item.name">
          {{ item.name }}（{{ itemCount(item) }}）
        </option>
      </select>
      <button
        type="button"
        data-testid="replay-refresh-persisted"
        class="border border-[var(--pymud-ui-border)] px-1.5 py-0.5 hover:bg-[var(--pymud-ui-surface-2)]"
        title="刷新历史会话库列表"
        @click="emit('refresh')"
      >⟳</button>
    </label>
    <span class="flex items-center gap-1">
      <input
        v-model="manualName"
        data-testid="replay-session-manual"
        type="text"
        placeholder="手输会话名"
        class="w-28 border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-1 py-0.5 text-[var(--pymud-ui-fg)]"
        @keyup.enter="submitManual"
      />
      <button
        type="button"
        data-testid="replay-session-manual-open"
        class="border border-[var(--pymud-ui-border)] px-1.5 py-0.5 hover:bg-[var(--pymud-ui-surface-2)]"
        @click="submitManual"
      >打开</button>
    </span>

    </template>

    <template v-if="store.source === 'logger'">
      <label class="flex items-center gap-1">
        <span class="text-[var(--pymud-ui-dim)]">日志</span>
        <select
          :value="store.logger"
          data-testid="replay-logger-select"
          class="max-w-40 border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-1 py-0.5 text-[var(--pymud-ui-fg)]"
          @change="changeLogger"
        >
          <option value="">全部</option>
          <option v-for="name in loggerNames" :key="name" :value="name">{{ name }}</option>
        </select>
      </label>
      <label class="flex items-center gap-1">
        <span class="text-[var(--pymud-ui-dim)]">批次</span>
        <select
          :value="store.loggerRun"
          data-testid="replay-logger-run-select"
          class="max-w-44 border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-1 py-0.5 text-[var(--pymud-ui-fg)]"
          @change="changeLoggerRun"
        >
          <option value="">全部</option>
          <option v-for="run in runOptions" :key="run" :value="run">{{ run }}</option>
        </select>
      </label>
    </template>

    <template v-if="isSessionSource">
    <!-- 时间范围 -->
    <span class="flex items-center gap-1">
      <span class="text-[var(--pymud-ui-dim)]">时间</span>
      <input
        v-model="since"
        data-testid="replay-since"
        type="datetime-local"
        class="border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-1 py-0.5 text-[var(--pymud-ui-fg)]"
      />
      <span class="text-[var(--pymud-ui-dim)]">~</span>
      <input
        v-model="until"
        data-testid="replay-until"
        type="datetime-local"
        class="border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-1 py-0.5 text-[var(--pymud-ui-fg)]"
      />
      <button
        type="button"
        data-testid="replay-apply-time"
        class="border border-[var(--pymud-ui-border)] px-1.5 py-0.5 hover:bg-[var(--pymud-ui-surface-2)]"
        @click="applyTimeRange"
      >应用</button>
    </span>

    <!-- kind 筛选 -->
    <span
      v-if="store.source === 'events'"
      class="flex flex-wrap items-center gap-1"
      data-testid="replay-kinds"
    >
      <span class="text-[var(--pymud-ui-dim)]">类型</span>
      <button
        v-for="kind in KIND_OPTIONS"
        :key="kind.value"
        type="button"
        :data-testid="`replay-kind-${kind.value}`"
        class="rounded border px-1.5 py-0.5"
        :class="store.filters.kinds.includes(kind.value)
          ? 'border-[var(--pymud-ui-accent-2)] bg-[var(--pymud-ui-accent-2)] text-white'
          : 'border-[var(--pymud-ui-border)] text-[var(--pymud-ui-fg)] hover:bg-[var(--pymud-ui-surface-2)]'"
        @click="toggleKind(kind.value)"
      >{{ kind.label }}</button>
    </span>

    <!-- 搜索 -->
    <span class="flex items-center gap-1" data-testid="replay-search-bar">
      <input
        v-model="searchText"
        data-testid="replay-search-input"
        type="text"
        :placeholder="store.source === 'logger' ? '搜索 Logger 日志' : '搜索（ANSI 模式支持 \e[31m / ␛[31m）'"
        class="w-56 border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-1 py-0.5 text-[var(--pymud-ui-fg)]"
        @keyup.enter="submitSearch"
      />
      <select
        v-model="searchMode"
        data-testid="replay-search-mode"
        class="border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-1 py-0.5 text-[var(--pymud-ui-fg)]"
      >
        <option value="text">文本</option>
        <option value="raw">ANSI 标记</option>
      </select>
      <select
        v-model="searchScope"
        data-testid="replay-search-scope"
        class="border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-1 py-0.5 text-[var(--pymud-ui-fg)]"
      >
        <option value="loaded">已载入</option>
        <option value="global">全库</option>
      </select>
      <button
        type="button"
        data-testid="replay-search-go"
        class="border border-[var(--pymud-ui-border)] px-1.5 py-0.5 hover:bg-[var(--pymud-ui-surface-2)]"
        @click="submitSearch"
      >查找</button>
      <button
        type="button"
        data-testid="replay-search-prev"
        class="border border-[var(--pymud-ui-border)] px-1.5 py-0.5 hover:bg-[var(--pymud-ui-surface-2)]"
        :disabled="!store.search.results.length"
        @click="emit('search-prev')"
      >上一个</button>
      <button
        type="button"
        data-testid="replay-search-next"
        class="border border-[var(--pymud-ui-border)] px-1.5 py-0.5 hover:bg-[var(--pymud-ui-surface-2)]"
        :disabled="!store.search.results.length"
        @click="emit('search-next')"
      >下一个</button>
      <button
        type="button"
        data-testid="replay-search-clear"
        class="border border-[var(--pymud-ui-border)] px-1.5 py-0.5 hover:bg-[var(--pymud-ui-surface-2)]"
        @click="emit('clear-search')"
      >清除</button>
      <span data-testid="replay-search-count" class="text-[var(--pymud-ui-dim)]">
        <template v-if="store.search.searching">搜索中…</template>
        <template v-else-if="store.search.query">
          {{ store.search.results.length ? store.search.index + 1 : 0 }}/{{ store.search.total }}
        </template>
      </span>
    </span>

    <!-- 显示项 / 原始视图 / 时间戳 -->
    <span class="flex items-center gap-1.5" data-testid="replay-display-options">
      <label class="flex items-center gap-1" title="显示客户端输入（默认强制显示）">
        <input
          type="checkbox"
          data-testid="replay-display-client-input"
          class="accent-[var(--pymud-ui-accent-2)]"
          :checked="store.display.client_input"
          @change="store.setDisplay('client_input', $event.target.checked)"
        />输入
      </label>
      <label class="flex items-center gap-1" title="显示触发标记（回放页独立开关，默认开，仅本次打开生效）">
        <input
          type="checkbox"
          data-testid="replay-display-trigger-marks"
          class="accent-[var(--pymud-ui-accent-2)]"
          :checked="store.showTriggerMarks"
          @change="store.setShowTriggerMarks($event.target.checked)"
        />触发标记
      </label>
      <label class="flex items-center gap-1" title="显示 watcher 命中调试行">
        <input
          type="checkbox"
          data-testid="replay-display-watcher"
          class="accent-[var(--pymud-ui-accent-2)]"
          :checked="store.display.watcher_debug"
          @change="store.setDisplay('watcher_debug', $event.target.checked)"
        />Watcher
      </label>
      <label class="flex items-center gap-1" title="显示 GMCP 信息行">
        <input
          type="checkbox"
          data-testid="replay-display-gmcp"
          class="accent-[var(--pymud-ui-accent-2)]"
          :checked="store.display.gmcp_info"
          @change="store.setDisplay('gmcp_info', $event.target.checked)"
        />GMCP
      </label>
      <label class="flex items-center gap-1" title="显示 MSDP 信息行">
        <input
          type="checkbox"
          data-testid="replay-display-msdp"
          class="accent-[var(--pymud-ui-accent-2)]"
          :checked="store.display.msdp_info"
          @change="store.setDisplay('msdp_info', $event.target.checked)"
        />MSDP
      </label>
      <label class="flex items-center gap-1" title="显示 MSSP 信息行">
        <input
          type="checkbox"
          data-testid="replay-display-mssp"
          class="accent-[var(--pymud-ui-accent-2)]"
          :checked="store.display.mssp_info"
          @change="store.setDisplay('mssp_info', $event.target.checked)"
        />MSSP
      </label>
      <label class="flex items-center gap-1" title="ESC 显形为 ␛">
        <input
          type="checkbox"
          data-testid="replay-raw-view"
          class="accent-[var(--pymud-ui-accent-2)]"
          :checked="store.rawView"
          @change="store.setRawView($event.target.checked)"
        />原始视图
      </label>
      <select
        :value="store.timestamps"
        data-testid="replay-timestamps"
        class="border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-1 py-0.5 text-[var(--pymud-ui-fg)]"
        @change="store.setTimestamps($event.target.value)"
      >
        <option value="ms">时间戳·毫秒</option>
        <option value="s">时间戳·秒</option>
        <option value="off">时间戳·关</option>
      </select>
    </span>

    <!-- 导出 -->
    <span class="flex items-center gap-1" data-testid="replay-export">
      <select
        v-model="exportFormat"
        data-testid="replay-export-format"
        class="border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-1 py-0.5 text-[var(--pymud-ui-fg)]"
      >
        <option value="ansi">.ansi</option>
        <option value="txt">.txt</option>
        <option value="json">.json</option>
      </select>
      <button
        type="button"
        data-testid="replay-export-loaded"
        class="border border-[var(--pymud-ui-border)] px-1.5 py-0.5 hover:bg-[var(--pymud-ui-surface-2)] disabled:opacity-50"
        :disabled="exporting || !store.items.length"
        @click="submitExport('loaded')"
      >导出已载入</button>
      <button
        type="button"
        data-testid="replay-export-full"
        class="border border-[var(--pymud-ui-border)] px-1.5 py-0.5 hover:bg-[var(--pymud-ui-surface-2)] disabled:opacity-50"
        :disabled="exporting || !store.session"
        @click="submitExport('global')"
      >导出全部</button>
    </span>

    <!-- 会话库管理：删除筛选结果 / 清空当前库 / 回收空间（呼应日志页能力） -->
    <span class="flex items-center gap-1" data-testid="replay-db-actions">
      <button
        type="button"
        data-testid="replay-delete-filtered"
        class="border border-[var(--pymud-ui-border)] px-1.5 py-0.5 hover:bg-[var(--pymud-ui-surface-2)] disabled:opacity-50"
        :disabled="!session"
        :title="store.source === 'logger' ? '按当前时间 / 日志 / 搜索条件删除命中 Logger 日志' : '按当前时间 / 类型 / 搜索条件删除命中记录'"
        @click="emit('delete-filtered')"
      >删除筛选结果</button>
      <button
        type="button"
        data-testid="replay-clear-all"
        class="border border-[var(--pymud-ui-border)] px-1.5 py-0.5 text-[var(--pymud-ui-danger)] hover:bg-[var(--pymud-ui-surface-2)] disabled:opacity-50"
        :disabled="!session"
        @click="emit('clear-all')"
      >清空当前库</button>
    </span>

    <!-- 跳转 -->
    <span class="flex items-center gap-1">
      <span class="text-[var(--pymud-ui-dim)]">跳到 seq</span>
      <input
        v-model="jumpSeq"
        data-testid="replay-jump-input"
        type="number"
        min="1"
        class="w-20 border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-1 py-0.5 text-[var(--pymud-ui-fg)]"
        @keyup.enter="submitJump"
      />
      <button
        type="button"
        data-testid="replay-jump-go"
        class="border border-[var(--pymud-ui-border)] px-1.5 py-0.5 hover:bg-[var(--pymud-ui-surface-2)]"
        @click="submitJump"
      >跳转</button>
    </span>
    </template>

    <span v-if="loading" class="text-[var(--pymud-ui-dim)]" data-testid="replay-loading">加载中…</span>
  </div>
</template>
