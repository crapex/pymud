// 触发器标记（M5 S5.4）—— 「哪些引擎行要画标记」的判定。
//
// **为什么要有这一层**：触发器命中是**消息级**的事（后端判定「这条消息被触发
// 了」，随 `session_text` 的 `triggered` 字段下发），而引擎的视口是**行级**的
// → 中间要有一层「消息 → 行」的换算。
//
// **坐标三件套**
//
//   · **视口行** —— 引擎渲染状态的行号空间（0 = 视口顶行）；
//   · **活动区行** —— 光标那块屏的行号（视口上滚时，视口行 = 活动区行 + 深度）；
//   · **客户端行** —— 消息级行来源（`source/messageList.ts`）里的物理行号。
//
// **换算的锚点**：**客户端最后一行内容**在活动区里的行号（`contentLastActiveRow`）
// —— 由**引擎光标行**推出（末尾有空行时要减一；与 S5.3 的复制是同一套口径，
// 见 `view/copySelection.ts` 的锚定公式）。
//
// ```
// 某消息首行的活动区行 = contentLastActiveRow − (从该消息首行到内容末行的行数)
// 视口行 = 活动区行 + depth
// ```
//
// ⚠️ **为什么倒着数**：要算「某消息首行到内容末行的行数」，就得知道**后面**
//   每条消息占几行 → 从**最后一条消息往回**数最省（只数视口覆盖得到的那几条）。
//   往前数要遍历**全部**缓存（实测 5000 条消息全量排版 = 17ms → 每来一条新
//   消息就重排一遍 = 「一行行跳出来」）。
//
// **标记不占文本列**：标记是**渲染层的装饰**（画在行的最后一格上），
// 不写进引擎的文本 → 行的列宽不变（复制 / 搜索 / 选区的口径都不受影响）。
//
// **两个行号空间**（D18）：
//   · **下半屏（实时视口）** —— 引擎的视口行号（`viewportTriggerMarks`）；
//   · **上半屏（分屏的历史窗）** —— 消息级行号空间的**局部行号**
//     （`paneTriggerMarks`；标记带 `viewport` 标出归属）→
//     渲染器按 `viewport` 分派，两套空间**不混用**。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

import { stripTrailingBreak } from '../source/messageList.ts'
import { layoutRows, type LayoutOptions } from '../source/rowsource.ts'

/** 触发器快照（归一化后的形状；见 `utils/triggerMarks.js`）。 */
export interface TriggerInfo {
  id: string
  group: string
  patterns: string
  wildcards: (string | null)[]
}

/** 一行上的标记（渲染层的装饰）。 */
export interface RowMark {
  /** 引擎的视口行号（渲染状态的行号空间）。 */
  row: number
  /** 标记所在的列。 */
  column: number
  /** 触发的触发器 id（悬停提示用）。 */
  triggerIds: string[]
  /**
   * 触发的触发器**明细**（悬停提示用；与 `triggerIds` 同序、同长度）。
   *
   * ⚠️ **为什么要带明细而不只是 id**（D16）：提示框要显示「组 / 模式 / 通配」
   *   → 只有 id 的话，组件还得反查是哪条消息触发的（那要重走一遍「消息 → 行」
   *   的换算）→ 明细随标记一起带过来，组件直接渲染。
   */
  triggers?: TriggerInfo[]
  /**
   * 该标记属于哪个**视口**（D18）。
   *
   * ⚠️ **缺省 = 引擎的行号空间**（连续模式的单视口 / 分屏的下半屏）；
   *   **上半屏**是**消息级行号空间**（局部行号）→ 必须靠这个字段区分，
   *   否则渲染器会把上半屏的标记画到下半屏的**同号行**上（肉眼可见的错位）。
   */
  viewport?: string
}

/**
 * 标记所在的列 —— **最后一列**。
 *
 * ⚠️ 口径沿用实时终端既有行为：标记浮在行的最右端，不挤占正文的列。
 */
export function markColumn(cols: number): number {
  const count = Number.isFinite(cols) ? Math.floor(cols) : 0
  return Math.max(0, count - 1)
}

