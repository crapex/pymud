// 搜索跳转（M5 S5.6-b）—— 客户端行号 → 引擎的**绝对行号**。
//
// **坐标三件套**（与 S5.3 的复制是同一套口径，见 `view/copySelection.ts`）：
//
//   · **客户端行** —— 消息级行来源（`messageList.ts`）里的物理行号（0 起）；
//   · **活动区行** —— 引擎活动区（光标那块屏）里的行号（0 起）；
//   · **绝对行** —— 引擎可滚动区（滚动缓冲 + 活动区）里的行号（0 起）。
//
// **换算公式**（M4 真 WASM 探针推导）：
//
//   ```
//   offset              = clientRows - 1 - contentLastActiveRow
//   绝对行(clientRow)   = (engineTotal - engineRows) + (clientRow - offset)
//   ```
//
//   · `offset` 就是 `copySelection.ts` 的**锚定公式**（活动区第 0 行 ↔ 客户端行号）；
//   · `engineTotal - engineRows` = 可滚动区里**滚动缓冲**的行数 —— 活动区永远
//     占最后 `engineRows` 行（官方 `terminal.h` 的 `GhosttyTerminalScrollbar.total`
//     语义：可滚动区总行数）。
//
// **实测锚点**（M4 真 WASM 探针：写 100 段「L{i}\r\n」到 24 行视口）：
//   total = 101（内容 100 + 末尾空行 1）、offset = 77、len = 24
//   → 客户端行 c ↔ 绝对行 c（**逐行相等**）✓
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

import { activeAreaOffset } from './copySelection.ts'

/** 消息单元（只要行区间，够用就行）。 */
export interface MessageRowUnit {
  /** 消息下标（会话内）。 */
  index: number
  /** 该消息占的物理行区间（闭开）—— 客户端行号。 */
  rowRange: { start: number; end: number }
}

/** 「客户端行 → 引擎绝对行」的换算参数。 */
export interface GotoRowParams {
  /** 目标所在行的**客户端行号**。 */
  clientRow: number
  /** 客户端总行数（消息级行来源的行数）。 */
  clientRows: number
  /** 引擎光标所在的**活动区行号**。 */
  cursorRow: number
  /** 内容是否以换行结尾（光标停在末尾那个空行上）。 */
  endsWithBreak: boolean
  /** 引擎可滚动区的总行数（`scrollbar.total`）。 */
  engineTotal: number
  /** 引擎活动区的行数（= 屏幕行数）。 */
  engineRows: number
}

/**
 * 客户端行号 → 引擎的**绝对行号**（`GHOSTTY_TERMINAL_SCROLL_VIEWPORT_ROW` 的行号空间）。
 *
 * @returns 绝对行号；**钳到 0**（目标已被滚动缓冲裁掉 → 只能滚到最顶）。
 */
export function gotoAbsoluteRow(params: GotoRowParams): number {
  const { clientRow, clientRows, cursorRow, endsWithBreak, engineTotal, engineRows } = params
  if (!Number.isFinite(clientRow) || clientRow < 0) return 0
  if (!Number.isFinite(clientRows) || clientRows <= 0) return 0
  if (!Number.isFinite(engineRows) || engineRows <= 0) return 0
  // 活动区第 0 行 ↔ 客户端行号（锚定公式 —— 与 S5.3 的复制同一套口径）。
  const offset = activeAreaOffset({ clientRows, cursorRow, endsWithBreak })
  // 可滚动区里**滚动缓冲**的行数：活动区永远占最后 engineRows 行
  // （官方 terminal.h：scrollbar.total = 可滚动区总行数）。
  const total = Number.isFinite(engineTotal) ? engineTotal : 0
  const scrollbackRows = Math.max(0, total - engineRows)
  // 负数 = 目标已被滚动缓冲裁掉（引擎里没有它了）→ 钳到最顶。
  return Math.max(0, scrollbackRows + (clientRow - offset))
}

/**
 * 消息下标 → 该消息首行的**客户端行号**。
 *
 * @returns 客户端行号；找不到该消息时返回 -1。
 */
export function clientRowOfMessage(
  units: readonly MessageRowUnit[],
  messageIndex: number,
): number {
  if (!Array.isArray(units)) return -1
  const index = Number(messageIndex)
  if (!Number.isFinite(index)) return -1
  for (const unit of units) {
    if (!unit || unit.index !== index) continue
    const start = Number(unit.rowRange?.start)
    if (!Number.isFinite(start) || start < 0) return -1
    return Math.floor(start)
  }
  return -1
}
