// 分屏状态机的纯函数（pymud/docs/design/terminal-split.md §4.3 / §5.3）。
//
// 只做计算：不碰 DOM、不碰 xterm、不碰 Pinia。锚点推进 / 合并判定 / 滚轮折算 /
// 窗口计算都能在 happy-dom 之外钉死，组件层只负责接线。
//
// 术语对齐文档：
//   anchorIndex —— 上半屏最底部那条消息在客户端缓存里的下标；
//   baseIndex   —— 分裂瞬间的锚点，向下回到它就合并回单屏；
//   delta > 0   —— 向上（更早），delta < 0 —— 向下（更晚）。

/** 初始（未展开）状态。 */
export function createSplitState() {
  return { expanded: false, anchorIndex: -1, baseIndex: -1 }
}

/**
 * 从各条消息的「xterm 绝对起始行号」定位视口顶落在哪一条上。
 *
 * rows 升序、-1 表示已被 scrollback 回收（marker 已 dispose）。
 * 规则：取「开始行 ≤ viewportY」的最后一条（视口顶落在它内部）；
 * 若视口顶早于所有存活条目，取第一条存活的；全无存活 → -1。
 *
 * 为什么用 marker 只在「分裂的那一瞬间」定位：marker 是 xterm 内部行号，
 * reflow（改字号 / 改列数）会整体重排、缓存裁剪会让它变 -1，
 * 长期锚点必须换成「消息下标 + seq」（见 §5.3）。
 */
export function anchorIndexFromRows(rows, viewportY) {
  if (!Array.isArray(rows) || !rows.length) return -1
  let best = -1
  let firstAlive = -1
  for (let i = 0; i < rows.length; i++) {
    const row = rows[i]
    if (typeof row !== 'number' || row < 0) continue
    if (firstAlive < 0) firstAlive = i
    if (row <= viewportY) best = i
    else break // rows 升序：后面都在视口顶之下
  }
  return best >= 0 ? best : firstAlive
}

/** 进入分屏：锚点与合并阈值同时钉在初始位置。 */
export function enterSplit(initialIndex) {
  return { expanded: true, anchorIndex: initialIndex, baseIndex: initialIndex }
}

/**
 * 把缓存下标快照转成绝对消息下标（缓存下标 + 已裁剪行数），
 * 供会话间切换 / 缓存裁剪后恢复（绝对下标不随 droppedLines 变化）。
 */
export function toAbsSplitState(state, dropped = 0) {
  if (!state?.expanded) return { expanded: false, anchorAbs: -1, baseAbs: -1 }
  const d = Number.isFinite(dropped) && dropped > 0 ? dropped : 0
  return {
    expanded: true,
    anchorAbs: state.anchorIndex + d,
    baseAbs: state.baseIndex + d,
  }
}

/**
 * 从绝对下标快照恢复当前缓存下标。分裂起点或锚点已被裁掉 → 收起（退而贴底）。
 */
export function fromAbsSplitState(snapshot, dropped = 0) {
  if (!snapshot?.expanded) return createSplitState()
  const d = Number.isFinite(dropped) && dropped > 0 ? dropped : 0
  const anchorIndex = snapshot.anchorAbs - d
  const baseIndex = snapshot.baseAbs - d
  if (!Number.isFinite(anchorIndex) || !Number.isFinite(baseIndex)) return createSplitState()
  if (baseIndex < 0 || anchorIndex < 0 || anchorIndex > baseIndex) return createSplitState()
  return { expanded: true, anchorIndex, baseIndex }
}

/**
 * 客户端缓存从头部裁掉 n 条后平移锚点：同一条消息的下标要减 n，否则锚点
 * 会随新消息往前滑（docs/design/terminal-split.md §5.3）。
 * 分裂瞬间的锚点（baseIndex）已被裁掉 → 这段历史不存在了，分屏失效收起。
 */
export function shiftSplit(state, dropped) {
  if (!state || !state.expanded || !Number.isFinite(dropped) || dropped <= 0) return state
  const baseIndex = state.baseIndex - dropped
  if (baseIndex < 0) return createSplitState()
  return { ...state, anchorIndex: Math.max(0, state.anchorIndex - dropped), baseIndex }
}

/**
 * 推进锚点。
 *
 * @param {{expanded:boolean, anchorIndex:number, baseIndex:number}} state
 * @param {number} delta > 0 向上（更早），< 0 向下（更晚）
 * @param {number} total 客户端缓存里的消息条数
 * @returns 新状态；合并时返回**全新对象**（调用方用引用比较即可发现归零）
 */
export function moveAnchor(state, delta, total) {
  if (!state || !state.expanded) return state
  if (!Number.isFinite(total) || total <= 0) return createSplitState()
  // 初始锚点已在最顶 = 视口上方没有历史，分屏没有意义 → 不分裂
  if (state.baseIndex <= 0) return createSplitState()
  const step = Number.isFinite(delta) ? delta : 0
  const next = state.anchorIndex - step
  if (next >= state.baseIndex) return createSplitState()
  const clamped = Math.max(0, Math.min(total - 1, next))
  if (clamped >= state.baseIndex) return createSplitState()
  return { ...state, anchorIndex: clamped }
}

/**
 * 滚轮累计量 → 消息条数。
 *
 * @param {number} deltaY wheel 事件的 deltaY（负 = 向上）
 * @param {number} carry 上一次没走完的累计量（带符号）
 * @param {number} stepPx 一条消息的滚动阈值（像素）
 * @returns {{steps:number, carry:number}} steps > 0 = 向上（更早）
 */
export function wheelSteps(deltaY, carry, stepPx) {
  const px = Number(stepPx) > 0 ? Number(stepPx) : 40
  const dy = Number.isFinite(deltaY) ? deltaY : 0
  const prev = Number.isFinite(carry) ? carry : 0
  if (!dy) return { steps: 0, carry: prev }
  // 方向翻转丢弃旧余量：触控板惯性反向时不能拿上滚的余量抵下滚
  const sameDir = prev === 0 || Math.sign(prev) === Math.sign(dy)
  const total = (sameDir ? prev : 0) + dy
  const n = Math.trunc(total / px) // 向上为负
  return { steps: -n, carry: total - n * px }
}

/**
 * 上半屏渲染窗口：以锚点结尾、最多 size 条，夹在 [0, total) 内。
 * @returns {{start:number, end:number}} end 不含（slice 语义）
 */
export function windowRange(anchorIndex, total, size) {
  const n = Number.isFinite(total) && total > 0 ? Math.floor(total) : 0
  if (!n) return { start: 0, end: 0 }
  const span = Number.isFinite(size) && size > 0 ? Math.floor(size) : 1
  const raw = Number.isFinite(anchorIndex) ? Math.floor(anchorIndex) : 0
  const anchor = Math.max(0, Math.min(n - 1, raw))
  const end = Math.min(n, anchor + 1)
  const start = Math.max(0, end - span)
  return { start, end }
}
