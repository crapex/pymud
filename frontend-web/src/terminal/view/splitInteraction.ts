// 分屏的**滚轮交互**（专文 §6.3 的滚轮拦截 + §6.2 的下半屏口径 + §4.3 的进入分屏）。
//
// 专文 §6.3（方案 A 修订 2026-12-26：滚动单位从「消息」改为「终端物理行」）：
//   > 只在 `scroll_mode === "split"` 且该 pane 的 xterm 处于活动状态时拦截；
//   > 连续模式完全不拦截，行为零变化。
//   > ΔY < 0 = 向上，ΔY > 0 = 向下；滚轮按**物理行**推进
//   > （多次小滚轮事件按累计量折算成行数，**带阈值**，避免触控板惯性
//   > 滚动一次跳过几百行）。
//
// 专文 §6.2：
//   > 下半屏 | `EngineViewportSource`（ACTIVE 区） | **不响应滚轮**；永远实时最新
//
// 专文 §4.3：
//   > collapsed 态滚轮向上 | 计算初始锚点 → **视口回到底部** → 进入 expanded
//   > collapsed 态滚轮向下 | 交还 xterm 原生处理（此时已在底部，向下无操作）
//
// 阈值常量沿用 v1 既有口径（`XtermView.vue` 的 `WHEEL_STEP_PX` / `WHEEL_LINE_PX`）——
// 专文只说「带阈值」没给数，不另造。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

/** 一行对应的滚轮像素阈值（沿用行模式口径 40px/行）。 */
export const WHEEL_STEP_PX = 40

/** 行模式滚轮一行折算多少像素（v1 既有口径）。 */
export const WHEEL_LINE_PX = 40

/** 引擎的滚动行为（标签与引擎 ABI 的 `GhosttyTerminalScrollViewportTag` 同名）。 */
export interface ScrollBehavior {
  tag: 'TOP' | 'BOTTOM' | 'DELTA'
  delta?: number
}

/** 交互需要的引擎能力（只要「滚动原生视口」这一件事）。 */
export interface ScrollableEngine {
  scrollViewport(behavior: ScrollBehavior): void
}

/** 当前的分屏状态（由调用方提供，本模块不持有）。 */
export interface SplitInteractionState {
  /** 是否分屏滚动模式（terminal.scroll_mode === 'split'）。 */
  splitMode: boolean
  /** 是否已展开（分屏中）。 */
  expanded: boolean
  /**
   * 初始 seam 行（未展开时用）—— 上半屏窗口的 exclusive end 行号。
   * `<= 0` = 视口上方没有历史 → 不分裂（交还原生）。
   */
  initialAnchor: number
}

/** 交互的依赖（由调用方接线）。 */
export interface SplitInteractionDeps {
  /** 引擎（连续模式下归它；进入分屏时用它把视口拉回底部）。 */
  engine: ScrollableEngine
  /** 读当前状态。 */
  state(): SplitInteractionState
  /** 推进锚点（单位 = 物理行；正 = 更早 / 向上，负 = 更晚 / 向下）。 */
  moveAnchor(steps: number): void
  /** 进入分屏（冻结缓存 + 展开上半屏）。 */
  enterSplit(initialAnchor: number): void
}

/** 分屏交互控制器。 */
export interface SplitInteraction {
  /**
   * 处理一次滚轮。
   *
   * @param event 滚轮事件（deltaY：正 = 下；deltaMode：0 = 像素 / 1 = 行）
   * @returns 是否**接管**了这次滚轮（true = 应用层已处理，调用方要
   *          `preventDefault()` 并阻止引擎再滚；false = 交还引擎原生）
   */
  onWheel(event: { deltaY: number; deltaMode?: number }): boolean
  /**
   * 清掉滚轮的**累计余量**。
   *
   * 取消分屏（菜单「取消分屏」/ Ctrl+Z）或合并回单屏时调它：
   * 余量是「上一次上滚攒到一半的那点像素」—— 留着它，取消分屏后第一次上滚
   * 就会**多滚一条**（用户看到的「重新上滚不是从 1 行开始」）。
   */
  reset(): void
}

/**
 * 滚轮累计量 → 消息条数。
 *
 * 阈值折算：累计每满 {@link WHEEL_STEP_PX} 像素算一行，余量带到下一次；
 * **方向翻转丢弃旧余量**（触控板惯性反向时不能拿上滚的余量抵下滚）。
 *
 * @param deltaY 滚轮纵向量（像素；负 = 向上）
 * @param carry  上一次的累计余量（带符号）
 * @param stepPx 一行的像素阈值
 * @returns `steps > 0` = 向上（更早）；`carry` = 新的余量
 */
export function wheelSteps(
  deltaY: number,
  carry: number,
  stepPx: number = WHEEL_STEP_PX,
): { steps: number; carry: number } {
  const px = Number(stepPx) > 0 ? Number(stepPx) : WHEEL_STEP_PX
  const dy = Number.isFinite(deltaY) ? deltaY : 0
  const prev = Number.isFinite(carry) ? carry : 0
  if (!dy) return { steps: 0, carry: prev }
  const sameDir = prev === 0 || Math.sign(prev) === Math.sign(dy)
  const total = (sameDir ? prev : 0) + dy
  const n = Math.trunc(total / px)
  return { steps: -n, carry: total - n * px }
}

/**
 * 造一个分屏交互控制器。
 *
 * @param deps 依赖（引擎 + 状态读取 + 锚点推进 + 进入分屏）
 */
export function createSplitInteraction(deps: SplitInteractionDeps): SplitInteraction {
  /** 滚轮累计余量（同一方向累加，方向翻转清零）。 */
  let carry = 0

  return {
    onWheel(event: { deltaY: number; deltaMode?: number }): boolean {
      const state = deps.state()
      // 连续模式完全不拦（专文 §6.3）→ 由调用方直接转给引擎
      if (!state.splitMode) return false

      const raw = Number(event.deltaY) || 0
      if (!raw) return false
      // 行模式（deltaMode = 1）按 40px/行折算成像素
      const dy = event.deltaMode === 1 ? raw * WHEEL_LINE_PX : raw

      if (!state.expanded) {
        // 未展开 + 向下 → 交还原生（此时已在底部，向下本来就没动作，§4.3）
        if (dy >= 0) return false
        // 视口上方没有历史 → 不分裂，交还原生
        if (state.initialAnchor <= 0) return false
        const { carry: nextCarry } = wheelSteps(dy, carry, WHEEL_STEP_PX)
        carry = nextCarry
        // 进入分屏前「视口回到底部」（§4.3）→ 下半屏天然实时
        deps.engine.scrollViewport({ tag: 'BOTTOM' })
        deps.enterSplit(state.initialAnchor)
        return true
      }

      // 已展开：滚轮全部归上半屏的锚点；下半屏保持锁底跟随（§6.2）
      const { steps, carry: nextCarry } = wheelSteps(dy, carry, WHEEL_STEP_PX)
      carry = nextCarry
      if (steps) deps.moveAnchor(steps)
      return true
    },

    reset(): void {
      // 取消分屏 / 合并回单屏 → 累计余量清零（再次上滚从「一条」重新开始）
      carry = 0
    },
  }
}
