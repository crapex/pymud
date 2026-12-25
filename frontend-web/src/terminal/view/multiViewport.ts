// MultiViewport —— 一个 canvas，N 个视口**分区绘制**（专文 §5.5）。
//
// 专文 §5.5 的三条：
//   > 一个 `MultiViewport` 持有一个引擎实例 + N 个视口
//   > 每个视口有自己的行区间、滚动位置、屏幕矩形
//   > **一个 canvas，按视口矩形分区绘制** → 「分区域渲染」是一等能力，不是拼两个 DOM
//
// 本模块只管**视口的几何与行区间**（不碰引擎、不碰 canvas）：
//   · 视口有 id、屏幕矩形、行区间；
//   · 视口可以带**自己的行**（行号空间 = 自己的行区间空间）；
//   · `projections()` 把这些整理成渲染器要的绘制投影。
//
// 「视口之间不共享数据源」（§5.4）是本模块的关键约定：
//   · 两个视口看**同一引擎的不同区域** → 不给 `rows`，由渲染器从整帧里
//     按 `rowRange` 切；
//   · 两个视口看**不同的东西**（分屏：上 = 消息缓存，下 = 引擎 ACTIVE 区）→
//     各自给 `rows`，行号空间各是各的。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

import type { EngineRow } from '../core/engine.ts'
import type { RowRange, ViewportProjection } from './renderer.ts'

/** 屏幕矩形（CSS 像素）。 */
export interface ViewportRect {
  x: number
  y: number
  w: number
  h: number
}

/** 视口的初始描述。 */
export interface ViewportSpec {
  /** 视口标识。 */
  id: string
  /** 屏幕矩形。 */
  rect: ViewportRect
  /** 行区间（行号空间 = 该视口的行来源）。缺省 = 空区间。 */
  rowRange?: RowRange
}

/** 多视口控制器。 */
export interface MultiViewport {
  /** 视口 id（按注册顺序）。 */
  readonly ids: readonly string[]
  /** 取视口（不存在 → undefined）。 */
  get(id: string): ViewportProjection | undefined
  /** 改视口的屏幕矩形。 */
  setRect(id: string, rect: ViewportRect): void
  /** 改视口的行区间。 */
  setRowRange(id: string, range: RowRange): void
  /**
   * 改视口**专属**的行。
   *
   * 给了它 = 该视口的行来自**另一个行空间**（分屏上半屏的消息缓存）→
   * 渲染器不再从整帧里按行区间切。
   */
  setRows(id: string, rows: EngineRow[]): void
  /** 移除视口。 */
  remove(id: string): void
  /** 整理成绘制投影（按注册顺序）。 */
  projections(): ViewportProjection[]
}

/** 行区间的缺省值（空区间 = 什么都不画）。 */
const EMPTY_RANGE: RowRange = { start: 0, end: 0 }

/**
 * 造一个多视口控制器。
 *
 * @param specs 视口的初始描述（注册顺序 = 绘制顺序）
 */
export function createMultiViewport(specs: ViewportSpec[]): MultiViewport {
  const viewports = new Map<string, ViewportProjection>()

  for (const spec of specs) {
    viewports.set(spec.id, {
      id: spec.id,
      rect: { ...spec.rect },
      rowRange: spec.rowRange ? { ...spec.rowRange } : { ...EMPTY_RANGE },
    })
  }

  const require = (id: string): ViewportProjection => {
    const vp = viewports.get(id)
    if (!vp) throw new Error(`视口不存在：${id}`)
    return vp
  }

  return {
    get ids(): readonly string[] {
      return Array.from(viewports.keys())
    },

    get(id: string): ViewportProjection | undefined {
      return viewports.get(id)
    },

    setRect(id: string, rect: ViewportRect): void {
      require(id).rect = { ...rect }
    },

    setRowRange(id: string, range: RowRange): void {
      require(id).rowRange = { ...range }
    },

    setRows(id: string, rows: EngineRow[]): void {
      require(id).rows = rows
    },

    remove(id: string): void {
      viewports.delete(id)
    },

    projections(): ViewportProjection[] {
      return Array.from(viewports.values())
    },
  }
}
