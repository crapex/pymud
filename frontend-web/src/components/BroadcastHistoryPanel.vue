<script setup>
// 广播历史面板（嵌入 /replay 的 broadcast 来源）：
// 只管理 app.db 中的 broadcast_messages 历史（查看 / 筛选 / 删除 / 清空 / 导出）。
// 不管理内存 pending/recent 缓存；UI 明示两者互不影响。
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  clearBroadcastHistory,
  deleteBroadcastHistory,
  fetchBroadcastFacets,
  fetchBroadcastHistory,
} from '../api/broadcasts.js'
import { downloadExport } from '../api/export.js'
import { imageList, stripAnsi } from '../utils/appMessage.js'
import AppMessageImages from './AppMessageImages.vue'
import ImagePreviewOverlay from './ImagePreviewOverlay.vue'

const props = defineProps({
  filters: { type: Object, default: () => ({}) },
})
const emit = defineEmits(['update:filters'])

const PAGE_LIMIT = 100
const FILTER_KEYS = ['session', 'panel', 'q', 'since', 'until']

const filters = reactive({
  session: '',
  panel: '',
  q: '',
  since: '',
  until: '',
})

function applyPropsFilters(source) {
  for (const key of FILTER_KEYS) {
    filters[key] = source && source[key] != null ? String(source[key]) : ''
  }
}
applyPropsFilters(props.filters)

function activeParams() {
  const params = {}
  for (const key of FILTER_KEYS) {
    const value = String(filters[key] ?? '').trim()
    if (value) params[key] = value
  }
  return params
}

function hasFilters() {
  return FILTER_KEYS.some((key) => String(filters[key] ?? '').trim())
}

function emitFilters() {
  emit('update:filters', { ...filters })
}

watch(
  () => props.filters,
  (next) => {
    const changed = FILTER_KEYS.some(
      (key) => String((next && next[key]) ?? '') !== String(filters[key] ?? ''),
    )
    if (!changed) return
    applyPropsFilters(next)
    nextBeforeId.value = null
    load(true)
  },
  { deep: true },
)

const items = ref([])
const total = ref(0)
const hasMore = ref(false)
const nextBeforeId = ref(null)
const loading = ref(false)
const error = ref('')
const exportFormat = ref('json')
const exporting = ref(false)
const facets = ref({ sessions: [], panels: [] })
const previewImage = ref(null)

/** 下拉选项：后端 distinct 列表 + 当前已填筛选值（URL 带入的旧值也可见）。 */
const sessionOptions = computed(() => {
  const out = [...(facets.value.sessions || [])]
  if (filters.session && !out.includes(filters.session)) out.push(filters.session)
  return out
})
const panelOptions = computed(() => {
  const out = [...(facets.value.panels || [])]
  if (filters.panel && !out.includes(filters.panel)) out.push(filters.panel)
  return out
})

async function loadFacets() {
  const data = await fetchBroadcastFacets()
  facets.value = {
    sessions: data?.sessions || [],
    panels: data?.panels || [],
  }
}

function displayText(item) {
  return stripAnsi(item?.text ?? '')
}

function onImageClick(event) {
  const target = event?.target
  if (!target || target.tagName !== 'IMG') return
  const src = target.getAttribute('src') || ''
  if (!src) return
  previewImage.value = { src, alt: target.getAttribute('alt') || '' }
}

async function load(reset) {
  if (loading.value) return
  loading.value = true
  error.value = ''
  try {
    const params = { ...activeParams(), limit: PAGE_LIMIT }
    if (!reset && nextBeforeId.value !== null) params.before_id = nextBeforeId.value
    const data = await fetchBroadcastHistory(params)
    if (!data) {
      error.value = '加载广播历史失败'
      return
    }
    const list = Array.isArray(data.items) ? data.items : []
    items.value = reset ? list : [...items.value, ...list]
    total.value = Number.isFinite(Number(data.total)) ? Number(data.total) : items.value.length
    hasMore.value = Boolean(data.has_more)
    nextBeforeId.value = data.next_before_id ?? null
  } finally {
    loading.value = false
  }
}

function query() {
  nextBeforeId.value = null
  emitFilters()
  load(true)
}

function reset() {
  for (const key of FILTER_KEYS) filters[key] = ''
  nextBeforeId.value = null
  emitFilters()
  load(true)
}

function refresh() {
  nextBeforeId.value = null
  load(true)
  loadFacets()
}

function loadMore() {
  if (!hasMore.value || loading.value) return
  load(false)
}

