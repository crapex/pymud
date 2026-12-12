<script setup>
// SQLite 面板：把 /api/v1/sqlite 的数据翻译成通用 DataTable 的 props / 事件。
// 表格交互（筛选条、分页、批量操作、列宽、长文本弹窗）全部在通用组件里。
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import {
  fetchTables, fetchRows, updateCell, updateCells, insertRow, deleteRows,
} from '../../api/sqlite.js'
import { fetchPref, savePref } from '../../api/prefs.js'
import DataTable from '../table/DataTable.vue'

const WIDTHS_PREF_KEY = 'sqlite.columnWidths'

const props = defineProps({
  path: { type: String, required: true },
})

const locale = typeof document !== 'undefined' ? document.documentElement.lang : 'zh'
const loading = ref(false)
const tables = ref([])
const writable = ref(false)
const activeTable = ref('')
const rows = ref([])
const rowColumns = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(100)
const sort = ref(null)
const filterSpec = ref(null)
const allWidths = ref({})

const columns = computed(() =>
  rowColumns.value.map(c => ({
    name: c.name,
    type: c.type,
    pk: !!c.pk,
    nullable: !c.notnull,
  })),
)
const widths = computed(() => allWidths.value[props.path] || {})

function tableDef(name = activeTable.value) {
  return tables.value.find(t => t.name === name)
}

async function loadWidths() {
  try {
    const pref = await fetchPref(WIDTHS_PREF_KEY)
    allWidths.value = pref?.value && typeof pref.value === 'object' ? pref.value : {}
  } catch {
    // 用户偏好不可用时退化为本次会话内记忆，不影响编辑
    allWidths.value = {}
  }
}

async function loadTables() {
  loading.value = true
  try {
    const data = await fetchTables(props.path)
    tables.value = data.tables || []
    writable.value = !!data.writable
    if (!tables.value.find(t => t.name === activeTable.value)) {
      activeTable.value = tables.value[0]?.name || ''
    }
    if (activeTable.value) await loadRows()
    else { rows.value = []; rowColumns.value = []; total.value = 0 }
  } catch (e) {
    ElMessage.error(e.message || '加载数据库失败')
  } finally {
    loading.value = false
  }
}

async function loadRows() {
  if (!activeTable.value) return
  loading.value = true
  try {
    const data = await fetchRows(props.path, activeTable.value, {
      limit: pageSize.value,
      offset: (page.value - 1) * pageSize.value,
      order: sort.value || undefined,
      filter: filterSpec.value?.conditions?.length ? JSON.stringify(filterSpec.value) : undefined,
    })
    rowColumns.value = data.columns || []
    rows.value = data.rows || []
    total.value = data.total || 0
  } catch (e) {
    ElMessage.error(e.message || '加载数据失败')
  } finally {
    loading.value = false
  }
}

async function selectTable(name) {
  activeTable.value = name
  page.value = 1
  filterSpec.value = null
  sort.value = null
  await loadRows()
}

function onPage(value) {
  page.value = value
  void loadRows()
}

function onPageSize(value) {
  pageSize.value = value
  page.value = 1
  void loadRows()
}

function onSort({ column, order }) {
  sort.value = order ? `${column}:${order}` : null
  void loadRows()
}

function onFilter(spec) {
  filterSpec.value = spec
  page.value = 1
  void loadRows()
}

async function onCellChange({ key, column, value }) {
  try {
    await updateCell(props.path, activeTable.value, key, column, value)
    const needle = JSON.stringify(key)
    const row = rows.value.find(r => JSON.stringify(r.__key__) === needle)
    if (row) row[column] = value
  } catch (e) {
    ElMessage.error(e.message || '更新失败')
  }
}

async function onRowsDelete(keys) {
  try {
    const data = await deleteRows(props.path, activeTable.value, keys)
    const remaining = Math.max(0, total.value - (data?.deleted || 0))
    page.value = Math.min(page.value, Math.max(1, Math.ceil(remaining / pageSize.value)))
    await loadRows()
  } catch (e) {
    ElMessage.error(e.message || '删除失败')
  }
}

async function onBulkSet({ keys, column, value }) {
  try {
    await updateCells(props.path, activeTable.value, keys, column, value)
    await loadRows()
  } catch (e) {
    ElMessage.error(e.message || '批量修改失败')
  }
}

