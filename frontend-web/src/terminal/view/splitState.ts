// 分屏状态机（专文 §4.3 的状态迁移表 + §5.3 的锚点模型）。
//
// §4.3 的迁移表（**逐条**实现）：
//
//   | 事件 | 动作 |
//   |---|---|
//   | collapsed 态滚轮向上 | 计算初始锚点 → 视口回到底部 → 进入 expanded |
//   | expanded 态滚轮向上 | 锚点前移一条消息（更早）；已到最早一条则不动 |
//   | expanded 态滚轮向下 | 锚点后移一条消息；**锚点回到初始锚点时合并回 collapsed** |
//   | collapsed 态滚轮向下 | 交还引擎原生处理（此时已在底部，向下无操作） |
//   | 合并后继续向下 | 交还引擎原生处理 |
//
// §5.3 的锚点模型：
//
//   > **锚点 = 客户端缓存中的消息下标**，**不使用 marker 作为长期锚点**
//   > 下标是会移动的（缓存超上限后从头部裁剪）→ 实现上一律用**绝对序号**
//   > （写入时的「下标 + 已丢弃数」）作为不变量，渲染时才换算回当前下标。
//
// 方案 A（2026-12-26）：滚动单位从「一条消息」改为**终端物理行**。
// 锚点用 `(anchorIndex, anchorOffset)` 表达：
//   anchorIndex  —— seam 所在的消息下标（缓存下标空间）；
//   anchorOffset —— 在该消息内**包含的物理行数**（1..消息行数）；
//   baseIndex/baseOffset —— 分裂瞬间的 seam（合并阈值）；
//   delta > 0    —— 向上（更早，seam 行号减小），delta < 0 —— 向下（更晚）。
// 同时保留旧的「消息下标」数值入口：`enterSplit(n)` / `moveAnchor(..., total)`
// 在单行消息测试与简单调用里等价于一条消息一行（offset=1）。
//
// 本模块是**纯函数**：不碰 store、不碰引擎、不碰 DOM —— 组件层只负责接线。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

import type { RowAnchor } from '../source/messageList.ts'

/** 分屏状态。 */
export interface SplitState {
  /** 是否展开（分屏中）。 */
  expanded: boolean
  /** 锚点所在消息下标（**缓存下标空间**；绝对序号见 {@link toAbsSplitState}）。 */
  anchorIndex: number
  /** 锚点在消息内的**行偏移**（从消息首行起包含的行数，1..消息行数）。 */
  anchorOffset: number
  /** 合并阈值：分裂瞬间的锚点消息下标。 */
  baseIndex: number
  /** 合并阈值在消息内的行偏移。 */
  baseOffset: number
}

/** 分屏状态的**绝对序号**快照（跨会话切换 / 裁剪后恢复用）。 */
export interface AbsSplitSnapshot {
  expanded: boolean
  /** 锚点的绝对序号（缓存下标 + 已丢弃数）。 */
  anchorAbs: number
  /** 合并阈值的绝对序号。 */
  baseAbs: number
  /** 锚点在消息内的行偏移（旧快照缺省按 1 处理）。 */
  anchorOffset?: number
  /** 合并阈值在消息内的行偏移。 */
  baseOffset?: number
}

/** 初始（未展开）状态。 */
export function createSplitState(): SplitState {
  return { expanded: false, anchorIndex: -1, anchorOffset: 0, baseIndex: -1, baseOffset: 0 }
}

/** 行锚点几何：把 (消息下标, 消息内偏移) 与全局 seam 行号互转。 */
export interface AnchorGeometry {
  readonly rowCount: number
  rowOfAnchor(anchor: RowAnchor): number
  anchorAtRow(row: number): RowAnchor
}

/**
 * 单行消息的兼容几何（测试 / 未注入真实行来源时的兜底）：一条消息占一行。
 *
 * @param totalMessages 消息条数（也等于总行数）
 */
export function unitRowGeometry(totalMessages: number): AnchorGeometry {
  const total = Number.isFinite(totalMessages) ? Math.max(0, Math.floor(totalMessages)) : 0
  return {
    get rowCount(): number {
      return total
    },
    rowOfAnchor(anchor: RowAnchor): number {
      if (!anchor || !Number.isFinite(anchor.index) || anchor.index < 0 || total <= 0) return 0
      const index = Math.max(0, Math.min(total - 1, Math.floor(anchor.index)))
      const offset = Number.isFinite(anchor.offset) ? anchor.offset : 1
      return Math.min(total, index + (offset > 0 ? 1 : 0))
    },
    anchorAtRow(row: number): RowAnchor {
      const r = Math.max(0, Math.min(total, Math.floor(Number(row) || 0)))
      if (r <= 0 || total <= 0) return { index: -1, offset: 0 }
      return { index: Math.min(total - 1, r - 1), offset: 1 }
    },
  }
}

