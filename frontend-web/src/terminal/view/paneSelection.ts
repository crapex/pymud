// 分屏**上半屏**（消息级行来源）的选区模型（D22）。
//
// 上半屏的行来自消息缓存（`toEngineRows` 摊成的引擎形状格子行），**不在引擎的
// 视口里** → 引擎的选区控制器（`core/selection.ts`）够不着它 → 必须有一套独立
// 的「消息行选区」模型（与引擎选区同一时刻只有一处生效）：
//
//   · 坐标 = 上半屏**可见行**的局部行号（0 起）+ 列号（0 起）；
//   · 高亮 = 渲染器认的 `row.selection`（列区间，含两端）→ 组件在渲染前把
//     选区套进行里（`applyPaneSelection`）；
//   · 复制纯文本 = 按字符区间从格子里取码位（跳过宽字符的占位尾格）；
//   · 双击选词 / 三击选行 = 由这里的纯函数直接给出选区。
//
// **拖选的端点语义**：与直觉一致 —— 起止格都**含**（指针所在格也选中）；
// 正序 / 反序拖选归一化成相同的起止格。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

import type { EngineRow } from '../core/engine.ts'

/** 上半屏的一格（局部行号 + 列号，均 0 起）。 */
export interface PaneCell {
  row: number
  col: number
}

/** 上半屏选区（拖动时的锚点 + 当前焦点，可反序）。 */
export interface PaneSelection {
  anchor: PaneCell
  focus: PaneCell
}

/** 某一行的高亮列区间（含两端）。 */
export interface PaneRowRange {
  startX: number
  endX: number
}

/** 按「行优先、列其次」比较两格。 */
function compareCells(a: PaneCell, b: PaneCell): number {
  if (a.row !== b.row) return a.row - b.row
  return a.col - b.col
}

/** 选区归一化：起点在前、终点在后（正序 / 反序拖选结果相同）。 */
export function normalizePaneSelection(selection: PaneSelection): {
  start: PaneCell
  end: PaneCell
} {
  if (compareCells(selection.anchor, selection.focus) <= 0) {
    return { start: { ...selection.anchor }, end: { ...selection.focus } }
  }
  return { start: { ...selection.focus }, end: { ...selection.anchor } }
}

/**
 * 选区 → 每一行的高亮列区间。
 *
 * 跨行时：首行从 start.col 到列尾、中间整行、末行从 0 到 end.col；单行只标
 * 起止列。列号夹在 `[0, cols−1]`。
 */
export function paneRowRanges(selection: PaneSelection, cols: number): Map<number, PaneRowRange> {
  const out = new Map<number, PaneRowRange>()
  const total = Math.floor(Number(cols))
  if (!Number.isFinite(total) || total <= 0) return out
  const lastCol = total - 1
  const clampCol = (value: number): number =>
    Math.max(0, Math.min(lastCol, Math.floor(Number(value) || 0)))
  const { start, end } = normalizePaneSelection(selection)
  const startRow = Math.max(0, Math.floor(start.row))
  const endRow = Math.max(startRow, Math.floor(end.row))
  for (let row = startRow; row <= endRow; row += 1) {
    const startX = row === startRow ? clampCol(start.col) : 0
    const endX = row === endRow ? clampCol(end.col) : lastCol
    if (endX >= startX) out.set(row, { startX, endX })
  }
  return out
}

/**
 * 把选区的行内范围套到行上（渲染前调用）。
 *
 * ⚠️ **不就地改写原行**（行对象是缓存产物 → 改写会污染下一帧）→ 只复制
 *   与选区相交的行。没有选区 / 没有相交行时原样返回。
 */
export function applyPaneSelection(
  rows: EngineRow[],
  selection: PaneSelection | null,
  cols: number,
): EngineRow[] {
  if (!selection || !Array.isArray(rows) || rows.length === 0) return rows
  const ranges = paneRowRanges(selection, cols)
  if (ranges.size === 0) return rows
  let changed = false
  const out = rows.map((row) => {
    const range = ranges.get(row.index)
    if (!range) return row
    changed = true
    return { ...row, selection: { startX: range.startX, endX: range.endX } }
  })
  return changed ? out : rows
}

/**
 * 选区 → 纯文本（字符级；跨行以 `\n` 连接）。
 *
 * · 宽字符的占位尾格（码位 0）跳过（不产生空字符）；
 * · 行尾空白裁掉（与终端纯文本复制的 `TRIM` 口径一致）；
 * · 行内空格保留。
 */
export function paneSelectionText(rows: EngineRow[], selection: PaneSelection | null): string {
  if (!selection || !Array.isArray(rows) || rows.length === 0) return ''
  const { start, end } = normalizePaneSelection(selection)
  const startRow = Math.max(0, Math.floor(start.row))
  const endRow = Math.max(startRow, Math.floor(end.row))
  const lines: string[] = []
  for (let r = startRow; r <= endRow; r += 1) {
    const row = rows[r]
    if (!row || !row.cells) {
      lines.push('')
      continue
    }
    const cells = row.cells
    const from = r === startRow ? Math.max(0, Math.floor(start.col)) : 0
    const to =
      r === endRow
        ? Math.min(Math.floor(end.col), cells.length - 1)
        : cells.length - 1
    let line = ''
    for (let c = from; c <= to; c += 1) {
      const cell = cells[c]
      if (!cell) continue
      if (cell.codepoint === 0) continue
      line += String.fromCodePoint(cell.codepoint)
    }
    // 行尾空白裁掉（空格 / 制表符）
    lines.push(line.replace(/[ \t]+$/, ''))
  }
  return lines.join('\n')
}

/** 某列是否算「词内」（空白与空列不算；宽字符的占位尾格随字一起算）。 */
function cellIsWord(row: EngineRow, col: number): boolean {
  const cell = row.cells[col]
  if (!cell) return false
  if (cell.wide === 'SPACER_TAIL') return true
  const cp = cell.codepoint
  return cp !== 0 && cp !== 32 && cp !== 9
}

/**
 * 双击选词：锚点所在词（向左右扩到非词边界）。
 *
 * @returns 选区；点空白 / 行外返回 `null`
 */
export function wordSelectionAt(
  rows: EngineRow[],
  cell: PaneCell,
  cols: number,
): PaneSelection | null {
  const row = rows[cell.row]
  if (!row) return null
  const total = Math.max(0, Math.floor(Number(cols) || 0))
  const col = Math.floor(cell.col)
  if (col < 0 || col >= total) return null
  if (!cellIsWord(row, col)) return null
  let start = col
  while (start - 1 >= 0 && cellIsWord(row, start - 1)) start -= 1
  let end = col
  while (end + 1 < total && cellIsWord(row, end + 1)) end += 1
  return {
    anchor: { row: cell.row, col: start },
    focus: { row: cell.row, col: end },
  }
}

/** 三击选行：整行 0..cols−1。 */
export function lineSelectionAt(row: number, cols: number): PaneSelection {
  const total = Math.max(0, Math.floor(Number(cols) || 0))
  const r = Math.max(0, Math.floor(Number(row) || 0))
  return {
    anchor: { row: r, col: 0 },
    focus: { row: r, col: Math.max(0, total - 1) },
  }
}