async function deleteFiltered() {
  if (!hasFilters()) {
    ElMessage.warning('请先设置至少一个筛选条件，再删除命中的广播历史')
    return
  }
  try {
    const data = await deleteBroadcastHistory({ ...activeParams() })
    ElMessage.success(`已删除 ${data?.deleted || 0} 条广播历史`)
    nextBeforeId.value = null
    await load(true)
    await loadFacets()
  } catch (e) {
    error.value = (e && e.message) || '删除广播历史失败'
  }
}

async function clearAll() {
  try {
    await ElMessageBox.confirm(
      '将清空数据库中的全部广播历史，且无法恢复。'
        + '该操作仅清除数据库历史，不影响内存广播缓存与新连接补发。',
      '清空广播历史',
      { type: 'warning', confirmButtonText: '清空', cancelButtonText: '取消' },
    )
  } catch {
    return // 用户取消
  }
  try {
    const data = await clearBroadcastHistory()
    ElMessage.success(`已清空 ${data?.deleted || 0} 条广播历史（内存广播缓存未受影响）`)
    nextBeforeId.value = null
    await load(true)
    await loadFacets()
  } catch (e) {
    error.value = (e && e.message) || '清空广播历史失败'
  }
}

async function exportHistory() {
  if (exporting.value) return
  exporting.value = true
  try {
    const { blob, filename } = await downloadExport({
      source: 'broadcast',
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

onMounted(() => {
  load(true)
  loadFacets()
})
</script>

<template>
  <div
    class="flex h-full min-h-0 flex-col bg-[var(--pymud-window-bg)] pymud-ui-text text-[var(--pymud-ui-fg)]"
    data-testid="broadcast-panel"
  >
    <div class="flex flex-wrap items-end gap-3 border-b border-[var(--pymud-ui-border)] px-3 py-2">
      <label class="flex flex-col gap-1 pymud-ui-text-sm text-[var(--pymud-ui-dim)]">
        会话
        <select
          v-model="filters.session"
          data-testid="broadcast-filter-session"
          class="w-36 border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-2 py-1 pymud-ui-text text-[var(--pymud-ui-fg)]"
        >
          <option value="">全部</option>
          <option v-for="item in sessionOptions" :key="item" :value="item">{{ item }}</option>
        </select>
      </label>
      <label class="flex flex-col gap-1 pymud-ui-text-sm text-[var(--pymud-ui-dim)]">
        面板
        <select
          v-model="filters.panel"
          data-testid="broadcast-filter-panel"
          class="w-36 border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-2 py-1 pymud-ui-text text-[var(--pymud-ui-fg)]"
        >
          <option value="">全部</option>
          <option v-for="item in panelOptions" :key="item" :value="item">{{ item }}</option>
        </select>
      </label>
      <label class="flex flex-col gap-1 pymud-ui-text-sm text-[var(--pymud-ui-dim)]">
        正文
        <input
          v-model="filters.q"
          data-testid="broadcast-filter-q"
          type="text"
          placeholder="模糊匹配"
          class="w-40 border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-2 py-1 pymud-ui-text text-[var(--pymud-ui-fg)]"
        />
      </label>
      <label class="flex flex-col gap-1 pymud-ui-text-sm text-[var(--pymud-ui-dim)]">
        起始时间
        <input
          v-model="filters.since"
          data-testid="broadcast-filter-since"
          type="datetime-local"
          class="border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-2 py-1 pymud-ui-text text-[var(--pymud-ui-fg)]"
        />
      </label>
      <label class="flex flex-col gap-1 pymud-ui-text-sm text-[var(--pymud-ui-dim)]">
        结束时间
        <input
          v-model="filters.until"
          data-testid="broadcast-filter-until"
          type="datetime-local"
          class="border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-2 py-1 pymud-ui-text text-[var(--pymud-ui-fg)]"
        />
      </label>
      <div class="flex flex-wrap gap-2">
        <button
          data-testid="broadcast-query"
          class="bg-[var(--pymud-ui-accent-2)] px-3 py-1 pymud-ui-text text-white hover:bg-[var(--pymud-ui-accent)]"
          @click="query"
        >查询</button>
        <button
          data-testid="broadcast-reset"
          class="border border-[var(--pymud-ui-border)] px-3 py-1 pymud-ui-text text-[var(--pymud-ui-fg)] hover:bg-[var(--pymud-window-hover)]"
          @click="reset"
        >重置</button>
        <button
          data-testid="broadcast-refresh"
          :disabled="loading"
          class="border border-[var(--pymud-ui-border)] px-3 py-1 pymud-ui-text text-[var(--pymud-ui-fg)] hover:bg-[var(--pymud-window-hover)] disabled:opacity-50"
          @click="refresh"
        >刷新</button>
        <button
          data-testid="broadcast-delete-filtered"
          class="border border-[var(--pymud-ui-border)] px-3 py-1 pymud-ui-text text-[var(--pymud-ui-fg)] hover:bg-[var(--pymud-window-hover)]"
          @click="deleteFiltered"
        >删除筛选结果</button>
        <button
          data-testid="broadcast-clear-all"
          class="border border-[var(--pymud-ui-border)] px-3 py-1 pymud-ui-text text-[var(--pymud-ui-danger)] hover:bg-[var(--pymud-window-hover)]"
          @click="clearAll"
        >清空历史</button>
        <label class="flex items-center gap-1 pymud-ui-text-sm text-[var(--pymud-ui-dim)]">
          导出
          <select
            v-model="exportFormat"
            data-testid="broadcast-export-format"
            class="border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-2 py-1 pymud-ui-text text-[var(--pymud-ui-fg)]"
          >
            <option value="json">.json</option>
            <option value="txt">.txt</option>
          </select>
        </label>
        <button
          data-testid="broadcast-export"
          :disabled="exporting"
          class="border border-[var(--pymud-ui-border)] px-3 py-1 pymud-ui-text text-[var(--pymud-ui-fg)] hover:bg-[var(--pymud-window-hover)] disabled:opacity-50"
          @click="exportHistory"
        >导出</button>
      </div>
    </div>

    <p
      data-testid="broadcast-cache-note"
      class="border-b border-[var(--pymud-ui-border)] px-3 py-1 pymud-ui-text-sm text-[var(--pymud-ui-dim)]"
    >
      仅管理数据库中的广播历史；删除/清空不会影响内存广播缓存与新连接补发。
    </p>

    <p
      v-if="error"
      data-testid="broadcast-error"
      class="border-b border-[var(--pymud-ui-border)] bg-[var(--pymud-ui-danger-bg)] px-3 py-1 pymud-ui-text-sm text-[var(--pymud-ui-danger)]"
    >
      {{ error }}
    </p>

    <div class="min-h-0 flex-1 overflow-auto">
      <table class="w-full border-collapse text-left pymud-ui-text-sm">
        <thead class="sticky top-0 bg-[var(--pymud-window-bg)] text-[var(--pymud-ui-dim)]">
          <tr>
            <th class="border-b border-[var(--pymud-ui-border)] px-3 py-1 font-normal">时间</th>
            <th class="border-b border-[var(--pymud-ui-border)] px-3 py-1 font-normal">会话</th>
            <th class="border-b border-[var(--pymud-ui-border)] px-3 py-1 font-normal">面板</th>
            <th class="border-b border-[var(--pymud-ui-border)] px-3 py-1 font-normal">正文</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in items" :key="item.id" data-testid="broadcast-row">
            <td class="whitespace-nowrap border-b border-[var(--pymud-ui-border)] px-3 py-1 text-[var(--pymud-ui-dim)]">
              {{ item.timestamp }}
            </td>
            <td class="border-b border-[var(--pymud-ui-border)] px-3 py-1">{{ item.session }}</td>
            <td class="border-b border-[var(--pymud-ui-border)] px-3 py-1">{{ item.panel }}</td>
            <td class="border-b border-[var(--pymud-ui-border)] px-3 py-1">
              <div
                v-if="displayText(item)"
                data-testid="broadcast-row-text"
                class="whitespace-pre-wrap break-all"
              >{{ displayText(item) }}</div>
              <div
                v-if="imageList(item.img).length"
                data-testid="broadcast-row-images"
                @click="onImageClick"
              >
                <AppMessageImages :images="imageList(item.img)" />
              </div>
            </td>
          </tr>
        </tbody>
      </table>

      <p
        v-if="!items.length && !loading && !error"
        data-testid="broadcast-empty"
        class="px-3 py-6 text-center pymud-ui-text text-[var(--pymud-ui-dim)]"
      >
        暂无广播历史
      </p>
    </div>

    <div
      class="flex items-center gap-3 border-t border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-3 py-1 pymud-ui-text-sm text-[var(--pymud-ui-dim)]"
    >
      <span data-testid="broadcast-total">共 {{ total }} 条</span>
      <button
        v-if="hasMore"
        data-testid="broadcast-more"
        :disabled="loading"
        class="border border-[var(--pymud-ui-border)] px-2 py-0.5 text-[var(--pymud-ui-fg)] hover:bg-[var(--pymud-window-hover)] disabled:opacity-40"
        @click="loadMore"
      >加载更早</button>
      <span v-if="loading" data-testid="broadcast-loading">加载中…</span>
    </div>

    <ImagePreviewOverlay
      v-if="previewImage"
      :src="previewImage.src"
      :alt="previewImage.alt"
      @close="previewImage = null"
    />
  </div>
</template>