function onColumnResize({ name, width }) {
  const forPath = { ...(allWidths.value[props.path] || {}), [name]: width }
  allWidths.value = { ...allWidths.value, [props.path]: forPath }
  savePref(WIDTHS_PREF_KEY, allWidths.value).catch(() => {})
}

async function onInsertRow() {
  if (!writable.value || !activeTable.value) return
  // 最小默认值：自增主键省略，文本空串 / 整数 0 / 浮点 0 / 其他 NULL，插入后再逐格编辑
  const values = {}
  const cols = (tableDef()?.columns || []).filter(c => !c.pk)
  for (const c of cols) {
    const t = String(c.type || '').toUpperCase()
    if (t.includes('INT')) values[c.name] = { t: 'i', v: 0 }
    else if (t.includes('REAL') || t.includes('FLOA') || t.includes('DOUB')) values[c.name] = { t: 'f', v: 0 }
    else if (t.includes('BLOB')) values[c.name] = { t: 'n', v: null }
    else values[c.name] = { t: 's', v: '' }
  }
  if (Object.keys(values).length === 0) {
    ElMessage.warning('该表没有可插入的非主键列')
    return
  }
  try {
    await insertRow(props.path, activeTable.value, values)
    await loadRows()
  } catch (e) {
    ElMessage.error(e.message || '插入失败')
  }
}

onMounted(() => { void loadWidths() })

watch(() => props.path, () => {
  activeTable.value = ''
  page.value = 1
  filterSpec.value = null
  sort.value = null
  void loadTables()
}, { immediate: true })
</script>

<template>
  <div class="flex h-full min-h-0 bg-[#1e1e1e] text-[#d4d4d4]" :data-db-path="path">
    <aside class="w-56 shrink-0 overflow-auto border-r border-[#3c3c3c] bg-[#252526]">
      <div class="border-b border-[#3c3c3c] px-3 py-2 text-xs text-[#bbb]">
        <div class="truncate" :title="path">{{ path }}</div>
        <div class="mt-1">
          <span v-if="writable" class="text-[#89d185]">可读写</span>
          <span v-else class="text-[#e6a23c]">只读（应用数据库）</span>
        </div>
      </div>
      <div class="px-2 py-1 text-xs text-[#888]">表</div>
      <button
        v-for="t in tables"
        :key="t.name"
        class="block w-full truncate px-3 py-1 text-left text-sm hover:bg-[#2a2d2e]"
        :class="t.name === activeTable ? 'bg-[#04395e]' : ''"
        :title="`${t.name} (${t.row_count})`"
        @click="selectTable(t.name)"
      >
        {{ t.name }} <span class="text-[#888]">({{ t.row_count }})</span>
      </button>
      <div v-if="!tables.length && !loading" class="px-3 py-2 text-xs text-[#888]">无表</div>
    </aside>

    <section class="flex min-w-0 flex-1 flex-col">
      <div class="flex items-center gap-2 border-b border-[#3c3c3c] px-3 py-2 text-xs">
        <span class="font-semibold">{{ activeTable || '未选择表' }}</span>
        <span class="text-[#888]">共 {{ total }} 行</span>
        <span class="flex-1"></span>
        <button class="rounded border border-[#555] px-2 py-1 hover:bg-[#333] disabled:opacity-40" :disabled="!writable || !activeTable" @click="onInsertRow">插入行</button>
      </div>

      <DataTable
        v-if="activeTable"
        :key="activeTable"
        class="min-h-0 flex-1"
        :columns="columns"
        :rows="rows"
        :total="total"
        :loading="loading"
        :writable="writable"
        :page="page"
        :page-size="pageSize"
        :column-widths="widths"
        :locale="locale"
        @update:page="onPage"
        @update:page-size="onPageSize"
        @update:sort="onSort"
        @update:filter="onFilter"
        @cell-change="onCellChange"
        @rows-delete="onRowsDelete"
        @bulk-set="onBulkSet"
        @column-resize="onColumnResize"
      />
      <div v-else class="p-4 text-sm text-[#888]">{{ loading ? '加载中...' : '无数据' }}</div>
      <div v-if="!writable" class="border-t border-[#3c3c3c] px-3 py-1 text-xs text-[#e6a23c]">应用自身数据库为只读：可浏览，不可编辑/插入/删除。</div>
    </section>
  </div>
</template>
