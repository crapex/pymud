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
// 术语：
//   anchorIndex —— 上半屏最底部那条消息在客户端缓存里的下标；
//   baseIndex   —— 分裂瞬间的锚点（合并阈值），向下回到它就合并回单屏；
//   delta > 0   —— 向上（更早），delta < 0 —— 向下（更晚）。
//
// 本模块是**纯函数**：不碰 store、不碰引擎、不碰 DOM —— 组件层只负责接线。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

/** 分屏状态。 */
export interface SplitState {
  /** 是否展开（分屏中）。 */
  expanded: boolean
  /** 锚点消息下标（**缓存下标空间**；绝对序号见 {@link toAbsSplitState}）。 */
  anchorIndex: number
  /** 合并阈值 = 分裂瞬间的锚点。 */
  baseIndex: number
}

/** 分屏状态的**绝对序号**快照（跨会话切换 / 裁剪后恢复用）。 */
export interface AbsSplitSnapshot {
  expanded: boolean
  /** 锚点的绝对序号（缓存下标 + 已丢弃数）。 */
  anchorAbs: number
  /** 合并阈值的绝对序号。 */
  baseAbs: number
}

/** 初始（未展开）状态。 */
export function createSplitState(): SplitState {
  return { expanded: false, anchorIndex: -1, baseIndex: -1 }
}

/**
 * 进入分屏：锚点与合并阈值同时钉在初始位置。
 *
 * @param initialIndex 初始锚点（视口顶行所在的那条消息）
 */
export function enterSplit(initialIndex: number): SplitState {
  return { expanded: true, anchorIndex: initialIndex, baseIndex: initialIndex }
}

/** 分屏锚点策略（terminal.split_anchor_policy）。 */
export type SplitAnchorPolicy = 'seam' | 'bottom'

/** {@link moveAnchor} 的可选参数。 */
export interface MoveAnchorOptions {
  /** 上滚下限锚点（A 方案；缺省 0）。超出当前基准时按基准夹取。 */
  minAnchor?: number
  /** 锚点策略：seam（默认）/ bottom。 */
  policy?: SplitAnchorPolicy
}

/**
 * 推进锚点。
 *
 * @param state 当前状态
 * @param delta > 0 向上（更早），< 0 向下（更晚）；单位 = **一条消息**
 * @param total 客户端缓存里的消息条数
 * @param options 下限锚点 / 锚点策略
 * @returns 新状态；合并时返回**全新对象**（调用方用引用比较即可发现归零）
 */
export function moveAnchor(
  state: SplitState,
  delta: number,
  total: number,
  options: MoveAnchorOptions = {},
): SplitState {
  if (!state || !state.expanded) return state
  if (!Number.isFinite(total) || total <= 0) return createSplitState()
  // 初始锚点已在最顶 = 视口上方没有历史，分屏没有意义 → 不分裂
  if (state.baseIndex <= 0) return createSplitState()
  const step = Number.isFinite(delta) ? delta : 0
  const policy: SplitAnchorPolicy = options?.policy === 'bottom' ? 'bottom' : 'seam'
  const rawMin = Number(options?.minAnchor)
  const minAnchor = Number.isFinite(rawMin) ? Math.max(0, Math.floor(rawMin)) : 0
  // 锚点「后移」= 下标变大 = 更晚
  const next = state.anchorIndex - step
  if (policy === 'bottom') {
    // 已在底部再向下翻 → 取消分屏（等价于接缝策略的回接缝合并）
    if (step < 0 && state.anchorIndex >= state.baseIndex) return createSplitState()
    // 越过基准：先夹到底部锚点并保持展开，下一次下翻才取消
    if (next >= state.baseIndex) return { ...state, anchorIndex: state.baseIndex }
    const lower = Math.max(0, Math.min(state.baseIndex, minAnchor))
    const clamped = Math.max(lower, Math.min(state.baseIndex, next))
    return { ...state, anchorIndex: clamped }
  }
  // seam：回到（或越过）初始锚点 → 合并回 collapsed
  if (next >= state.baseIndex) return createSplitState()
  // 上滚下限：A 方案（整消息窗口顶部回到第 1 行）；下限不越过当前基准
  const lower = Math.max(0, Math.min(state.baseIndex, minAnchor))
  const clamped = Math.max(lower, Math.min(total - 1, next))
  // 下限高于当前接缝锚点时夹回接缝本身（仍保持展开，不误触发合并）
  return { ...state, anchorIndex: clamped }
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
  return { ...state, anchorIndex: Math.max(0, state.anchorIndex - dropped), baseIndex }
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
  return { expanded: true, anchorIndex, baseIndex }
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
