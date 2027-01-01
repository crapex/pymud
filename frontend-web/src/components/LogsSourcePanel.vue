<script setup>
// 服务端日志源面板（嵌入 /replay 的 logs 来源）：
// 查询/筛选/分页/删除筛选结果/清空/导出；空间回收统一走页头「回收全部数据库空间」。
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  DEFAULT_LOG_LIMIT,
  LOG_FILTER_KEYS,
  LOG_LEVELS,
  clearLogs,
  deleteLogs,
  fetchLogs,
} from '../api/logs.js'
import { downloadExport } from '../api/export.js'

const props = defineProps({
  filters: { type: Object, default: () => ({}) },
})
const emit = defineEmits(['update:filters'])

const limit = DEFAULT_LOG_LIMIT
const LEVEL_OPTIONS = ['', ...LOG_LEVELS]

const filters = reactive({
  level: '',
  logger: '',
  keyword: '',
  request_id: '',
  since: '',
  until: '',
})

function applyPropsFilters(source) {
  for (const key of Object.keys(filters)) {
    const value = source && source[key] != null ? String(source[key]) : ''
    filters[key] = value
  }
}

applyPropsFilters(props.filters)

function emitFilters() {
  emit('update:filters', { ...filters })
}

// 父组件从 URL 恢复/更新条件时同步到本地输入并重新查询；自身 emit 回来的等值更新不重复请求。
watch(
  () => props.filters,
  (next) => {
    const changed = Object.keys(filters).some(
      (key) => String((next && next[key]) ?? '') !== String(filters[key] ?? ''),
    )
    if (!changed) return
    applyPropsFilters(next)
    offset.value = 0
    refresh()
  },
  { deep: true },
)

const items = ref([])
const total = ref(0)
const offset = ref(0)
const loading = ref(false)
const error = ref('')
const dbSizeBytes = ref(0)
const exportFormat = ref('json')
const exporting = ref(false)

const AUTO_REFRESH_MS = 5000
const autoRefresh = ref(false)
let autoTimer = null

watch(autoRefresh, (on) => {
  clearInterval(autoTimer)
  autoTimer = null
  if (!on) return
  autoTimer = setInterval(() => {
    if (!loading.value) refresh()
  }, AUTO_REFRESH_MS)
})

onUnmounted(() => clearInterval(autoTimer))

const canPrev = computed(() => offset.value > 0)
const canNext = computed(() => offset.value + limit < total.value)
const pageInfo = computed(() => {
  if (!total.value) return '0 / 0'
  const from = offset.value + 1
  const to = Math.min(offset.value + items.value.length, total.value)
  return `${from}-${to} / ${total.value}`
})
const dbSizeText = computed(() => formatBytes(dbSizeBytes.value))

