// 渲染状态的绑定（render.h）。
//
// 读取路径（与 render.h 的文档一致）：
//   render_state → row_iterator → 每行的 cells 迭代器 → 每个 cell 的 raw / style
//
// 每个「out」参数都是**调用方预分配**的结构体指针 —— 所以每层迭代器都要
// 先在引擎内存里占一块，迭代结束后释放。
//
// 所有枚举取值（ROW_ITERATOR / CELLS / RAW / STYLE …）都从 ABI 清单读，
// 不硬编码（§4.3）。

import type { GhosttyExports } from '../wasm.ts'
import { alloc, free, memoryView, readU16, readU32, readU8 } from '../wasm.ts'
import { allocSized, readSizedU16 } from './sized.ts'
import { getEnumValue, getType } from '../abi.ts'
import type { TerminalHandle } from './terminal.ts'

/** 渲染状态句柄。 */
export type RenderStateHandle = number
/** 行迭代器句柄。 */
export type RowIteratorHandle = number
/** 行内单元格迭代器句柄。 */
export type RowCellsHandle = number

function opaqueSize(name: string): number {
  const type = getType(name)
  return type.size ?? 4
}

/**
 * 读**当前行**的选区范围（行内列区间，**含两端**）。
 *
 * 数据项 `GHOSTTY_RENDER_STATE_ROW_DATA_SELECTION`（render.h）：
 *   `GhosttyRenderStateRowSelection { size, start_x, end_x }`
 *   —— 「Start column of the row-local selection range, inclusive」。
 *
 * ⚠️ **该行不与当前选区相交时返回 `GHOSTTY_NO_VALUE`**（-4）→ 这里返回 `null`。
 *
 * ⚠️ `GhosttyRenderStateRowSelection` 是 **sized struct** —— 必须先写 `size`
 *   字段，否则引擎返回 `GHOSTTY_INVALID_VALUE`（-2）（实测踩过）。
 *
 * @param iterator 已定位到某行的行迭代器
 */
export function rowSelection(
  exports: GhosttyExports,
  iterator: RowIteratorHandle,
): { startX: number; endX: number } | null {
  const out = allocSized(exports, 'GhosttyRenderStateRowSelection')
  try {
    const status = (exports.ghostty_render_state_row_get as (
      iterator: number,
      data: number,
      out: number,
    ) => number)(
      iterator,
      getEnumValue('GhosttyRenderStateRowData', 'SELECTION'),
      out,
    )
    if (status === RESULT_NO_VALUE) return null
    if (status !== RESULT_SUCCESS) {
      throw new Error(`读取行选区失败：GhosttyResult=${status}`)
    }
    return {
      startX: readSizedU16(exports, out, 'GhosttyRenderStateRowSelection', 'start_x'),
      endX: readSizedU16(exports, out, 'GhosttyRenderStateRowSelection', 'end_x'),
    }
  } finally {
    free(exports, out)
  }
}

/**
 * 设置渲染状态的 **overscan**（视口上下额外捕获的行数）。
 *
 * `GHOSTTY_RENDER_STATE_OPT_OVERSCAN` 接受 `GhosttyRenderStateOverscan` 指针
 * （above / below 两个 u16）。捕获出来的行会带负的 `VIEWPORT_Y`（上方）或
 * 大于等于视口行数的 `VIEWPORT_Y`（下方）—— 用于「末尾仅光标行不显示」时
 * 从上方补一行历史内容。
 */