/** 视口标记的判定入参。 */
export interface ViewportMarkParams {
  /** 会话的全部消息（原文；与 `triggered` 同下标）。 */
  lines: readonly string[]
  /**
   * 第 `index` 条消息的触发信息（空 = 未触发）。
   *
   * ⚠️ **按需查询**（不是数组）：一次视口判定只看**视口覆盖到的那几条**消息
   *   → 按下标现查，避免每帧为整个缓存（可达 5000 条）分配一个数组。
   */
  triggeredAt: (index: number) => readonly TriggerInfo[]
  /** 排版参数（列数 / 宽度裁决 / 制表位）。 */
  options: LayoutOptions
  /** 宽度替换（1:1 码位替换；与写入引擎同一层）。 */
  replace: (text: string) => string
  /** 内容最后一行在**活动区**里的行号（= 光标行 − 末尾换行）。 */
  contentLastActiveRow: number
  /** 视口深度（用户上滚了多少行；0 = 贴底）。 */
  depth: number
  /** 视口行数。 */
  rows: number
  /** 标记所在的列。 */
  column: number
}

/**
 * 视口里的触发器标记。
 *
 * **标记落在消息的首行**：一条消息可能占多行（折行），标记跟着**第一条**走
 * （与 v1「标记绑定在行上」的口径一致：标记标的是「这条消息被触发了」）。
 */
export function viewportTriggerMarks(params: ViewportMarkParams): RowMark[] {
  const {
    lines,
    triggeredAt,
    options,
    replace,
    contentLastActiveRow,
    depth,
    rows,
    column,
  } = params
  if (!Array.isArray(lines) || lines.length === 0) return []
  if (typeof triggeredAt !== 'function') return []
  const viewportRows = Number.isFinite(rows) ? Math.max(0, Math.floor(rows)) : 0
  if (viewportRows <= 0) return []
  const scrolled = Number.isFinite(depth) && depth > 0 ? Math.floor(depth) : 0
  const anchor = Number.isFinite(contentLastActiveRow) ? contentLastActiveRow : 0
  // 视口覆盖的客户端行数 = 视口行数 + 上滚深度（上滚时看到的是更早的内容）。
  const needed = viewportRows + scrolled
  const marks: RowMark[] = []
  // 从最后一条消息**往回**数：累计行数够 `needed` 就停（更早的看不见）。
  let total = 0
  for (let index = lines.length - 1; index >= 0; index -= 1) {
    const text = stripTrailingBreak(replace(String(lines[index] ?? '')))
    const count = layoutRows(text, options).length
    total += count
    // 该消息首行的活动区行 = 内容末行 − (从它到内容末行的行数)
    const activeRow = anchor - (total - 1)
    const viewportRow = activeRow + scrolled
    const hits = triggeredAt(index)
    if (
      Array.isArray(hits) &&
      hits.length > 0 &&
      viewportRow >= 0 &&
      viewportRow < viewportRows
    ) {
      // 明细归一（服务端下发的快照可能被畸形值污染 → 提示框里不能出现 undefined）。
      const details = normalizeTriggerDetails(hits)
      const ids = details.map((item) => item.id)
      marks.push({ row: viewportRow, column, triggerIds: ids, triggers: details })
    }
    if (total >= needed) break
  }
  // 倒着数出来的 → 行号降序；交给渲染层前排成升序（同一行只画一次）。
  marks.sort((a, b) => a.row - b.row)
  return marks
}

/** 上半屏（消息级行来源）的标记判定入参。 */
export interface PaneMarkParams {
  /** 消息单元（**客户端行号空间**；`index` = 消息序号）。 */
  messages: readonly { index: number; rowRange: { start: number; end: number } }[]
  /** 窗口的行区间（**客户端行号空间**；`windowByRows` 的产物）。 */
  window: { start: number; end: number }
  /** 第 `index` 条消息的触发信息（空 = 未触发）。 */
  triggeredAt: (index: number) => readonly TriggerInfo[]
  /** 标记所在的列。 */
  column: number
  /** 所属视口 id（渲染层按它分派；缺省 = 引擎的行号空间）。 */
  viewport?: string
}

/**
 * 上半屏（分屏的历史窗）的触发器标记（D18）。
 *
 * ⚠️ **行号空间不同**：上半屏的行来自**消息缓存**（客户端行号空间）→ 它的
 *   局部行号 = 客户端行号 − 窗口起点 → 与引擎视口的行号**不是一套** →
 *   标记必须带着 `viewport` 标出「我属于上半屏」，渲染器才知道画到哪一块。
 *
 * **标记落在消息的首行**（与下半屏同一条口径：一条消息可能折成多行，
 * 标记标的是「这条消息被触发了」）。
 */
