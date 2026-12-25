// 滚轮 → 视口行数的换算（专文 §6.1：「粒度：显示行」）。
//
// 连续滚动模式下，用户滚轮最终要变成引擎的 `scrollViewport(DELTA, ±n)`，而 DELTA
// 的单位是**显示行** —— 中间必须有一步「像素 / 行单位 → 行数」的换算。
//
// 这条换算口径**设计文档没有规定**，但 v1 的连续模式是**交给 xterm.js 原生滚动**
// 的（XtermView.vue 的 onWheel：连续模式直接放行不拦截），所以专文 §10.4 要求的
// 「与现有行为等价」= **与 xterm.js 的换算等价**。
//
// 权威来源：xterm.js 5.5 的源码（node_modules/@xterm/xterm/lib/xterm.js）三处：
//   · `Viewport.getLinesScrolled(e)`  —— 滚轮 → 行数；
//   · `Viewport._applyScrollModifier(deltaY, e)` —— 灵敏度 / 快滚倍率；
//   · `Viewport._wheelPartialScroll` —— 像素模式不足一行的余量跨事件累积。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**、不碰 DOM。

/** DOM 的三个 deltaMode（W3C 标准，与引擎 ABI 无关）。 */
export const WHEEL_DELTA_PIXEL = 0
export const WHEEL_DELTA_LINE = 1
export const WHEEL_DELTA_PAGE = 2

/** 滚轮事件里本模块用到的字段。 */
export interface WheelEventLike {
  /** 纵向滚动量（正 = 下）。 */
  deltaY: number
  /** 计量单位（见 WHEEL_DELTA_*）。 */
  deltaMode: number
  shiftKey?: boolean
  altKey?: boolean
  ctrlKey?: boolean
}

/** 换算需要的环境量。 */
export interface WheelScrollMetrics {
  /** 行高（像素）。像素模式折算成行数靠它。 */
  rowHeight: number
  /** 视口行数。页模式一「页」等于这么多行。 */
  rows: number
  /** 滚动灵敏度（xterm 的 scrollSensitivity，缺省 1）。 */
  sensitivity?: number
  /** 快滚修饰键（xterm 的 fastScrollModifier，缺省 'alt'）。 */
  fastScrollModifier?: 'alt' | 'ctrl' | 'shift' | null
  /** 快滚倍率（xterm 的 fastScrollSensitivity，缺省 5）。 */
  fastScrollSensitivity?: number
}

/** 滚轮读取器。 */
export interface WheelScrollReader {
  /**
   * 这次滚轮要滚多少行（**负 = 上翻**，正 = 下翻）。
   *
   * 不足一行时返回 0（余量带到下一次），与 xterm.js 一致。
   */
  linesFor(event: WheelEventLike): number
}

/**
 * 造一个滚轮读取器。
 *
 * @param metrics 环境量（行高 / 视口行数 / 灵敏度）
 */
export function createWheelScrollReader(metrics: WheelScrollMetrics): WheelScrollReader {
  const rowHeight = metrics.rowHeight
  const rows = metrics.rows
  const sensitivity = metrics.sensitivity ?? 1
  const fastModifier = metrics.fastScrollModifier ?? 'alt'
  const fastSensitivity = metrics.fastScrollSensitivity ?? 5

  /** 像素模式里不足一行的余量（xterm 的 _wheelPartialScroll）。 */
  let partial = 0

  return {
    linesFor(event: WheelEventLike): number {
      const raw = Number(event.deltaY) || 0
      // xterm：deltaY 为 0 或按住 Shift（横向滚动）都不滚视口
      if (raw === 0 || event.shiftKey) return 0

      let amount = raw * sensitivity
      const fast =
        (fastModifier === 'alt' && event.altKey) ||
        (fastModifier === 'ctrl' && event.ctrlKey) ||
        (fastModifier === 'shift' && event.shiftKey)
      if (fast) amount *= fastSensitivity

      if (event.deltaMode === WHEEL_DELTA_PAGE) {
        // 一「页」= 一屏
        amount *= rows
      } else if (event.deltaMode === WHEEL_DELTA_PIXEL) {
        // 像素 → 行；不足一行的余量带到下一次
        amount /= rowHeight
        partial += amount
        const whole = Math.floor(Math.abs(partial))
        amount = whole * (partial > 0 ? 1 : -1)
        partial %= 1
      }
      // 行模式：1 个 delta 单位 = 1 行（amount 原样）。
      // `|| 0` 把 -0 归一成 0（-0 在 Object.is 下不等于 0）。
      return amount || 0
    },
  }
}
