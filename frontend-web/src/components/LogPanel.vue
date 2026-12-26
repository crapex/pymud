<script setup>
// 服务端日志面板：菜单「服务 → 服务端日志」切进来（主界面内切换，不换路由）。
// 6 个筛选参数全开；空值由 src/api/logs.js 统一剔除，这里只管原样传。
// 分页固定 limit=50，改筛选必须把 offset 归零，否则会停在旧的第 N 页。
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  DEFAULT_LOG_LIMIT,
  LOG_FILTER_KEYS,
  LOG_LEVELS,
  clearLogs,
  compactLogs,
  deleteLogs,
  fetchLogs,
} from '../api/logs.js'

// 返回会话窗口：顶栏「服务 → 返回会话窗口」之外的第二条出口，
// 免得从菜单进来的用户在日志页里找不到回去的路。
const emit = defineEmits(['back'])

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

const items = ref([])
const total = ref(0)
const offset = ref(0)
const loading = ref(false)
const error = ref('')
// 日志库当前体积（字节）：查询端点的 data.db_size_bytes 带回来的
const dbSizeBytes = ref(0)

// 自动刷新：每 5 秒重拉一次当前条件。
// 上一次还没回来时跳过这一拍，不叠发 —— 慢后端不该被定时器压垮。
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

// 有没有填筛选条件：「按条件删除」必须至少给一个条件，
// 否则后端会拒（10050）——前端先拦一道，省得白跑一趟。
function hasFilters() {
  return LOG_FILTER_KEYS.some((key) => String(filters[key] ?? '').trim())
}

async function refresh() {
  loading.value = true
  try {
    const data = await fetchLogs({ ...filters, limit, offset: offset.value })
    items.value = (data && data.items) || []
    total.value = (data && data.total) || 0
    dbSizeBytes.value = (data && data.db_size_bytes) || 0
    error.value = ''
  } catch (e) {
    // 保留已渲染的行：一次网络抖动不该把用户正在看的日志清空
    error.value = (e && e.message) || '加载日志失败'
  } finally {
    loading.value = false
  }
}

function query() {
  offset.value = 0
  refresh()
}

function reset() {
  for (const key of Object.keys(filters)) filters[key] = ''
  query()
}

function prev() {
  offset.value = Math.max(0, offset.value - limit)
  refresh()
}

function next() {
  offset.value = offset.value + limit
  refresh()
}

// 删除命中当前筛选条件的行（删的就是「查得到的那批」）
async function deleteFiltered() {
  if (!hasFilters()) {
    ElMessage.warning('请先设置至少一个筛选条件，再删除命中的日志')
    return
  }
  try {
    const data = await deleteLogs({ ...filters })
    ElMessage.success(`已删除 ${(data && data.deleted) || 0} 行日志`)
    offset.value = 0
    await refresh()
  } catch (e) {
    error.value = (e && e.message) || '删除日志失败'
  }
}

// 清空全部：不可恢复，必须二次确认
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

// 回收磁盘空间：删行不会让 SQLite 文件变小，VACUUM 才会
async function compact() {
  try {
    const data = await compactLogs()
    ElMessage.success(`已回收 ${formatBytes((data && data.reclaimed) || 0)} 空间`)
    await refresh()
  } catch (e) {
    error.value = (e && e.message) || '回收空间失败'
  }
}

onMounted(refresh)
</script>

<template>
  <div class="flex h-full min-h-0 flex-col bg-[var(--pymud-window-bg)] pymud-ui-text text-[var(--pymud-ui-fg)]">
    <!-- 筛选行（返回出口在最后一行：「返回会话」按钮；日志视图下按 ESC 也能回） -->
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

      <div class="flex gap-2">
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
          data-testid="logs-back"
          class="border border-[var(--pymud-ui-border)] px-3 py-1 pymud-ui-text text-[var(--pymud-ui-fg)] hover:bg-[var(--pymud-window-hover)]"
          @click="emit('back')"
        >
          返回会话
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
        <button
          data-testid="logs-compact"
          class="border border-[var(--pymud-ui-border)] px-3 py-1 pymud-ui-text text-[var(--pymud-ui-fg)] hover:bg-[var(--pymud-window-hover)]"
          @click="compact"
        >
          回收空间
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

    <!-- 错误条：不清空下面的行 -->
    <p
      v-if="error"
      data-testid="logs-error"
      class="border-b border-[var(--pymud-ui-border)] bg-[var(--pymud-ui-danger-bg)] px-3 py-1 pymud-ui-text-sm text-[var(--pymud-ui-danger)]"
    >
      {{ error }}
    </p>

    <!-- 日志表 -->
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

    <!-- 分页 -->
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