function normalizeAnchor(initial: number | RowAnchor): RowAnchor {
  if (typeof initial === 'number') {
    const n = Number.isFinite(initial) ? Math.floor(initial) : -1
    return { index: n, offset: n >= 0 ? 1 : 0 }
  }
  const index = Number.isFinite(initial?.index) ? Math.floor(initial.index) : -1
  if (index < 0) return { index: -1, offset: 0 }
  const rawOffset = Number(initial?.offset)
  const offset = Number.isFinite(rawOffset) && rawOffset > 0 ? Math.floor(rawOffset) : 1
  return { index, offset }
}

/**
 * 进入分屏：锚点与合并阈值同时钉在初始位置。
 *
 * @param initial 初始行锚点（`{index, offset}`）；数字为单行消息兼容写法（消息下标）
 */
export function enterSplit(initial: number | RowAnchor): SplitState {
  const anchor = normalizeAnchor(initial)
  return {
    expanded: true,
    anchorIndex: anchor.index,
    anchorOffset: anchor.offset,
    baseIndex: anchor.index,
    baseOffset: anchor.offset,
  }
}

/** 分屏锚点策略（terminal.split_anchor_policy）。 */
export type SplitAnchorPolicy = 'seam' | 'bottom'

/** {@link moveAnchor} 的可选参数。 */
export interface MoveAnchorOptions {
  /** 上滚下限 seam 行（行级，A 方案；缺省 1）。超出当前基准时按基准夹取。 */
  minRow?: number
  /** 旧消息级下限锚点（消息下标；兼容旧调用，按该消息末尾换算成行）。 */
  minAnchor?: number
  /** 锚点策略：seam（默认）/ bottom。 */
  policy?: SplitAnchorPolicy
  /** 行锚点几何；未提供且第三参为数字时用单行消息兼容几何。 */
  geometry?: AnchorGeometry
}

/**
 * 推进锚点。
 *
 * @param state 当前状态
 * @param delta > 0 向上（更早），< 0 向下（更晚）；单位 = **物理行**
 * @param geometryOrTotal 真实行来源几何（`AnchorGeometry`）；数字为单行消息兼容写法（消息条数）
 * @param options 下限（`minRow` 行级 / `minAnchor` 兼容旧消息下标）/ 锚点策略
 * @returns 新状态；合并时返回**全新对象**（调用方用引用比较即可发现归零）
 */
export function moveAnchor(
  state: SplitState,
  delta: number,
  geometryOrTotal: AnchorGeometry | number,
  options: MoveAnchorOptions = {},
): SplitState {
  if (!state || !state.expanded) return state
  const geometry =
    typeof geometryOrTotal === 'number'
      ? unitRowGeometry(geometryOrTotal)
      : geometryOrTotal
  if (!geometry || !(geometry.rowCount > 0)) return createSplitState()
  const step = Number.isFinite(delta) ? delta : 0
  const policy: SplitAnchorPolicy = options?.policy === 'bottom' ? 'bottom' : 'seam'

  const anchorRow = geometry.rowOfAnchor({
    index: state.anchorIndex,
    offset: state.anchorOffset,
  })
  const baseRow = geometry.rowOfAnchor({
    index: state.baseIndex,
    offset: state.baseOffset,
  })
  // 初始 seam 就在第 0 行 → 上方没有历史，分屏没有意义 → 不分裂
  if (baseRow <= 0) return createSplitState()

  let minRow = 1
  const rawMinRow = Number(options?.minRow)
  if (Number.isFinite(rawMinRow)) {
    minRow = Math.max(0, Math.floor(rawMinRow))
  } else {
    const rawMinAnchor = Number(options?.minAnchor)
    if (Number.isFinite(rawMinAnchor)) {
      // 旧口径：minAnchor = 消息下标下限，对应「该消息末尾」的 seam 行
      minRow = Math.max(
        0,
        Math.floor(
          geometry.rowOfAnchor({
            index: Math.floor(rawMinAnchor),
            offset: Number.MAX_SAFE_INTEGER,
          }),
        ),
      )
    }
  }
  if (geometry.rowCount > 0) minRow = Math.max(1, minRow)

  // 锚点「后移」= seam 行号变大 = 更晚；step > 0 向上（更早）= seam 变小
  const next = anchorRow - step
  if (policy === 'bottom') {
    // 已在底部再向下翻 → 取消分屏（等价于接缝策略的回接缝合并）
    if (step < 0 && anchorRow >= baseRow) return createSplitState()
    // 越过基准：先夹到底部锚点并保持展开，下一次下翻才取消
    if (next >= baseRow) {
      return { ...state, anchorIndex: state.baseIndex, anchorOffset: state.baseOffset }
    }
    const lower = Math.max(0, Math.min(baseRow, minRow))
    const clamped = Math.max(lower, Math.min(baseRow, next))
    const anchor = geometry.anchorAtRow(clamped)
    return { ...state, anchorIndex: anchor.index, anchorOffset: anchor.offset }
  }
  // seam：回到（或越过）初始 seam → 合并回 collapsed
  if (next >= baseRow) return createSplitState()
  // 上滚下限：顶部回到第 1 行（窗口填满容量）→ 下限不越过当前基准
  const lower = Math.max(0, Math.min(baseRow, minRow))
  const clamped = Math.max(lower, Math.min(baseRow, next))
  const anchor = geometry.anchorAtRow(clamped)
  return { ...state, anchorIndex: anchor.index, anchorOffset: anchor.offset }
}

