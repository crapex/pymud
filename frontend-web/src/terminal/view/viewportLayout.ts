// 视口布局的**变更判定**（D-R10 ⑥⑦ 的兜底闸门）。
//
// **问题**：S-A3 的脏行机制把「哪些行变了」交给引擎的 per-row DIRTY 判定
// → 但**视口的几何**（矩形 / 行区间）引擎管不了：
//   ⑥ **视口矩形变化** —— 拖分隔线只改 `rect`，**行内容没变但 y 坐标变了**
//      → 只按「行变没变」判脏会漏画（旧像素留在原地）；
//   ⑦ **视口行区间变化** —— 分屏锚点平移 → 上半屏整块换内容。
//
// **落点**：宿主（`mount.ts`）每帧拿上一帧的布局与这一帧比对 → 变了就置
// **全量重绘哨兵**。
//
// **为什么抽成纯函数**：判定口径要能**单独钉住**（不依赖渲染器 / 引擎）。
// 组件层另有**显式接线**（拖分隔线 / 锚点平移 / 重建 —— 已知触发点，
// 见 tests/render/invalidate-triggers.test.ts），这里是**兜底**：任何改了
// 布局却没有专门 watcher 的路径（配置改比例、容器变尺寸……）都被兜住。
//
// 本模块属于终端内核（src/terminal/），**不 import Vue**。

import type { ViewportProjection } from './renderer.ts'

/** 一个视口的**布局**（不含行内容）。 */
export interface ViewportLayout {
  /** 视口标识。 */
  id: string
  /** 屏幕矩形。 */
  rect: { x: number; y: number; w: number; h: number }
  /** 显示的行区间。 */
  rowRange: { start: number; end: number }
}

/**
 * 取一批视口的**布局**。
 *
 * ⚠️ **行内容不进布局**：内容变了是**脏行**的活（引擎的 per-row DIRTY）；
 *   布局变了才是「旧像素的位置全错」→ 必须整屏重画。
 */
export function layoutOf(viewports: ViewportProjection[]): ViewportLayout[] {
  return viewports.map((viewport) => ({
    id: viewport.id,
    rect: {
      x: viewport.rect.x,
      y: viewport.rect.y,
      w: viewport.rect.w,
      h: viewport.rect.h,
    },
    rowRange: { start: viewport.rowRange.start, end: viewport.rowRange.end },
  }))
}

/**
 * 布局变了没有（矩形 / 行区间 / 视口集合）。
 *
 * @param prev 上一帧的布局（`null` = 还没有上一帧 → 不算变更：首帧本来就整屏重画）
 * @param next 这一帧的布局
 */
export function viewportLayoutChanged(
  prev: ViewportLayout[] | null,
  next: ViewportLayout[],
): boolean {
  // 首帧：渲染器刚建好时哨兵就是「需要全量」→ 这里不用再判一次。
  if (!prev) return false
  // 视口的**集合**变了（多一个 / 少一个）→ 变了。
  if (prev.length !== next.length) return true
  for (const item of next) {
    const before = prev.find((candidate) => candidate.id === item.id)
    if (!before) return true
    if (before.rect.x !== item.rect.x || before.rect.y !== item.rect.y) return true
    if (before.rect.w !== item.rect.w || before.rect.h !== item.rect.h) return true
    if (before.rowRange.start !== item.rowRange.start) return true
    if (before.rowRange.end !== item.rowRange.end) return true
  }
  return false
}
