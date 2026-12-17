<script setup>
// 回放页工具条：会话选择 / 时间范围 / kind 筛选 / 搜索 / 显示项 / 时间戳 / 导出 / 跳转 / 库管理。
import { ref, watch } from 'vue'
import { useReplayStore } from '../stores/replay.js'

const props = defineProps({
  persisted: { type: Array, default: () => [] },
  session: { type: String, default: '' },
  loading: { type: Boolean, default: false },
  exporting: { type: Boolean, default: false },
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
  'compact',
])

const store = useReplayStore()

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
    class="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-[#3c3c3c] bg-[#252526] px-3 py-1.5 text-[12px] text-[#d4d4d4]"
    data-testid="replay-toolbar"
  >
    <!-- 会话选择 -->
    <label class="flex items-center gap-1">
      <span class="text-[#858585]">会话</span>
      <select
        :value="session"
        data-testid="replay-session-select"
        class="max-w-40 border border-[#3c3c3c] bg-[#1e1e1e] px-1 py-0.5 text-[#d4d4d4]"
        @change="emit('select-session', $event.target.value)"
      >
        <option v-if="!session" value="">（选择）</option>
        <option v-for="item in persisted" :key="item.name" :value="item.name">
          {{ item.name }}（{{ item.rows }}）
        </option>
      </select>
      <button
        type="button"
        data-testid="replay-refresh-persisted"
        class="border border-[#3c3c3c] px-1.5 py-0.5 hover:bg-[#37373d]"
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
        class="w-28 border border-[#3c3c3c] bg-[#1e1e1e] px-1 py-0.5 text-[#d4d4d4]"
        @keyup.enter="submitManual"
      />
      <button
        type="button"
        data-testid="replay-session-manual-open"
        class="border border-[#3c3c3c] px-1.5 py-0.5 hover:bg-[#37373d]"
        @click="submitManual"
      >打开</button>
    </span>

    <!-- 时间范围 -->
    <span class="flex items-center gap-1">
      <span class="text-[#858585]">时间</span>
      <input
        v-model="since"
        data-testid="replay-since"
        type="datetime-local"
        class="border border-[#3c3c3c] bg-[#1e1e1e] px-1 py-0.5 text-[#d4d4d4] [color-scheme:dark]"
      />
      <span class="text-[#858585]">~</span>
      <input
        v-model="until"
        data-testid="replay-until"
        type="datetime-local"
        class="border border-[#3c3c3c] bg-[#1e1e1e] px-1 py-0.5 text-[#d4d4d4] [color-scheme:dark]"
      />
      <button
        type="button"
        data-testid="replay-apply-time"
        class="border border-[#3c3c3c] px-1.5 py-0.5 hover:bg-[#37373d]"
        @click="applyTimeRange"
      >应用</button>
    </span>

    <!-- kind 筛选 -->
    <span class="flex flex-wrap items-center gap-1" data-testid="replay-kinds">
      <span class="text-[#858585]">类型</span>
      <button
        v-for="kind in KIND_OPTIONS"
        :key="kind.value"
        type="button"
        :data-testid="`replay-kind-${kind.value}`"
        class="rounded border px-1.5 py-0.5"
        :class="store.filters.kinds.includes(kind.value)
          ? 'border-[#0e639c] bg-[#0e639c] text-white'
          : 'border-[#3c3c3c] text-[#d4d4d4] hover:bg-[#37373d]'"
        @click="toggleKind(kind.value)"
      >{{ kind.label }}</button>
    </span>

    <!-- 搜索 -->
    <span class="flex items-center gap-1" data-testid="replay-search-bar">
      <input
        v-model="searchText"
        data-testid="replay-search-input"
        type="text"
        placeholder="搜索（ANSI 模式支持 \e[31m / ␛[31m）"
        class="w-56 border border-[#3c3c3c] bg-[#1e1e1e] px-1 py-0.5 text-[#d4d4d4]"
        @keyup.enter="submitSearch"
      />
      <select
        v-model="searchMode"
        data-testid="replay-search-mode"
        class="border border-[#3c3c3c] bg-[#1e1e1e] px-1 py-0.5 text-[#d4d4d4]"
      >
        <option value="text">文本</option>
        <option value="raw">ANSI 标记</option>
      </select>
      <select
        v-model="searchScope"
        data-testid="replay-search-scope"
        class="border border-[#3c3c3c] bg-[#1e1e1e] px-1 py-0.5 text-[#d4d4d4]"
      >
        <option value="loaded">已载入</option>
        <option value="global">全库</option>
      </select>
      <button
        type="button"
        data-testid="replay-search-go"
        class="border border-[#3c3c3c] px-1.5 py-0.5 hover:bg-[#37373d]"
        @click="submitSearch"
      >查找</button>
      <button
        type="button"
        data-testid="replay-search-prev"
        class="border border-[#3c3c3c] px-1.5 py-0.5 hover:bg-[#37373d]"
        :disabled="!store.search.results.length"
        @click="emit('search-prev')"
      >上一个</button>
      <button
        type="button"
        data-testid="replay-search-next"
        class="border border-[#3c3c3c] px-1.5 py-0.5 hover:bg-[#37373d]"
        :disabled="!store.search.results.length"
        @click="emit('search-next')"
      >下一个</button>
      <button
        type="button"
        data-testid="replay-search-clear"
        class="border border-[#3c3c3c] px-1.5 py-0.5 hover:bg-[#37373d]"
        @click="emit('clear-search')"
      >清除</button>
      <span data-testid="replay-search-count" class="text-[#858585]">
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
          class="accent-[#0e639c]"
          :checked="store.display.client_input"
          @change="store.setDisplay('client_input', $event.target.checked)"
        />输入
      </label>
      <label class="flex items-center gap-1" title="显示 watcher 命中调试行">
        <input
          type="checkbox"
          data-testid="replay-display-watcher"
          class="accent-[#0e639c]"
          :checked="store.display.watcher_debug"
          @change="store.setDisplay('watcher_debug', $event.target.checked)"
        />Watcher
      </label>
      <label class="flex items-center gap-1" title="显示 GMCP 信息行">
        <input
          type="checkbox"
          data-testid="replay-display-gmcp"
          class="accent-[#0e639c]"
          :checked="store.display.gmcp_info"
          @change="store.setDisplay('gmcp_info', $event.target.checked)"
        />GMCP
      </label>
      <label class="flex items-center gap-1" title="显示 MSDP 信息行">
        <input
          type="checkbox"
          data-testid="replay-display-msdp"
          class="accent-[#0e639c]"
          :checked="store.display.msdp_info"
          @change="store.setDisplay('msdp_info', $event.target.checked)"
        />MSDP
      </label>
      <label class="flex items-center gap-1" title="显示 MSSP 信息行">
        <input
          type="checkbox"
          data-testid="replay-display-mssp"
          class="accent-[#0e639c]"
          :checked="store.display.mssp_info"
          @change="store.setDisplay('mssp_info', $event.target.checked)"
        />MSSP
      </label>
      <label class="flex items-center gap-1" title="ESC 显形为 ␛">
        <input
          type="checkbox"
          data-testid="replay-raw-view"
          class="accent-[#0e639c]"
          :checked="store.rawView"
          @change="store.setRawView($event.target.checked)"
        />原始视图
      </label>
      <select
        :value="store.timestamps"
        data-testid="replay-timestamps"
        class="border border-[#3c3c3c] bg-[#1e1e1e] px-1 py-0.5 text-[#d4d4d4]"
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
        class="border border-[#3c3c3c] bg-[#1e1e1e] px-1 py-0.5 text-[#d4d4d4]"
      >
        <option value="ansi">.ansi</option>
        <option value="txt">.txt</option>
        <option value="json">.json</option>
      </select>
      <button
        type="button"
        data-testid="replay-export-loaded"
        class="border border-[#3c3c3c] px-1.5 py-0.5 hover:bg-[#37373d] disabled:opacity-50"
        :disabled="exporting || !store.items.length"
        @click="submitExport('loaded')"
      >导出已载入</button>
      <button
        type="button"
        data-testid="replay-export-full"
        class="border border-[#3c3c3c] px-1.5 py-0.5 hover:bg-[#37373d] disabled:opacity-50"
        :disabled="exporting || !store.session"
        @click="submitExport('global')"
      >导出全部</button>
    </span>

    <!-- 会话库管理：删除筛选结果 / 清空当前库 / 回收空间（呼应日志页能力） -->
    <span class="flex items-center gap-1" data-testid="replay-db-actions">
      <button
        type="button"
        data-testid="replay-delete-filtered"
        class="border border-[#3c3c3c] px-1.5 py-0.5 hover:bg-[#37373d] disabled:opacity-50"
        :disabled="!session"
        title="按当前时间 / 类型 / 搜索条件删除命中记录"
        @click="emit('delete-filtered')"
      >删除筛选结果</button>
      <button
        type="button"
        data-testid="replay-clear-all"
        class="border border-[#3c3c3c] px-1.5 py-0.5 text-[#f14c4c] hover:bg-[#37373d] disabled:opacity-50"
        :disabled="!session"
        @click="emit('clear-all')"
      >清空当前库</button>
      <button
        type="button"
        data-testid="replay-compact"
        class="border border-[#3c3c3c] px-1.5 py-0.5 hover:bg-[#37373d] disabled:opacity-50"
        :disabled="!session"
        title="VACUUM 回收 SQLite 磁盘空间"
        @click="emit('compact')"
      >回收空间</button>
    </span>

    <!-- 跳转 -->
    <span class="flex items-center gap-1">
      <span class="text-[#858585]">跳到 seq</span>
      <input
        v-model="jumpSeq"
        data-testid="replay-jump-input"
        type="number"
        min="1"
        class="w-20 border border-[#3c3c3c] bg-[#1e1e1e] px-1 py-0.5 text-[#d4d4d4]"
        @keyup.enter="submitJump"
      />
      <button
        type="button"
        data-testid="replay-jump-go"
        class="border border-[#3c3c3c] px-1.5 py-0.5 hover:bg-[#37373d]"
        @click="submitJump"
      >跳转</button>
    </span>
    <span v-if="loading" class="text-[#858585]" data-testid="replay-loading">加载中…</span>
  </div>
</template>