function formatBytes(bytes) {
  const n = Number(bytes) || 0
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / 1024 / 1024).toFixed(2)} MB`
}

function activeParams() {
  const params = {}
  for (const key of LOG_FILTER_KEYS) {
    const value = String(filters[key] ?? '').trim()
    if (value) params[key] = value
  }
  return params
}

function hasFilters() {
  return LOG_FILTER_KEYS.some((key) => String(filters[key] ?? '').trim())
}

async function refresh() {
  loading.value = true
  try {
    const data = await fetchLogs({ ...activeParams(), limit, offset: offset.value })
    items.value = (data && data.items) || []
    total.value = (data && data.total) || 0
    dbSizeBytes.value = (data && data.db_size_bytes) || 0
    error.value = ''
  } catch (e) {
    error.value = (e && e.message) || '加载日志失败'
  } finally {
    loading.value = false
  }
}

function query() {
  offset.value = 0
  emitFilters()
  refresh()
}

function reset() {
  for (const key of Object.keys(filters)) filters[key] = ''
  offset.value = 0
  emitFilters()
  refresh()
}

function prev() {
  offset.value = Math.max(0, offset.value - limit)
  refresh()
}

function next() {
  offset.value = offset.value + limit
  refresh()
}

async function deleteFiltered() {
  if (!hasFilters()) {
    ElMessage.warning('请先设置至少一个筛选条件，再删除命中的日志')
    return
  }
  try {
    const data = await deleteLogs({ ...activeParams() })
    ElMessage.success(`已删除 ${(data && data.deleted) || 0} 行日志`)
    offset.value = 0
    await refresh()
  } catch (e) {
    error.value = (e && e.message) || '删除日志失败'
  }
}

async function clearAll() {
  try {
    await ElMessageBox.confirm('将清空全部服务端日志，且无法恢复。确定继续吗？', '清空全部日志', {
      type: 'warning',
      confirmButtonText: '清空',
      cancelButtonText: '取消',
    })
  } catch {
    return // 用户取消
  }
  try {
    const data = await clearLogs()
    ElMessage.success(`已清空 ${(data && data.deleted) || 0} 行日志`)
    offset.value = 0
    await refresh()
  } catch (e) {
    error.value = (e && e.message) || '清空日志失败'
  }
}

async function exportLogs() {
  if (exporting.value) return
  exporting.value = true
  try {
    const { blob, filename } = await downloadExport({
      source: 'logs',
      format: exportFormat.value,
      ...activeParams(),
    })
    triggerDownload(blob, filename)
  } catch (e) {
    ElMessage.error?.(e?.message || '导出失败')
  } finally {
    exporting.value = false
  }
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

onMounted(refresh)
</script>

<template>
  <div
    class="flex h-full min-h-0 flex-col bg-[var(--pymud-window-bg)] pymud-ui-text text-[var(--pymud-ui-fg)]"
    data-testid="logs-source-panel"
  >
    <div
      class="flex flex-wrap items-end gap-3 border-b border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-3 py-2"
      data-testid="filter-bar"
    >
      <label class="flex flex-col gap-1 pymud-ui-text-sm text-[var(--pymud-ui-dim)]">
        级别
        <select
          v-model="filters.level"
          data-testid="filter-level"
          class="border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-2 py-1 pymud-ui-text text-[var(--pymud-ui-fg)]"
        >
          <option v-for="lv in LEVEL_OPTIONS" :key="lv || '__all__'" :value="lv">
            {{ lv || '全部' }}
          </option>
        </select>
      </label>

      <label class="flex flex-col gap-1 pymud-ui-text-sm text-[var(--pymud-ui-dim)]">
        logger（精确）
        <input
          v-model="filters.logger"
          data-testid="filter-logger"
          type="text"
          placeholder="如 uvicorn.error"
          class="w-44 border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-2 py-1 pymud-ui-text text-[var(--pymud-ui-fg)]"
        />
      </label>

      <label class="flex flex-col gap-1 pymud-ui-text-sm text-[var(--pymud-ui-dim)]">
        正文
        <input
          v-model="filters.keyword"
          data-testid="filter-keyword"
          type="text"
          placeholder="模糊匹配"
          class="w-44 border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-2 py-1 pymud-ui-text text-[var(--pymud-ui-fg)]"
        />
      </label>

      <label class="flex flex-col gap-1 pymud-ui-text-sm text-[var(--pymud-ui-dim)]">
        request_id（精确）
        <input
          v-model="filters.request_id"
          data-testid="filter-request-id"
          type="text"
          class="w-52 border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-2 py-1 pymud-ui-text text-[var(--pymud-ui-fg)]"
        />
      </label>

      <label class="flex flex-col gap-1 pymud-ui-text-sm text-[var(--pymud-ui-dim)]">
        起始时间
        <input
          v-model="filters.since"
          data-testid="filter-since"
          type="datetime-local"
          class="border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-2 py-1 pymud-ui-text text-[var(--pymud-ui-fg)]"
        />
      </label>

      <label class="flex flex-col gap-1 pymud-ui-text-sm text-[var(--pymud-ui-dim)]">
        结束时间
        <input
          v-model="filters.until"
          data-testid="filter-until"
          type="datetime-local"
          class="border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-2 py-1 pymud-ui-text text-[var(--pymud-ui-fg)]"
        />
      </label>

      <div class="flex flex-wrap gap-2">
        <button
          data-testid="filter-query"
          class="bg-[var(--pymud-ui-accent-2)] px-3 py-1 pymud-ui-text text-white hover:bg-[var(--pymud-ui-accent)]"
          @click="query"
        >
          查询
        </button>
        <button
          data-testid="filter-reset"
          class="border border-[var(--pymud-ui-border)] px-3 py-1 pymud-ui-text text-[var(--pymud-ui-fg)] hover:bg-[var(--pymud-window-hover)]"
          @click="reset"
        >
          重置
        </button>
        <button
          data-testid="logs-refresh"
          :disabled="loading"
          class="border border-[var(--pymud-ui-border)] px-3 py-1 pymud-ui-text text-[var(--pymud-ui-fg)] hover:bg-[var(--pymud-window-hover)] disabled:opacity-50"
          @click="refresh"
        >
          刷新
        </button>
        <button
          data-testid="logs-delete-filtered"
          class="border border-[var(--pymud-ui-border)] px-3 py-1 pymud-ui-text text-[var(--pymud-ui-fg)] hover:bg-[var(--pymud-window-hover)]"
          @click="deleteFiltered"
        >
          删除筛选结果
        </button>
        <button
          data-testid="logs-clear-all"
          class="border border-[var(--pymud-ui-border)] px-3 py-1 pymud-ui-text text-[var(--pymud-ui-danger)] hover:bg-[var(--pymud-window-hover)]"
          @click="clearAll"
        >
          清空全部
        </button>
        <label class="flex items-center gap-1 pymud-ui-text-sm text-[var(--pymud-ui-dim)]">
          导出
          <select
            v-model="exportFormat"
            data-testid="logs-export-format"
            class="border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-2 py-1 pymud-ui-text text-[var(--pymud-ui-fg)]"
          >
            <option value="json">.json</option>
            <option value="txt">.txt</option>
          </select>
        </label>
        <button
          data-testid="logs-export"
          :disabled="exporting"
          class="border border-[var(--pymud-ui-border)] px-3 py-1 pymud-ui-text text-[var(--pymud-ui-fg)] hover:bg-[var(--pymud-window-hover)] disabled:opacity-50"
          @click="exportLogs"
        >
          导出
        </button>
        <label class="flex items-center gap-1 pymud-ui-text-sm text-[var(--pymud-ui-dim)]">
          <input
            v-model="autoRefresh"
            data-testid="logs-auto"
            type="checkbox"
            class="accent-[var(--pymud-ui-accent-2)]"
          />
          自动刷新（5s）
        </label>
      </div>
    </div>

    <p
      v-if="error"
      data-testid="logs-error"
      class="border-b border-[var(--pymud-ui-border)] bg-[var(--pymud-ui-danger-bg)] px-3 py-1 pymud-ui-text-sm text-[var(--pymud-ui-danger)]"
    >
      {{ error }}
    </p>

    <div class="min-h-0 flex-1 overflow-auto">
      <table class="w-full border-collapse text-left pymud-ui-text-sm">
        <thead class="sticky top-0 bg-[var(--pymud-window-bg)] text-[var(--pymud-ui-dim)]">
          <tr>
            <th class="border-b border-[var(--pymud-ui-border)] px-3 py-1 font-normal">时间</th>
            <th class="border-b border-[var(--pymud-ui-border)] px-3 py-1 font-normal">级别</th>
            <th class="border-b border-[var(--pymud-ui-border)] px-3 py-1 font-normal">logger</th>
            <th class="border-b border-[var(--pymud-ui-border)] px-3 py-1 font-normal">正文</th>
            <th class="border-b border-[var(--pymud-ui-border)] px-3 py-1 font-normal">request_id</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in items" :key="row.id" data-testid="log-row">
            <td class="whitespace-nowrap border-b border-[var(--pymud-ui-border)] px-3 py-1 text-[var(--pymud-ui-dim)]">
              {{ row.created_at }}
            </td>
            <td class="border-b border-[var(--pymud-ui-border)] px-3 py-1" :class="row.level">
              {{ row.level }}
            </td>
            <td class="border-b border-[var(--pymud-ui-border)] px-3 py-1 text-[var(--pymud-ui-accent)]">{{ row.logger }}</td>
            <td class="border-b border-[var(--pymud-ui-border)] px-3 py-1">{{ row.message }}</td>
            <td class="border-b border-[var(--pymud-ui-border)] px-3 py-1 text-[var(--pymud-ui-dim)]">
              {{ row.request_id }}
            </td>
          </tr>
        </tbody>
      </table>

      <p
        v-if="!items.length && !loading && !error"
        data-testid="logs-empty"
        class="px-3 py-6 text-center pymud-ui-text text-[var(--pymud-ui-dim)]"
      >
        暂无日志
      </p>
    </div>

    <div
      class="flex items-center gap-3 border-t border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-3 py-1 pymud-ui-text-sm text-[var(--pymud-ui-dim)]"
    >
      <span data-testid="page-info">{{ pageInfo }}</span>
      <span data-testid="logs-db-size">日志库 {{ dbSizeText }}</span>
      <button
        data-testid="page-prev"
        :disabled="!canPrev"
        class="border border-[var(--pymud-ui-border)] px-2 py-0.5 text-[var(--pymud-ui-fg)] hover:bg-[var(--pymud-window-hover)] disabled:opacity-40 disabled:hover:bg-transparent"
        @click="prev"
      >
        上一页
      </button>
      <button
        data-testid="page-next"
        :disabled="!canNext"
        class="border border-[var(--pymud-ui-border)] px-2 py-0.5 text-[var(--pymud-ui-fg)] hover:bg-[var(--pymud-window-hover)] disabled:opacity-40 disabled:hover:bg-transparent"
        @click="next"
      >
        下一页
      </button>
      <span v-if="loading" data-testid="logs-loading">加载中…</span>
    </div>
  </div>
</template>