export function setRenderStateOverscan(
  exports: GhosttyExports,
  state: RenderStateHandle,
  above: number,
  below: number,
): void {
  const type = getType('GhosttyRenderStateOverscan')
  const slot = alloc(exports, type.size ?? 4)
  try {
    const aboveOffset = type.fields?.above?.offset ?? 0
    const belowOffset = type.fields?.below?.offset ?? 2
    const view = memoryView(exports)
    view.setUint16(slot + aboveOffset, Math.max(0, Math.floor(Number(above) || 0)), true)
    view.setUint16(slot + belowOffset, Math.max(0, Math.floor(Number(below) || 0)), true)
    const status = (exports.ghostty_render_state_set as (
      state: number,
      option: number,
      value: number,
    ) => number)(
      state,
      getEnumValue('GhosttyRenderStateOption', 'OVERSCAN'),
      slot,
    )
    if (status !== 0) {
      throw new Error(`设置渲染状态 overscan 失败：GhosttyResult=${status}`)
    }
  } finally {
    free(exports, slot)
  }
}

/**
 * 读当前迭代器所在行的**视口行号**（`GHOSTTY_RENDER_STATE_ROW_DATA_VIEWPORT_Y`）。
 *
 * ⚠️ 有 overscan 时迭代器位置 ≠ 视口行号：上方 overscan 行是**负数**；无
 *   overscan 时与位置相同（0..rows-1）。结果写入 `out`（4 字节 int32）并返回。
 */
export function rowViewportYInto(
  exports: GhosttyExports,
  iterator: RowIteratorHandle,
  out: number,
): number {
  const status = (exports.ghostty_render_state_row_get as (
    iterator: number,
    data: number,
    out: number,
  ) => number)(
    iterator,
    getEnumValue('GhosttyRenderStateRowData', 'VIEWPORT_Y'),
    out,
  )
  if (status === RESULT_NO_VALUE) {
    throw new Error('读取行视口行号失败：该行没有 VIEWPORT_Y')
  }
  if (status !== RESULT_SUCCESS) {
    throw new Error(`读取行视口行号失败：GhosttyResult=${status}`)
  }
  return memoryView(exports).getInt32(out, true)
}

/** 创建渲染状态。 */
export function createRenderState(exports: GhosttyExports): {
  handle: RenderStateHandle
  slot: number
} {
  const slot = alloc(exports, opaqueSize('GhosttyRenderState'))
  const status = (exports.ghostty_render_state_new as (
    allocator: number,
    out: number,
  ) => number)(0, slot)
  if (status !== 0) {
    free(exports, slot)
    throw new Error(`ghostty_render_state_new 失败：GhosttyResult=${status}`)
  }
  return { handle: readU32(exports, slot), slot }
}

/** 释放渲染状态。 */
export function freeRenderState(
  exports: GhosttyExports,
  handle: RenderStateHandle,
  slot: number,
): void {
  ;(exports.ghostty_render_state_free as (state: number) => void)(handle)
  free(exports, slot)
}

/** 用终端的当前状态刷新渲染状态。 */
export function updateRenderState(
  exports: GhosttyExports,
  state: RenderStateHandle,
  terminal: TerminalHandle,
): void {
  const status = (exports.ghostty_render_state_update as (
    state: number,
    terminal: number,
  ) => number)(state, terminal)
  if (status !== 0) {
    throw new Error(`ghostty_render_state_update 失败：GhosttyResult=${status}`)
  }
}

/** 取渲染状态的行列数。 */
export function getRenderStateSize(
  exports: GhosttyExports,
  state: RenderStateHandle,
): { cols: number; rows: number } {
  const colsSlot = alloc(exports, 4)
  const rowsSlot = alloc(exports, 4)
  try {
    const get = exports.ghostty_render_state_get as (
      state: number,
      data: number,
      out: number,
    ) => number
    const colsStatus = get(state, getEnumValue('GhosttyRenderStateData', 'COLS'), colsSlot)
    const rowsStatus = get(state, getEnumValue('GhosttyRenderStateData', 'ROWS'), rowsSlot)
    if (colsStatus !== 0 || rowsStatus !== 0) {
      throw new Error(`取渲染状态尺寸失败（${colsStatus} / ${rowsStatus}）`)
    }
    const view = new DataView(exports.memory.buffer)
    return {
      cols: view.getUint32(colsSlot, true),
      rows: view.getUint32(rowsSlot, true),
    }
  } finally {
    free(exports, colsSlot)
    free(exports, rowsSlot)
  }
}

