// 消息缓存的**两段结构**（专文 §6.4）—— 分屏期间「历史不漂移」的结构保证。
//
// 专文 §6.4 冻结的口径：
//   ```
//   主区（环形，容量 = terminal.buffer_lines）
//     ↓ 分屏期间：新消息进增量区，主区冻结
//   增量区（只增不裁；分屏期间无限增长）
//     ↓ 取消分屏 / 回到最新：增量区合并回主区，裁掉最旧的
//   ```
//
// 为什么要两段（而不是单段环形缓冲）：
//   单段环形缓冲在**写入**时就裁最旧 → 用户在分屏上半屏看历史时，
//   新数据一到，历史就被推走（**漂移**）→ 上半屏的内容在抖。
//   两段结构把「主区（冻结）」与「增量区（只增不裁）」分开：
//   分屏期间新数据只进增量区，主区**一条都不动** → 历史不漂移。
//
// 本模块只管**结构**（主区/增量区的边界 + 何时裁剪），**不持有条目**——
// 条目由调用方（会话 store 的三组平行数组）持有。
// 这么切是为了让 store 现有的 `bufferLines` / `lineSources` / `lineSegments`
// 平行数组**原样保留**（它们被「复制 ANSI」依赖，下标必须严格对齐）。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

/** 两段缓存的会话状态（纯数据）。 */
export interface TwoSegmentState {
  /** 主区条数（其后就是增量区）。 */
  mainCount: number
  /** 是否冻结（分屏态：主区不再接收新条目，也不再被裁剪）。 */
  frozen: boolean
}

/** 一次状态迁移的结果。 */
export interface TwoSegmentResult {
  /** 迁移后的状态。 */
  state: TwoSegmentState
  /** 被裁掉的条数（主区最旧的那些）。 */
  dropped: number
}

/** 初始状态（空主区、未冻结）。 */
export function createTwoSegmentState(): TwoSegmentState {
  return { mainCount: 0, frozen: false }
}

/**
 * 追加 `count` 条。
 *
 * - **冻结中**：主区冻结（`mainCount` 不动），新条目进增量区 → **一条都不裁**
 *   （哪怕总数已经超出容量 —— 这是「历史不漂移」的代价，专文 §6.4 认可）；
 * - **未冻结**：新条目进主区 → 总数超容量就裁掉最旧的。
 *
 * @param state      当前状态
 * @param count      本次追加的条数
 * @param totalBefore 追加**前**的总条数
 * @param limit      主区容量（= terminal.buffer_lines）
 */
export function appendTwoSegment(
  state: TwoSegmentState,
  count: number,
  totalBefore: number,
  limit: number,
): TwoSegmentResult {
  if (state.frozen) {
    return { state: { mainCount: state.mainCount, frozen: true }, dropped: 0 }
  }
  const totalAfter = totalBefore + count
  const excess = Math.max(0, totalAfter - limit)
  return {
    state: { mainCount: Math.max(0, totalAfter - excess), frozen: false },
    dropped: excess,
  }
}

/**
 * 冻结（进入分屏）：主区 = 当前总条数，其后新到的条目都进增量区。
 *
 * @param total 当前总条数（主区 + 增量区）
 */
export function freezeTwoSegment(state: TwoSegmentState, total: number): TwoSegmentState {
  return { mainCount: Math.max(0, total), frozen: true }
}

/**
 * 解冻（退出分屏）：增量区合并回主区 → 按容量裁掉最旧的。
 *
 * @param total 当前总条数（主区 + 增量区）
 * @param limit 主区容量
 */
export function thawTwoSegment(
  state: TwoSegmentState,
  total: number,
  limit: number,
): TwoSegmentResult {
  const excess = Math.max(0, total - limit)
  return {
    state: { mainCount: Math.max(0, total - excess), frozen: false },
    dropped: excess,
  }
}

/**
 * 只裁剪（**不动**冻结态）：容量变化等场景用。
 *
 * 冻结态下**不裁** —— 主区冻结是分屏期间的硬承诺（专文 §6.4）。
 *
 * @param total 当前总条数
 * @param limit 主区容量
 */
export function trimTwoSegment(
  state: TwoSegmentState,
  total: number,
  limit: number,
): TwoSegmentResult {
  if (state.frozen) {
    return { state: { mainCount: state.mainCount, frozen: true }, dropped: 0 }
  }
  const excess = Math.max(0, total - limit)
  return {
    state: { mainCount: Math.max(0, total - excess), frozen: false },
    dropped: excess,
  }
}
