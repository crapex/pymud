// 跨分隔符选区（分屏上半屏消息行 ↔ 下半屏引擎视口行）。
//
// 纯函数：只把「视觉顺序上的跨屏选区」映射成两个独立选区模型的坐标，
// 不碰 DOM / 引擎 / store。
//
// 视觉顺序永远是「上半屏在前、下半屏在后」——不管用户是从上往下拖还是
// 从下往上反拖，归一化后都得到同一份起点/终点。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

import type { PaneSelection } from './paneSelection.ts'

/** 选区落在哪一半屏。 */
export type SelectionPane = 'top' | 'bottom'

/** 跨屏选区的端点（pane + 该屏可见局部格坐标）。 */
export interface CrossPoint {
  pane: SelectionPane
  /** 可见局部行号（0 起；上/下屏各自从顶行数）。 */
  row: number
  /** 列号（0 起）。 */
  col: number
}

/** 跨屏选区（anchor = 按下点，focus = 当前拖动点；可反序）。 */
export interface CrossSelection {
  anchor: CrossPoint
  focus: CrossPoint
}

/** 按视觉顺序比较两个端点（上屏恒在下屏之前；屏内按行、列）。 */
export function compareCrossPoints(a: CrossPoint, b: CrossPoint): number {
  const pa = a.pane === 'top' ? 0 : 1
  const pb = b.pane === 'top' ? 0 : 1
  if (pa !== pb) return pa - pb
  if (a.row !== b.row) return a.row - b.row
  return a.col - b.col
}

/** 是否跨了两半屏（仅选中单屏内时为 false）。 */
export function crossSpansPanes(selection: CrossSelection | null): boolean {
  if (!selection?.anchor || !selection?.focus) return false
  return selection.anchor.pane !== selection.focus.pane
}

/** 归一化：起点在前（视觉序）、终点在后。 */
export function normalizeCrossSelection(selection: CrossSelection): {
  start: CrossPoint
  end: CrossPoint
} {
  if (compareCrossPoints(selection.anchor, selection.focus) <= 0) {
    return { start: { ...selection.anchor }, end: { ...selection.focus } }
  }
  return { start: { ...selection.focus }, end: { ...selection.anchor } }
}

function clampInt(value: number, min: number, max: number): number {
  const n = Math.floor(Number(value) || 0)
  return Math.max(min, Math.min(max, n))
}

/**
 * 跨屏选区 → 上半屏消息行选区（`PaneSelection`）。
 *
 * · 起点在上屏：保留起点格；终点在下屏时扩到上屏最后一行末尾。
 * · 起点在下屏（纯下屏选区）→ null。
 */
export function topSelectionForCross(
  selection: CrossSelection,
  topRowCount: number,
  cols: number,
): PaneSelection | null {
  const rows = Math.max(0, Math.floor(Number(topRowCount) || 0))
  const totalCols = Math.max(0, Math.floor(Number(cols) || 0))
  if (rows <= 0 || totalCols <= 0) return null
  const { start, end } = normalizeCrossSelection(selection)
  if (start.pane !== 'top') return null
  const startRow = clampInt(start.row, 0, rows - 1)
  const startCol = clampInt(start.col, 0, totalCols - 1)
  const endsTop = end.pane === 'top'
  const endRow = endsTop ? clampInt(end.row, 0, rows - 1) : rows - 1
  const endCol = endsTop ? clampInt(end.col, 0, totalCols - 1) : totalCols - 1
  return {
    anchor: { row: startRow, col: startCol },
    focus: { row: endRow, col: endCol },
  }
}

/**
 * 跨屏选区 → 下半屏局部格范围（闭区间端点；`start` 为左上，`end` 为右下）。
 *
 * · 跨屏时从下屏首行首列 (0,0) 到终点格；
 * · 纯下屏选区时保留起止格；
 * · 不涉及下屏 → null。
 */
export function bottomSelectionForCross(
  selection: CrossSelection,
  bottomRowCount: number,
  cols: number,
): { start: { row: number; col: number }; end: { row: number; col: number } } | null {
  const rows = Math.max(0, Math.floor(Number(bottomRowCount) || 0))
  const totalCols = Math.max(0, Math.floor(Number(cols) || 0))
  if (rows <= 0 || totalCols <= 0) return null
  const { start, end } = normalizeCrossSelection(selection)
  if (end.pane !== 'bottom') return null
  const endRow = clampInt(end.row, 0, rows - 1)
  const endCol = clampInt(end.col, 0, totalCols - 1)
  if (start.pane === 'bottom') {
    const startRow = clampInt(start.row, 0, rows - 1)
    const startCol = clampInt(start.col, 0, totalCols - 1)
    return {
      start: { row: Math.min(startRow, endRow), col: startRow < endRow ? 0 : Math.min(startCol, endCol) },
      end: { row: endRow, col: endRow > startRow ? totalCols - 1 : endCol },
    }
  }
  return { start: { row: 0, col: 0 }, end: { row: endRow, col: endCol } }
}

/** 把上、下两段纯文本按行连接（空段不产生多余空行）。 */
export function joinSelectionText(topText: string, bottomText: string): string {
  const parts: string[] = []
  const top = String(topText ?? '')
  const bottom = String(bottomText ?? '')
  if (top.length > 0) parts.push(top)
  if (bottom.length > 0) parts.push(bottom)
  return parts.join('\n')
}