/** 创建一个行迭代器（遍历渲染状态捕获的全部行）。 */
export function createRowIterator(exports: GhosttyExports, state: RenderStateHandle): {
  handle: RowIteratorHandle
  slot: number
} {
  const slot = alloc(exports, opaqueSize('GhosttyRenderStateRowIterator'))
  // 两步，顺序不能换（render.h 的文档写得很死）：
  //   ① row_iterator_new —— **创建**迭代器，句柄写进 slot；
  //   ② render_state_get(ROW_ITERATOR) —— 把渲染状态**绑定**到迭代器上。
  // 少做第 ① 步，第 ② 步会返回 GHOSTTY_INVALID_VALUE（实测踩过）。
  const newStatus = (exports.ghostty_render_state_row_iterator_new as (
    allocator: number,
    out: number,
  ) => number)(0, slot)
  if (newStatus !== 0) {
    free(exports, slot)
    throw new Error(`创建行迭代器失败：GhosttyResult=${newStatus}`)
  }
  const status = (exports.ghostty_render_state_get as (
    state: number,
    data: number,
    out: number,
  ) => number)(state, getEnumValue('GhosttyRenderStateData', 'ROW_ITERATOR'), slot)
  if (status !== 0) {
    freeRowIterator(exports, readU32(exports, slot), slot)
    throw new Error(`绑定行迭代器失败：GhosttyResult=${status}`)
  }
  return { handle: readU32(exports, slot), slot }
}

/** 释放行迭代器。 */
export function freeRowIterator(
  exports: GhosttyExports,
  handle: RowIteratorHandle,
  slot: number,
): void {
  ;(exports.ghostty_render_state_row_iterator_free as (it: number) => void)(handle)
  free(exports, slot)
}

/** 迭代器是否还有下一行。 */
export function rowIteratorNext(exports: GhosttyExports, handle: RowIteratorHandle): boolean {
  return (exports.ghostty_render_state_row_iterator_next as (it: number) => boolean)(handle)
}

/**
 * 迭代到下一个**需要重绘**的行（S-A3 的脏行来源）。
 *
 * 官方头文件（vendor/ghostty-vt-1.1.0/include/ghostty/vt/render.h）：
 *   > If the global dirty state is GHOSTTY_RENDER_STATE_DIRTY_FALSE, this
 *   > returns false. If it is DIRTY_PARTIAL, clean rows are skipped. If it is
 *   > DIRTY_FULL, every remaining row is returned regardless of its per-row
 *   > dirty flag. … @param[out] out_y Receives the row's position in the
 *   > iterator when true is returned. **Without overscan, this is the viewport
 *   > y.**
 *
 * ⚠️ 与 {@link rowIteratorNext} **二选一**：两者都推进同一个迭代器，
 *   混用会跳行（行迭代器是**一次性**的）。
 * ⚠️ `out_y` 是 `uint16_t` → 2 字节。
 */
export function rowIteratorNextDirty(
  exports: GhosttyExports,
  handle: RowIteratorHandle,
  out: number,
): boolean {
  return (exports.ghostty_render_state_row_iterator_next_dirty as (
    it: number,
    out: number,
  ) => boolean)(handle, out)
}

/**
 * 清掉所有脏标记（**一帧完整画成功后**调用）。
 *
 * 官方头文件：
 *   > Mark all dirty render-state data as consumed. This sets the global dirty
 *   > state to GHOSTTY_RENDER_STATE_DIRTY_FALSE and **clears every per-row
 *   > dirty flag**. It is idempotent … **Call this only after a complete frame
 *   > has been rendered successfully**.
 *
 * ⚠️ **不是 `end_update`** —— 那个只做「deferred work」，实测**不清**脏标记
 *   （探针实测：调 `end_update` 后脏行依旧）。
 */
