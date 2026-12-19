<script setup>
// 通用数据表格：不认识具体数据源，只消费「列 / 行 / 总数 / 页码 / 筛选规格」。
// SQLite 面板与将来的 dict 表都复用本组件。
import { computed, nextTick, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { tableLabels } from './labels.js'
import { displayCell, isBlobCell, isLongText, isNullCell, parseCellInput } from './cellValue.js'
import TableFilterBar from './TableFilterBar.vue'
import TablePagination from './TablePagination.vue'
import CellEditorDialog from './CellEditorDialog.vue'

const props = defineProps({
  columns: { type: Array, default: () => [] },
  rows: { type: Array, default: () => [] },
  total: { type: Number, default: 0 },
  loading: { type: Boolean, default: false },
  writable: { type: Boolean, default: false },
  page: { type: Number, default: 1 },
  pageSize: { type: Number, default: 100 },
  columnWidths: { type: Object, default: () => ({}) },
  locale: { type: String, default: 'zh' },
})
const emit = defineEmits([
  'update:page', 'update:page-size', 'update:sort', 'update:filter',
  'cell-change', 'cell-edit-open', 'column-resize', 'rows-delete', 'bulk-set',
])

const labels = computed(() => tableLabels(props.locale))
const tableRef = ref(null)
const selection = ref([])
const editing = ref(null) // { rowIndex, colName }
const draft = ref('')
const editInputRef = ref(null)
const localWidths = ref({})
const filterSpec = ref({ logic: 'and', conditions: [] })
const dialog = ref({ open: false, rowIndex: -1, colName: '', cell: null, type: '' })
const bulk = ref({ open: false, column: '', text: '', setNull: false })

const rowKey = row => JSON.stringify(row.__key__ ?? row)

const widths = computed(() => {
  const merged = { ...(props.columnWidths || {}), ...localWidths.value }
  const out = {}
  for (const column of props.columns) {
    const width = merged[column.name] || column.width
    if (width) out[column.name] = width
  }
  return out
})

const selectedKeys = computed(() => selection.value.map(row => row.__key__))

function typeOf(name) {
  return props.columns.find(column => column.name === name)?.type
}

function onSelectionChange(rows) {
  selection.value = rows
}

function onSortChange({ prop, order }) {
  emit('update:sort', {
    column: prop,
    order: order === 'ascending' ? 'asc' : order === 'descending' ? 'desc' : null,
  })
}

function onHeaderDragend(newWidth, oldWidth, column) {
  const name = column?.property || column?.columnKey
  if (!name) return
  localWidths.value = { ...localWidths.value, [name]: newWidth }
  emit('column-resize', { name, width: newWidth })
}

function onApplyFilter(spec) {
  filterSpec.value = spec
  emit('update:filter', spec)
}

// 双击分流：长文本直接开弹窗（行内单行输入看不清，也会让行高塌陷）。
function onCellDblClick(rowIndex, colName, row) {
  // 已在该格编辑时，格内双击只是定位光标，不能重跑开始编辑（会重置 draft）。
  if (editing.value && editing.value.rowIndex === rowIndex && editing.value.colName === colName) return
  if (!props.writable || isBlobCell(row[colName])) return
  if (isLongText(row[colName])) {
    openDialog(rowIndex, colName, row)
    return
  }
  startEdit(rowIndex, colName, row)
}

async function startEdit(rowIndex, colName, row) {
  if (!props.writable || isBlobCell(row[colName])) return
  editing.value = { rowIndex, colName }
  draft.value = row[colName]?.t === 'n' ? '' : String(row[colName]?.v ?? '')
  // 必须先让 DOM 渲染出输入框再聚焦，否则 ESC / blur 都收不到事件。
  await nextTick()
  // el-table-column 的 v-for 会让模板 ref 变成数组，取第一个即可
  const instance = Array.isArray(editInputRef.value) ? editInputRef.value[0] : editInputRef.value
  const input = instance?.$el?.querySelector?.('input')
  if (typeof instance?.focus === 'function') instance.focus()
  else input?.focus()
  const length = input?.value?.length ?? 0
  input?.setSelectionRange?.(length, length)
}

function cancelEdit() {
  editing.value = null
}

function commitEdit(row) {
  if (!editing.value) return
  const { rowIndex, colName } = editing.value
  const value = parseCellInput(row[colName], draft.value, typeOf(colName))
  if (!value) {
    ElMessage.error(labels.value.invalidValue)
    return
  }
  editing.value = null
  emit('cell-change', { key: row.__key__, column: colName, value, rowIndex })
}

function setCellNull(row) {
  if (!editing.value) return
  const { rowIndex, colName } = editing.value
  editing.value = null
  emit('cell-change', { key: row.__key__, column: colName, value: { t: 'n', v: null }, rowIndex })
}

function openDialog(rowIndex, colName, row) {
  dialog.value = { open: true, rowIndex, colName, cell: row[colName], type: typeOf(colName) }
  emit('cell-edit-open', { key: row.__key__, column: colName, value: row[colName] })
}

function submitDialog(value) {
  const { rowIndex, colName } = dialog.value
  const row = props.rows[rowIndex]
  dialog.value.open = false
  if (!row) return
  emit('cell-change', { key: row.__key__, column: colName, value, rowIndex })
}

async function confirmDelete(keys) {
  try {
    await ElMessageBox.confirm(
      labels.value.deleteConfirm(keys.length),
      labels.value.deleteTitle,
      { type: 'warning', confirmButtonText: labels.value.delete, cancelButtonText: labels.value.cancel },
    )
  } catch {
    return
  }
  emit('rows-delete', keys)
}

function deleteSelected() {
  confirmDelete(selectedKeys.value)
}

function deleteRow(row) {
  confirmDelete([row.__key__])
}

function openBulk() {
  bulk.value = { open: true, column: props.columns[0]?.name || '', text: '', setNull: false }
}

function submitBulk() {
  const column = bulk.value.column
  const value = bulk.value.setNull
    ? { t: 'n', v: null }
    : parseCellInput(null, bulk.value.text, typeOf(column))
  if (!value) {
    ElMessage.error(labels.value.invalidValue)
    return
  }
  bulk.value.open = false
  emit('bulk-set', { keys: selectedKeys.value, column, value })
}

// 数据换了（翻页 / 筛选 / 重载）后旧选择不再有效
watch(
  () => props.rows,
  () => {
    selection.value = []
    tableRef.value?.clearSelection?.()
  },
)
</script>

<template>
  <div class="data-table-theme flex h-full min-h-0 flex-col">
    <div class="flex items-start border-b border-[var(--pymud-ui-border)] bg-[var(--pymud-ui-surface)]">
      <TableFilterBar class="min-w-0 flex-1" :model-value="filterSpec" :columns="columns" :locale="locale" @update:model-value="filterSpec = $event" @apply="onApplyFilter" />
      <!-- mousedown.prevent 阻止编辑框失焦，否则按钮会在 click 前被 blur→cancelEdit 卸载 -->
      <button
        v-if="editing"
        data-cancel-edit
        class="mr-3 mt-2 shrink-0 rounded border border-[var(--pymud-ui-border)] px-2 py-0.5 text-xs text-[var(--pymud-ui-fg)] hover:bg-[var(--pymud-ui-surface-2)]"
        @mousedown.prevent
        @click="cancelEdit"
      >{{ labels.cancelEdit }}</button>
    </div>

    <div v-if="writable && selection.length" class="flex items-center gap-2 border-b border-[var(--pymud-ui-border)] bg-[var(--pymud-ui-surface-2)] px-3 py-1 text-xs">
      <span class="text-[var(--pymud-ui-dim-2)]">{{ labels.selected(selection.length) }}</span>
      <button class="rounded border border-[var(--pymud-ui-border)] px-2 py-0.5 text-[var(--pymud-ui-danger)] hover:bg-[var(--pymud-ui-surface-2)]" @click="deleteSelected">{{ labels.deleteSelected }}</button>
      <button class="rounded border border-[var(--pymud-ui-border)] px-2 py-0.5 hover:bg-[var(--pymud-ui-surface-2)]" @click="openBulk">{{ labels.bulkEdit }}</button>
    </div>

    <div class="min-h-0 flex-1 overflow-hidden">
      <el-table
        ref="tableRef"
        :data="rows"
        :row-key="rowKey"
        :empty-text="loading ? labels.loading : labels.empty"
        height="100%"
        class="data-table"
        @selection-change="onSelectionChange"
        @sort-change="onSortChange"
        @header-dragend="onHeaderDragend"
      >
        <el-table-column v-if="writable" type="selection" width="36" />
        <el-table-column
          v-for="column in columns"
          :key="column.name"
          :prop="column.name"
          :label="column.name"
          :width="widths[column.name]"
          :min-width="80"
          sortable="custom"
        >
          <template #default="{ row, $index }">
            <div class="flex min-h-[20px] items-center gap-1" :data-cell="column.name" @dblclick.stop="onCellDblClick($index, column.name, row)">
              <template v-if="editing && editing.rowIndex === $index && editing.colName === column.name">
                <el-input
                  ref="editInputRef"
                  v-model="draft"
                  size="small"
                  class="min-w-[60px]"
                  @keyup.enter="commitEdit(row)"
                  @keyup.esc="cancelEdit"
                  @blur="cancelEdit"
                  @click.stop
                  @dblclick.stop
                />
                <button data-set-null class="rounded border border-[var(--pymud-ui-border)] px-1 text-[10px] text-[var(--pymud-ui-warning)] hover:bg-[var(--pymud-ui-surface-2)]" @mousedown.prevent @click.stop="setCellNull(row)">NULL</button>
              </template>
              <template v-else>
                <span :class="isNullCell(row[column.name]) ? 'italic text-[var(--pymud-ui-dim-2)]' : ''">{{ displayCell(row[column.name]) }}</span>
                <button
                  v-if="isLongText(row[column.name])"
                  data-expand
                  class="rounded px-1 text-[var(--pymud-ui-dim-2)] hover:bg-[var(--pymud-ui-surface-2)] hover:text-[var(--pymud-ui-fg)]"
                  :title="labels.expand"
                  @click.stop="openDialog($index, column.name, row)"
                >⤢</button>
              </template>
            </div>
          </template>
        </el-table-column>
        <el-table-column v-if="writable" label="操作" width="70">
          <template #default="{ row }">
            <button class="rounded px-1 text-[var(--pymud-ui-danger)] hover:bg-[var(--pymud-ui-surface-2)]" @click="deleteRow(row)">{{ labels.delete }}</button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <TablePagination
      :page="page"
      :page-size="pageSize"
      :total="total"
      :locale="locale"
      @update:page="$emit('update:page', $event)"
      @update:page-size="$emit('update:page-size', $event)"
    />

    <CellEditorDialog
      :model-value="dialog.open"
      :cell="dialog.cell"
      :column="{ name: dialog.colName, type: dialog.type }"
      :locale="locale"
      @update:model-value="dialog.open = $event"
      @submit="submitDialog"
    />

    <el-dialog v-model="bulk.open" :title="labels.bulkTitle" width="420px">
      <div class="flex flex-col gap-2 text-xs">
        <label class="flex items-center gap-2">
          <span class="w-16 text-[var(--pymud-ui-dim-2)]">{{ labels.targetColumn }}</span>
          <select v-model="bulk.column" data-bulk-column class="rounded border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-1 py-0.5 text-[var(--pymud-ui-fg)]">
            <option v-for="column in columns" :key="column.name" :value="column.name">{{ column.name }}</option>
          </select>
        </label>
        <label class="flex items-center gap-2">
          <span class="w-16 text-[var(--pymud-ui-dim-2)]">{{ labels.newValue }}</span>
          <input v-model="bulk.text" data-bulk-value :disabled="bulk.setNull" class="w-52 rounded border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-1 py-0.5 text-[var(--pymud-ui-fg)]" />
        </label>
        <label class="flex items-center gap-2">
          <input v-model="bulk.setNull" data-bulk-null type="checkbox" />
          <span class="text-[var(--pymud-ui-dim-2)]">{{ labels.setNull }}</span>
        </label>
      </div>
      <template #footer>
        <button class="mr-2 rounded border border-[var(--pymud-ui-border)] px-3 py-1 text-xs hover:bg-[var(--pymud-ui-surface-2)]" @click="bulk.open = false">{{ labels.cancel }}</button>
        <button class="rounded border border-[var(--pymud-ui-accent)] px-3 py-1 text-xs text-[var(--pymud-ui-success)] hover:bg-[var(--pymud-ui-surface-2)]" @click="submitBulk">{{ labels.confirm }}</button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
/*
 * el-table / 弹窗的配色 → 接到本项目的 UI 色板。
 *
 * 为什么不用 EP 自带的：EP 的暗色是「#141414 系」的通用暗色，与主窗体的
 * VS Code 深色不是一套，两边拼在一起有色差。但也不能用 EP 的亮色默认值——
 * 那会让表格在暗色主题下变成白底。
 *
 * 所以：**用我们的变量覆盖 EP 的变量**。暗色档位下这些变量的取值 = 改动前
 * 写死的值（像素级不变），亮色档位下自动切成浅色 —— EP 的表格、输入框、
 * 弹窗（teleport 到 body 的那些拿不到局部变量，仍走 html.dark 的全局档位）。
 */
.data-table-theme {
  --el-table-bg-color: var(--pymud-window-bg);
  --el-table-tr-bg-color: var(--pymud-window-bg);
  --el-table-header-bg-color: var(--pymud-ui-surface);
  --el-table-border-color: var(--pymud-ui-border);
  --el-table-text-color: var(--pymud-ui-fg);
  --el-table-header-text-color: var(--pymud-ui-dim-2);
  --el-table-row-hover-bg-color: var(--pymud-ui-surface-2);
  --el-table-current-row-bg-color: var(--pymud-window-selected);
  --el-fill-color-lighter: var(--pymud-ui-surface-2);
  --el-bg-color: var(--pymud-window-bg);
  --el-text-color-regular: var(--pymud-ui-fg);
  --el-border-color-lighter: var(--pymud-ui-border);
  --el-input-bg-color: var(--pymud-window-bg);
  --el-input-text-color: var(--pymud-ui-fg);
  --el-input-border-color: var(--pymud-ui-border);
  --el-dialog-bg-color: var(--pymud-ui-surface);
  --el-text-color-primary: var(--pymud-ui-fg);
}
.data-table {
  font-size: 12px;
}
</style>
