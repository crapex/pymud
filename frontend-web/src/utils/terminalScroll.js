// 终端视口的跟随意图推导（纯函数）。
//
// 背景（2026-12-14）：xterm 5.5 里「新内容是否跟随底部」由内部私有锁存器
// BufferService.isUserScrolling 决定 —— 用户向上滚一次就置位，只有下滚回底部
// 或 term.reset() 才清。应用读不到也改不了它，只能自己记一份「用户意图」。
//
// 2026-12-19 修订（连续模式改纯原生，详见 docs/design/terminal-split.md §6.10.2）：
// 这份意图的**用途**按滚动模式分家 ——
//   - 分屏模式：视口位置由应用层接管，写入后按意图把视口拉回该在的位置；
//   - 连续模式：视口交给 xterm 原生（锁存器），写入后**不再**按意图重定位；
//     这里的意图只用于 UI 与「重建后恢复浏览位置」。
//
// 抽成纯函数的原因：这套推导有三处容易出错的分支（重建期间、脏值、到底判定），
// 埋在组件里既难测又难读。

/**
 * 跟随意图的状态。
 * @typedef {{ follow: boolean, offset: number }} FollowState
 *   follow —— 用户是否希望新内容自动跟随到底部
 *   offset —— 用户浏览历史时，视口距底部多少行（相对量）
 */

/**
 * 由视口位置推导跟随意图。
 *
 * - rebuilding（重建 buffer 期间：term.reset() → 全量重写）：**保持原状**。
 *   重建中 xterm 会把视口自动带到底，浏览器随之派发的 scroll 事件读到的
 *   是「空 buffer 的顶部」，若照单更新就会把「用户正在浏览历史」误判成「想跟随」。
 * - 视口位置是脏值（NaN / Infinity，量不到行高时 xterm 可能算出 NaN）：保持原状。
 *   拿脏值算浏览位置会把 NaN 传进 xterm 的公开 API（它会抛错）。
 * - 视口到底：意图 = 跟随，浏览偏移清零。
 * - 视口不在底部：意图 = 浏览历史，偏移 = 距底部多少行。
 *
 * @param {object} params
 * @param {boolean} params.rebuilding 是否处于重建 buffer 的过程中
 * @param {number} params.viewportY 视口顶行（buffer 行号）
 * @param {number} params.baseY 完全下滚时的视口顶行（buffer 行号）
 * @param {FollowState} params.current 当前意图
 * @returns {FollowState} 新的意图
 */
export function nextFollowState({ rebuilding, viewportY, baseY, current }) {
  if (rebuilding) return current
  if (!Number.isFinite(viewportY) || !Number.isFinite(baseY)) return current
  if (viewportY >= baseY) return { follow: true, offset: 0 }
  return { follow: false, offset: baseY - viewportY }
}

/**
 * 视口该停在第几行（绝对 buffer 行号）。
 *
 * @param {object} params
 * @param {boolean} params.follow 是否跟随底部
 * @param {number} params.baseY 完全下滚时的视口顶行
 * @param {number} params.offset 浏览历史时距底部的行数
 * @returns {number|null} 目标行号；null = 无需定位（状态不可用）
 */
export function targetViewportLine({ follow, baseY, offset }) {
  if (!Number.isFinite(baseY) || !Number.isFinite(offset)) return null
  if (follow) return baseY
  return Math.max(0, baseY - offset)
}
