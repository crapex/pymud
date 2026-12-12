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
    <div class="flex items-start border-b border-[#3c3c3c] bg-[#252526]">
      <TableFilterBar class="min-w-0 flex-1" :model-value="filterSpec" :columns="columns" :locale="locale" @update:model-value="filterSpec = $event" @apply="onApplyFilter" />
      <!-- mousedown.prevent 阻止编辑框失焦，否则按钮会在 click 前被 blur→cancelEdit 卸载 -->
      <button
        v-if="editing"
        data-cancel-edit
        class="mr-3 mt-2 shrink-0 rounded border border-[#555] px-2 py-0.5 text-xs text-[#d4d4d4] hover:bg-[#333]"
        @mousedown.prevent
        @click="cancelEdit"
      >{{ labels.cancelEdit }}</button>
    </div>

    <div v-if="writable && selection.length" class="flex items-center gap-2 border-b border-[#3c3c3c] bg-[#2d2d2d] px-3 py-1 text-xs">
      <span class="text-[#bbb]">{{ labels.selected(selection.length) }}</span>
      <button class="rounded border border-[#555] px-2 py-0.5 text-[#f48771] hover:bg-[#333]" @click="deleteSelected">{{ labels.deleteSelected }}</button>
      <button class="rounded border border-[#555] px-2 py-0.5 hover:bg-[#333]" @click="openBulk">{{ labels.bulkEdit }}</button>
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
                <button data-set-null class="rounded border border-[#555] px-1 text-[10px] text-[#e6a23c] hover:bg-[#333]" @mousedown.prevent @click.stop="setCellNull(row)">NULL</button>
              </template>
              <template v-else>
                <span :class="isNullCell(row[column.name]) ? 'italic text-[#888]' : ''">{{ displayCell(row[column.name]) }}</span>
                <button
                  v-if="isLongText(row[column.name])"
                  data-expand
                  class="rounded px-1 text-[#888] hover:bg-[#3c3c3c] hover:text-[#d4d4d4]"
                  :title="labels.expand"
                  @click.stop="openDialog($index, column.name, row)"
                >⤢</button>
              </template>
            </div>
          </template>
        </el-table-column>
        <el-table-column v-if="writable" label="操作" width="70">
          <template #default="{ row }">
            <button class="rounded px-1 text-[#f48771] hover:bg-[#3c3c3c]" @click="deleteRow(row)">{{ labels.delete }}</button>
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
          <span class="w-16 text-[#bbb]">{{ labels.targetColumn }}</span>
          <select v-model="bulk.column" data-bulk-column class="rounded border border-[#555] bg-[#1e1e1e] px-1 py-0.5 text-[#d4d4d4]">
            <option v-for="column in columns" :key="column.name" :value="column.name">{{ column.name }}</option>
          </select>
        </label>
        <label class="flex items-center gap-2">
          <span class="w-16 text-[#bbb]">{{ labels.newValue }}</span>
          <input v-model="bulk.text" data-bulk-value :disabled="bulk.setNull" class="w-52 rounded border border-[#555] bg-[#1e1e1e] px-1 py-0.5 text-[#d4d4d4]" />
        </label>
        <label class="flex items-center gap-2">
          <input v-model="bulk.setNull" data-bulk-null type="checkbox" />
          <span class="text-[#bbb]">{{ labels.setNull }}</span>
        </label>
      </div>
      <template #footer>
        <button class="mr-2 rounded border border-[#555] px-3 py-1 text-xs hover:bg-[#333]" @click="bulk.open = false">{{ labels.cancel }}</button>
        <button class="rounded border border-[#007acc] px-3 py-1 text-xs text-[#89d185] hover:bg-[#333]" @click="submitBulk">{{ labels.confirm }}</button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
/* el-table / 弹窗的默认浅色主题 → 覆盖成本项目的 VS Code Dark 色板 */
.data-table-theme {
  --el-table-bg-color: #1e1e1e;
  --el-table-tr-bg-color: #1e1e1e;
  --el-table-header-bg-color: #2d2d2d;
  --el-table-border-color: #3c3c3c;
  --el-table-text-color: #d4d4d4;
  --el-table-header-text-color: #bbb;
  --el-table-row-hover-bg-color: #2a2d2e;
  --el-table-current-row-bg-color: #04395e;
  --el-fill-color-lighter: #2a2d2e;
  --el-bg-color: #1e1e1e;
  --el-text-color-regular: #d4d4d4;
  --el-border-color-lighter: #3c3c3c;
  --el-input-bg-color: #1e1e1e;
  --el-input-text-color: #d4d4d4;
  --el-input-border-color: #555;
  --el-dialog-bg-color: #252526;
  --el-text-color-primary: #d4d4d4;
}
.data-table {
  font-size: 12px;
}
</style>