export function cleanRenderState(exports: GhosttyExports, state: RenderStateHandle): void {
  const status = (exports.ghostty_render_state_clean as (state: number) => number)(state)
  if (status !== 0) {
    throw new Error(`ghostty_render_state_clean 失败：GhosttyResult=${status}`)
  }
}

/** 取当前行的单元格迭代器。 */
export function createRowCells(
  exports: GhosttyExports,
  iterator: RowIteratorHandle,
): { handle: RowCellsHandle; slot: number } {
  const slot = alloc(exports, opaqueSize('GhosttyRenderStateRowCells'))
  // 同样两步：先 row_cells_new 创建，再 row_get(CELLS) 填充。
  const newStatus = (exports.ghostty_render_state_row_cells_new as (
    allocator: number,
    out: number,
  ) => number)(0, slot)
  if (newStatus !== 0) {
    free(exports, slot)
    throw new Error(`创建行单元格迭代器失败：GhosttyResult=${newStatus}`)
  }
  const status = (exports.ghostty_render_state_row_get as (
    iterator: number,
    data: number,
    out: number,
  ) => number)(iterator, getEnumValue('GhosttyRenderStateRowData', 'CELLS'), slot)
  if (status !== 0) {
    freeRowCells(exports, readU32(exports, slot), slot)
    throw new Error(`取行单元格迭代器失败：GhosttyResult=${status}`)
  }
  return { handle: readU32(exports, slot), slot }
}

/** 释放行单元格迭代器。 */
export function freeRowCells(
  exports: GhosttyExports,
  handle: RowCellsHandle,
  slot: number,
): void {
  ;(exports.ghostty_render_state_row_cells_free as (cells: number) => void)(handle)
  free(exports, slot)
}

/** 单元格迭代器是否还有下一个。 */
export function rowCellsNext(exports: GhosttyExports, handle: RowCellsHandle): boolean {
  return (exports.ghostty_render_state_row_cells_next as (cells: number) => boolean)(handle)
}

/** 取当前 cell 的原始打包值（GhosttyCell，u64）。 */
export function cellRaw(exports: GhosttyExports, cells: RowCellsHandle, out: number): void {
  const status = (exports.ghostty_render_state_row_cells_get as (
    cells: number,
    data: number,
    out: number,
  ) => number)(cells, getEnumValue('GhosttyRenderStateRowCellsData', 'RAW'), out)
  if (status !== 0) {
    throw new Error(`取 cell 原始值失败：GhosttyResult=${status}`)
  }
}

/** 取当前 cell 的样式（GhosttyStyle，16 字节）。 */
export function cellStyle(exports: GhosttyExports, cells: RowCellsHandle, out: number): void {
  const status = (exports.ghostty_render_state_row_cells_get as (
    cells: number,
    data: number,
    out: number,
  ) => number)(cells, getEnumValue('GhosttyRenderStateRowCellsData', 'STYLE'), out)
  if (status !== 0) {
    throw new Error(`取 cell 样式失败：GhosttyResult=${status}`)
  }
}

/** 取当前 cell 的字素簇长度（码点数，含基字符）。 */
export function cellGraphemesLen(
  exports: GhosttyExports,
  cells: RowCellsHandle,
  out: number,
): number {
  const status = (exports.ghostty_render_state_row_cells_get as (
    cells: number,
    data: number,
    out: number,
  ) => number)(cells, getEnumValue('GhosttyRenderStateRowCellsData', 'GRAPHEMES_LEN'), out)
  if (status !== 0) {
    throw new Error(`取 cell 字素簇长度失败：GhosttyResult=${status}`)
  }
  return new DataView(exports.memory.buffer).getUint32(out, true)
}

/**
 * 光标在**视口**里的状态（D-R11 的「画光标」分支的输入）。
 *
 * ⚠️ **视口坐标**：不是屏幕绝对坐标 —— 与渲染层的行号空间一致（视口第 0 行
 *   = 网格第 0 行）。
 */