export function paneTriggerMarks(params: PaneMarkParams): RowMark[] {
  const { messages, window, triggeredAt, column, viewport } = params
  if (!Array.isArray(messages) || messages.length === 0) return []
  if (typeof triggeredAt !== 'function') return []
  const start = Number.isFinite(window?.start) ? Math.floor(window.start) : 0
  const end = Number.isFinite(window?.end) ? Math.floor(window.end) : 0
  if (end <= start) return []
  const marks: RowMark[] = []
  for (const unit of messages) {
    const first = unit?.rowRange?.start
    if (!Number.isFinite(first)) continue
    // 局部行号 = 客户端行号 − 窗口起点（**两套行号空间的换算**）。
    const row = Math.floor(first) - start
    if (row < 0 || row >= end - start) continue
    const hits = triggeredAt(unit.index)
    if (!Array.isArray(hits) || hits.length === 0) continue
    // 明细归一（与下半屏同一条口径）。
    const details = normalizeTriggerDetails(hits)
    if (!details.length) continue
    const mark: RowMark = {
      row,
      column,
      triggerIds: details.map((item) => item.id),
      triggers: details,
    }
    // ⚠️ **视口归属**：上半屏的标记必须标出「我属于哪个视口」→ 渲染器才知道
    //   画到上半屏，而不是引擎那侧的同号行。
    if (viewport !== undefined) mark.viewport = viewport
    marks.push(mark)
  }
  marks.sort((a, b) => a.row - b.row)
  return marks
}

/** 回放页的标记判定入参（D31）。 */
export interface ReplayMarkParams {
  /** 消息单元（**客户端行号空间**；`index` = 消息序号）。 */
  messages: readonly { index: number; rowRange: { start: number; end: number } }[]
  /** 第 `index` 条消息的触发信息（空 = 未触发）。 */
  triggeredAt: (index: number) => readonly TriggerInfo[]
  /** 引擎视口的起始行（= `viewportInfo().offset`）。 */
  offset: number
  /** 视口行数。 */
  rows: number
  /** 标记所在的列（= 最后一列）。 */
  column: number
}

/**
 * 触发器快照的**明细归一**（三条标记路径共用一份）。
 *
 * ⚠️ 服务端下发的快照可能被畸形值污染 → 提示框里不能出现 undefined / 非法类型。
 *
 * @param hits 引擎 / 服务端给的原始快照
 */
function normalizeTriggerDetails(hits: readonly TriggerInfo[]): TriggerInfo[] {
  if (!Array.isArray(hits)) return []
  return hits
    .map((item: TriggerInfo) => ({
      id: String(item?.id ?? ''),
      group: String(item?.group ?? ''),
      patterns: String(item?.patterns ?? ''),
      wildcards: Array.isArray(item?.wildcards)
        ? item.wildcards.map((value: string | null) => (value === null ? null : String(value)))
        : [],
    }))
    .filter((item) => item.id !== '')
}

/**
 * 回放页的触发器标记（D31）。
 *
 * **口径与实时终端完全同源**：
 *   · 标记是**渲染层的装饰**（不写进文本）→ 行首不再留「标记槽」；
 *   · 落在**最后一列**（`markColumn(cols)`）→ 与实时终端同一个位置；
 *   · 落在**消息的首行**（一条消息可能折成多行，标记标的是「这条消息被触发了」）。
 *
 * **行号空间**：回放的内容**整段**写进引擎 → 客户端行号 **就是** 引擎的绝对行号
 * → 视口行号 = 绝对行号 − 视口偏移（`viewportInfo().offset`）。
 */
export function replayTriggerMarks(params: ReplayMarkParams): RowMark[] {
  const { messages, triggeredAt, offset, rows, column } = params
  if (!Array.isArray(messages) || messages.length === 0) return []
  if (typeof triggeredAt !== 'function') return []
  const viewportRows = Number.isFinite(rows) ? Math.max(0, Math.floor(rows)) : 0
  if (viewportRows <= 0) return []
  const scrolled = Number.isFinite(offset) && offset > 0 ? Math.floor(offset) : 0
  const marks: RowMark[] = []
  for (const unit of messages) {
    const first = unit?.rowRange?.start
    if (!Number.isFinite(first)) continue
    // 消息首行 → 视口行号（两套行号空间的换算）。
    const row = Math.floor(first) - scrolled
    if (row < 0 || row >= viewportRows) continue
    const hits = triggeredAt(unit.index)
    if (!Array.isArray(hits) || hits.length === 0) continue
    const details = normalizeTriggerDetails(hits)
    if (!details.length) continue
    marks.push({ row, column, triggerIds: details.map((item) => item.id), triggers: details })
  }
  marks.sort((a, b) => a.row - b.row)
  return marks
}
