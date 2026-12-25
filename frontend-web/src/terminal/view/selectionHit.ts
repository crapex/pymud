// 指针位置 → 网格格的换算（M5 S5.2-b）。
//
// **纯函数**：只做算术，不碰 DOM —— 这样能用**手工核过的常量**单测，
// 不用在组件测试里跟 happy-dom 的假布局较劲。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

/** 网格里的一格。 */
export interface GridCell {
  /** 列号（0 起）。 */
  col: number
  /** 行号（0 起）。 */
  row: number
}

/** 换算入参。 */
export interface HitTestOptions {
  /** 指针的横坐标（**网格坐标系**的像素）。 */
  pointX: number
  /** 指针的纵坐标（**网格坐标系**的像素）。 */
  pointY: number
  /** 网格左上角的横坐标（网格坐标系）。 */
  originX: number
  /** 网格左上角的纵坐标（网格坐标系）。 */
  originY: number
  /** 单格宽（像素，必须 > 0）。 */
  cellWidth: number
  /** 单格高（像素，必须 > 0）。 */
  cellHeight: number
  /** 列数。 */
  cols: number
  /** 行数。 */
  rows: number
}

/**
 * 指针位置 → 网格里的（行, 列）。
 *
 * ⚠️ **落在网格外返回 `null`** —— 调用方据此判断「这次指针事件与终端无关」
 *   （分屏模式的上半屏 / 分隔线带 / 网格右侧的余量）。
 *
 * @returns 格坐标；没落在网格里返回 `null`
 */
export function cellAtPoint(options: HitTestOptions): GridCell | null {
  const { pointX, pointY, originX, originY, cellWidth, cellHeight, cols, rows } = options
  if (!(cellWidth > 0) || !(cellHeight > 0)) return null
  if (!(cols > 0) || !(rows > 0)) return null
  const localX = pointX - originX
  const localY = pointY - originY
  if (localX < 0 || localY < 0) return null
  const col = Math.floor(localX / cellWidth)
  const row = Math.floor(localY / cellHeight)
  if (col >= cols || row >= rows) return null
  return { col, row }
}

/** 引擎视口的矩形（**宿主坐标**）。 */
export interface ViewportRect {
  x: number
  y: number
  w: number
  h: number
}

/** {@link engineCellAtPoint} 的入参。 */
export interface EngineHitOptions {
  /** 指针的横坐标（宿主坐标）。 */
  pointX: number
  /** 指针的纵坐标（宿主坐标）。 */
  pointY: number
  /** 引擎视口的矩形（宿主坐标）。 */
  rect: ViewportRect
  /**
   * 该视口对应的**引擎行号起点**（视口行号）。
   *
   * 连续模式 = 0（整块网格就是引擎视口）；分屏模式 = 下半屏显示的是
   * 引擎视口的最后 N 行 → 起点 = `总行数 − 下半屏行数`。
   */
  rowStart: number
  /** 该视口显示的行数。 */
  rows: number
  /** 单格宽（像素）。 */
  cellWidth: number
  /** 单格高（像素）。 */
  cellHeight: number
  /** 列数。 */
  cols: number
}

/**
 * 指针位置 → **引擎视口**的格坐标。
 *
 * ⚠️ **行号是引擎视口的行号**（`GhosttyPointTag.VIEWPORT`，D19）：分屏模式下
 *   下半屏只显示引擎视口的**最后 N 行** → 局部行号要加上 `rowStart` 才是引擎
 *   视口的行号。连续模式下 `rowStart = 0`，滚动后局部行号即当前可见视口行。
 *
 * @returns 格坐标；没落在视口里返回 `null`
 */
export function engineCellAtPoint(options: EngineHitOptions): GridCell | null {
  const { pointX, pointY, rect, rowStart, rows, cellWidth, cellHeight, cols } = options
  const local = cellAtPoint({
    pointX,
    pointY,
    originX: rect.x,
    originY: rect.y,
    cellWidth,
    cellHeight,
    cols,
    rows,
  })
  if (!local) return null
  return { col: local.col, row: rowStart + local.row }
}