export interface EngineCursorState {
  /** 视口列号（0 起）；引擎没给值时为 `null`。 */
  x: number | null
  /** 视口行号（0 起）；引擎没给值时为 `null`。 */
  y: number | null
  /** 光标是否可见。 */
  visible: boolean
  /** 光标是否闪烁。 */
  blinking: boolean
  /** 光标颜色（RGB）；引擎没给值时为 `null`。 */
  color: { r: number; g: number; b: number } | null
}

/** `ghostty_render_state_get` 的返回值：成功 / 「当前没有值」。 */
const RESULT_SUCCESS = 0
const RESULT_NO_VALUE = -4

/**
 * 读光标状态（`CURSOR_VIEWPORT_X/Y` / `CURSOR_VISIBLE` / `CURSOR_BLINKING` /
 * `COLOR_CURSOR`）。
 *
 * 官方头文件（vendor/ghostty-vt-1.1.0/include/ghostty/vt/render.h）：
 *   > `CURSOR_VIEWPORT_X` / `CURSOR_VIEWPORT_Y` —— "Returns GHOSTTY_NO_VALUE
 *   > when CURSOR_VIEWPORT_HAS_VALUE is false."
 *
 * ⚠️ **必须在 `updateRenderState()` 之后读** —— 渲染状态是终端状态的快照。
 *
 * @param exports 引擎导出
 * @param state   渲染状态句柄
 */
export function readCursor(
  exports: GhosttyExports,
  state: RenderStateHandle,
): EngineCursorState {
  const get = exports.ghostty_render_state_get as (
    state: number,
    data: number,
    out: number,
  ) => number
  const colorSize = getType('GhosttyColorRgb').size ?? 3
  const flagSlot = alloc(exports, 1)
  const xSlot = alloc(exports, 2)
  const ySlot = alloc(exports, 2)
  const colorSlot = alloc(exports, colorSize)
  try {
    const readFlag = (suffix: string): boolean => {
      const status = get(state, getEnumValue('GhosttyRenderStateData', suffix), flagSlot)
      if (status !== RESULT_SUCCESS) {
        throw new Error(`取渲染状态 ${suffix} 失败：GhosttyResult=${status}`)
      }
      return readU8(exports, flagSlot) !== 0
    }
    const readPosition = (suffix: string, slot: number): number | null => {
      const status = get(state, getEnumValue('GhosttyRenderStateData', suffix), slot)
      if (status === RESULT_NO_VALUE) return null
      if (status !== RESULT_SUCCESS) {
        throw new Error(`取渲染状态 ${suffix} 失败：GhosttyResult=${status}`)
      }
      return readU16(exports, slot)
    }

    const visible = readFlag('CURSOR_VISIBLE')
    const blinking = readFlag('CURSOR_BLINKING')
    const x = readPosition('CURSOR_VIEWPORT_X', xSlot)
    const y = readPosition('CURSOR_VIEWPORT_Y', ySlot)

    let color: EngineCursorState['color'] = null
    const colorStatus = get(
      state,
      getEnumValue('GhosttyRenderStateData', 'COLOR_CURSOR'),
      colorSlot,
    )
    if (colorStatus === RESULT_SUCCESS) {
      const bytes = new Uint8Array(exports.memory.buffer, colorSlot, colorSize)
      color = { r: bytes[0] ?? 0, g: bytes[1] ?? 0, b: bytes[2] ?? 0 }
    } else if (colorStatus !== RESULT_NO_VALUE) {
      throw new Error(`取渲染状态 COLOR_CURSOR 失败：GhosttyResult=${colorStatus}`)
    }

    return { x, y, visible, blinking, color }
  } finally {
    free(exports, flagSlot)
    free(exports, xSlot)
    free(exports, ySlot)
    free(exports, colorSlot)
  }
}