/**
 * 客户端缓存从头部裁掉 n 条后平移锚点。
 *
 * 同一条消息的下标要减 n，否则锚点会随新消息往前滑（专文 §5.3）。
 * 分裂瞬间的锚点（baseIndex）已被裁掉 → 这段历史不存在了 → 分屏失效收起。
 */
export function shiftSplit(state: SplitState, dropped: number): SplitState {
  if (!state || !state.expanded) return state
  if (!Number.isFinite(dropped) || dropped <= 0) return state
  const baseIndex = state.baseIndex - dropped
  if (baseIndex < 0) return createSplitState()
  // 消息下标平移，消息内行偏移保持不变（偏移只与该消息自身内容有关）
  return {
    ...state,
    anchorIndex: Math.max(0, state.anchorIndex - dropped),
    anchorOffset: state.anchorOffset,
    baseIndex,
    baseOffset: state.baseOffset,
  }
}

/**
 * 转成绝对序号快照（缓存下标 + 已丢弃数）。
 *
 * 绝对下标**不随**缓存裁剪变化 → 跨会话切换 / 裁剪后恢复都靠它。
 */
export function toAbsSplitState(state: SplitState, dropped = 0): AbsSplitSnapshot {
  if (!state?.expanded) return { expanded: false, anchorAbs: -1, baseAbs: -1 }
  const d = Number.isFinite(dropped) && dropped > 0 ? dropped : 0
  return {
    expanded: true,
    anchorAbs: state.anchorIndex + d,
    baseAbs: state.baseIndex + d,
    anchorOffset: state.anchorOffset,
    baseOffset: state.baseOffset,
  }
}

/**
 * 从绝对序号快照恢复当前缓存下标。
 *
 * 分裂起点或锚点已被裁掉 → 收起（退而贴底）。
 */
export function fromAbsSplitState(
  snapshot: AbsSplitSnapshot,
  dropped = 0,
): SplitState {
  if (!snapshot?.expanded) return createSplitState()
  const d = Number.isFinite(dropped) && dropped > 0 ? dropped : 0
  const anchorIndex = snapshot.anchorAbs - d
  const baseIndex = snapshot.baseAbs - d
  if (!Number.isFinite(anchorIndex) || !Number.isFinite(baseIndex)) return createSplitState()
  if (baseIndex < 0 || anchorIndex < 0 || anchorIndex > baseIndex) return createSplitState()
  const anchorOffset =
    Number.isFinite(snapshot.anchorOffset) && Number(snapshot.anchorOffset) > 0
      ? Math.floor(Number(snapshot.anchorOffset))
      : 1
  const baseOffset =
    Number.isFinite(snapshot.baseOffset) && Number(snapshot.baseOffset) > 0
      ? Math.floor(Number(snapshot.baseOffset))
      : 1
  if (anchorIndex === baseIndex && anchorOffset > baseOffset) return createSplitState()
  return { expanded: true, anchorIndex, anchorOffset, baseIndex, baseOffset }
}

/**
 * 定位初始锚点：视口顶行落在哪一条消息上。
 *
 * @param rows      每条消息的**起始行号**（升序；-1 = 已被回收）
 * @param viewportY 视口顶行的行号
 * @returns 消息下标；没有存活条目 → -1
 *
 * 规则：取「起始行 ≤ 视口顶行」的最后一条（视口顶落在这条消息内部）；
 * 视口顶早于所有存活条目 → 取第一条存活的；全无存活 → -1。
 */
export function anchorIndexFromRows(rows: number[], viewportY: number): number {
  if (!Array.isArray(rows) || !rows.length) return -1
  let best = -1
  let firstAlive = -1
  for (let i = 0; i < rows.length; i += 1) {
    const row = rows[i]
    if (typeof row !== 'number' || row < 0) continue
    if (firstAlive < 0) firstAlive = i
    if (row <= viewportY) best = i
    else break // rows 升序：后面都在视口顶之下
  }
  return best >= 0 ? best : firstAlive
}
