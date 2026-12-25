// 渲染器接口（§4.5）。
//
// 接口第一天定死，将来换 WebGL 后端时上层零改动。

import type { BlinkMode } from './canvas2d/blink.ts'
import type { BoldMode, ItalicMode } from './canvas2d/styleModes.ts'
import type { EngineCursorState } from '../core/bindings/render.ts'
import type { EngineRow } from '../core/engine.ts'
import type { TerminalTheme } from './canvas2d/palette.ts'
import type { RowMark } from './triggerMark.ts'

/** 一段行范围。 */
export interface RowRange {
  start: number
  end: number
}

/** 视口投影（M4 的 MultiViewport 才真正用起来）。 */
export interface ViewportProjection {
  id: string
  /** 屏幕矩形。 */
  rect: { x: number; y: number; w: number; h: number }
  /** 显示的行区间。 */
  rowRange: RowRange
  /**
   * 该视口**专属**的行（行号空间 = 本视口的 `rowRange` 空间）。
   *
   * 缺省时渲染器用 `RenderFrame.rows` 按 `rowRange` 过滤 —— 那是**同一个行
   * 空间**里切一段出来（两个视口看同一引擎的不同区域）。
   *
   * 给了它 = 该视口的行来自**另一个行空间**（分屏上半屏的消息缓存）→
   * 视口之间**不共享数据源**（专文 §5.4 的原话）。
   */
  rows?: EngineRow[]
}

/** 一帧要画的内容。 */
export interface RenderFrame {
  /** 要绘制的行（按行号升序）。 */
  rows: EngineRow[]
  /** 整帧的纵向偏移（像素）。 */
  originY: number
  /**
   * 引擎读回的**光标状态**（视口坐标 / 可见性 / 闪烁 / 颜色）。
   *
   * ⚠️ 与行来自**同一份**渲染状态快照 → 坐标与行号空间一致。
   * 从未读过行时为 `null`。
   */
  cursor?: EngineCursorState | null
  /**
   * **触发器标记**（M5 S5.4）—— 渲染层的**行装饰**。
   *
   * ⚠️ **装饰不是内容**：标记画在行的最后一格上，**不占文本列** →
   *   行的列宽不变（复制 / 搜索 / 选区的口径都不受影响）。
   *
   * ⚠️ 行号空间 = **引擎的视口行号**（与 `rows[].index` 同一空间）。
   */
  marks?: RowMark[]
}

/** 渲染器的几何度量（D-R1）。 */
export interface RendererMetrics {
  /** 列数。 */
  cols: number
  /** 行数。 */
  rows: number
  /** 单格宽度（CSS 像素）。 */
  cellWidth: number
  /** 单格高度（CSS 像素）。 */
  cellHeight: number
  /** 设备像素比。 */
  dpr: number
}

/** 终端渲染器。 */
export interface TerminalRenderer {
  /**
   * 调整几何度量（列 / 行 / 格宽 / 格高 / dpr）。
   *
   * 格宽格高会随**字体与字号**变化（换字体 → 'M' 的 advance 变 → 格宽变）
   * → 所以它们必须能跟着一起改，不能只传列行数。
   */
  resize(metrics: RendererMetrics): void
  /**
   * 换主题（只改颜色，不改布局）。
   *
   * 主题形状与 xterm.js 的 `ITheme` 一致 → v1 的 `resolveTheme()` 产物直接可用。
   */
  setTheme(theme: TerminalTheme): void
  /**
   * 换字体 / 换字号。
   *
   * 字号变了 → 基线（基线 = 格顶 + 墨迹盒居中偏移）要重算；
   * 字体变了 → 四象限的「当前字体」角色要换。
   */
  setFont(fontFamily: string, fontSize: number): void
  /**
   * 换闪烁（SGR 5/6）的**视觉形态**（M5 S5.1）。
   *
   * 形态变了 → 画布上已有的闪烁段要按新形态重画 → 实现方自行置全量失效。
   */
  setBlinkMode(mode: BlinkMode): void
  /** 换粗体显示形态（terminal.bold_mode）。 */
  setBoldMode(mode: BoldMode): void
  /** 换斜体显示形态（terminal.italic_mode）。 */
  setItalicMode(mode: ItalicMode): void
  /** 绘制一帧。 */
  render(viewports: ViewportProjection[], frame: RenderFrame): void
  /**
   * 标记某些行失效（下次重绘）。
   *
   * ⚠️ **作用域必须按视口**（D-R10 的代价条款）：分屏时两个视口的**行号
   *   空间不同**（上半屏 = 消息缓存的行号空间，下半屏 = 引擎的行号空间）
   *   → 不区分视口的行区间会互相误伤。
   *   `viewportId = null` = **连续模式**的单视口（行号空间 = 引擎的）。
   *
   * ⚠️ **本轮按整屏失效处理**（保守）：当前架构下（连续模式单视口；
   *   分屏模式恒整屏）按视口细分**没有可观测效果** → 宁可多画，不可漏画
   *   （漏画的症状是旧像素残留，在脏行机制下极难肉眼发现）。
   *   按视口细分等 **S-B9**（光标行）—— 那时才有可观测效果。
   */
  invalidate(viewportId: string | null, rows: RowRange): void
  /**
   * 强制**整屏**重绘（D-R10 的触发条件命中时调用）。
   *
   * 与 {@link invalidate} 的区别：后者标脏**某些行**，本方法标脏**所有行**
   * （换主题 / 换字号 / 重建 …）—— 旧像素必须被覆盖。
   */
  invalidateAll(): void
  /**
   * 本帧是否需要**全部行**（而不是只要脏行）。
   *
   * 宿主据此决定这一帧读引擎的**全部行**还是**只读脏行**：
   * 读全部行 = 整屏重画；读脏行 = 增量重绘（S-A3）。
   */
  needsFullRedraw(): boolean
  /** 释放资源。 */
  dispose(): void
}
