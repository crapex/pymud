// 触摸选区的**叠加层**几何：拖拽把手 + 放大镜。
//
// **纯函数**：只做算术，不碰 DOM → 能用**手工核过的常量**单测
// （happy-dom 没有布局，组件测试里量不到真实尺寸）。
//
// 坐标系：**宿主坐标**（CSS 像素）—— 叠加层是画布上的绝对定位元素，
// 与画布自身的位置无关（画布在宿主里是 `top: topOffset` 绝对定位）。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

/** 网格几何（宿主坐标）。 */
export interface OverlayGeometry {
  /** 网格左上角的横坐标（宿主坐标）。 */
  originX: number
  /** 网格左上角的纵坐标（宿主坐标）。 */
  originY: number
  /** 单格宽（CSS 像素）。 */
  cellWidth: number
  /** 单格高（CSS 像素）。 */
  cellHeight: number
  /** 列数。 */
  cols: number
  /** 行数。 */
  rows: number
}

/** 网格里的一个格。 */
export interface OverlayCell {
  col: number
  row: number
}

/** 一个把手的锚点。 */
export interface HandleAnchor {
  /** 把手所在的列 / 行。 */
  col: number
  row: number
  /** 把手中心的横坐标（宿主坐标）。 */
  x: number
  /** 把手中心的纵坐标（宿主坐标）。 */
  y: number
}

/** 选区两端的把手。 */
export interface HandleAnchors {
  /** 起点那一端的把手。 */
  start: HandleAnchor
  /** 终点那一端的把手。 */
  end: HandleAnchor
}

/**
 * 选区两端的把手位置。
 *
 * ⚠️ **反向选区**（用户从下往上 / 从右往左拖）：引擎保留**拖动方向**
 *   （`start` 在后、`end` 在前）→ 视觉上「起点」在右下、「终点」在左上。
 *   把手必须**跟着视觉走** → 反向时：起点把手贴在**起点格的右边**、
 *   终点把手贴在**终点格的左边**。
 *
 * @param selection 选区（活动区坐标）
 * @param geometry  网格几何
 */
export function handleAnchors(
  selection: { start: OverlayCell; end: OverlayCell },
  geometry: OverlayGeometry,
): HandleAnchors {
  const { originX, originY, cellWidth, cellHeight } = geometry
  const forward =
    selection.start.row < selection.end.row ||
    (selection.start.row === selection.end.row && selection.start.col <= selection.end.col)
  const startX = forward
    ? originX + selection.start.col * cellWidth
    : originX + (selection.start.col + 1) * cellWidth
  const endX = forward
    ? originX + (selection.end.col + 1) * cellWidth
    : originX + selection.end.col * cellWidth
  return {
    start: {
      col: selection.start.col,
      row: selection.start.row,
      x: startX,
      y: originY + selection.start.row * cellHeight + cellHeight / 2,
    },
    end: {
      col: selection.end.col,
      row: selection.end.row,
      x: endX,
      y: originY + selection.end.row * cellHeight + cellHeight / 2,
    },
  }
}

/** 放大镜的布局。 */
export interface MagnifierLayout {
  /** 放大镜的左上角（宿主坐标）。 */
  x: number
  y: number
  /** 放大镜的宽 / 高（CSS 像素）。 */
  width: number
  height: number
  /**
   * 取景区域（**主画布的 CSS 像素坐标**）。
   *
   * ⚠️ 画布的**内部分辨率 = CSS 尺寸 × dpr** → 真正 `drawImage` 时要乘 dpr。
   */
  source: { x: number; y: number; width: number; height: number }
  /** 放大倍数。 */
  zoom: number
}

/** 放大镜布局的入参。 */
export interface MagnifierOptions {
  /** 指针位置（**宿主坐标**）。 */
  pointerX: number
  pointerY: number
  /**
   * 画布在宿主里的**纵向偏移**（CSS 像素）—— 画布是 `absolute top: topOffset`。
   *
   * ⚠️ 宿主坐标 → 画布坐标要**减掉**它。
   */
  canvasTop?: number
  /** 画布在宿主里的**横向偏移**（CSS 像素，left padding；缺省 0）。 */
  canvasLeft?: number
  /** 主画布的宽 / 高（CSS 像素）。 */
  canvasWidth: number
  canvasHeight: number
  /** 放大镜的宽 / 高（CSS 像素）。 */
  width: number
  height: number
  /** 放大倍数（> 1）。 */
  zoom: number
  /** 放大镜与指针所在行的间距（CSS 像素）。 */
  gap: number
}

/**
 * 放大镜的布局：取景以**指针所在格**为中心，镜子放在指针**上方**。
 *
 * ⚠️ 指针在上方一行的位置 → 镜子**不会挡住**手指正在碰的那一格
 *   （手指会挡住 → 放大镜的意义就没了）。
 *
 * ⚠️ 取景区域**夹在画布内** → 指针在画布边缘时不会取到画布外的空白。
 *
 * ⚠️ **两个坐标系**：镜子的位置在**宿主坐标**（叠加层是宿主里的绝对定位
 *   元素）；取景矩形在**画布坐标**（`drawImage` 的源坐标）→ 纵向要减掉
 *   `canvasTop`。
 */
export function magnifierLayout(options: MagnifierOptions): MagnifierLayout {
  const {
    pointerX,
    pointerY,
    canvasWidth,
    canvasHeight,
    width,
    height,
    zoom,
    gap,
  } = options
  const canvasTop = options.canvasTop ?? 0
  const canvasLeft = options.canvasLeft ?? 0
  const scale = zoom > 1 ? zoom : 1
  const sourceWidth = width / scale
  const sourceHeight = height / scale
  // 取景：以指针为中心 → 夹在画布内（**画布坐标**）
  const pointerCanvasX = pointerX - canvasLeft
  const pointerCanvasY = pointerY - canvasTop
  let sourceX = pointerCanvasX - sourceWidth / 2
  let sourceY = pointerCanvasY - sourceHeight / 2
  sourceX = Math.min(Math.max(0, sourceX), Math.max(0, canvasWidth - sourceWidth))
  sourceY = Math.min(Math.max(0, sourceY), Math.max(0, canvasHeight - sourceHeight))
  // 镜子：默认放在指针**上方**一行；上面放不下就放下方（**宿主坐标**）
  let x = pointerX - width / 2
  const minX = canvasLeft
  const maxX = Math.max(minX, canvasLeft + canvasWidth - width)
  x = Math.min(Math.max(minX, x), maxX)
  const above = pointerY - height - gap
  const y = above >= 0 ? above : pointerY + gap
  // 镜子不能掉到画布**下缘之外**（宿主坐标里要加上画布的纵向偏移）
  const maxY = Math.max(0, canvasTop + canvasHeight - height)
  return {
    x,
    y: Math.min(Math.max(0, y), maxY),
    width,
    height,
    source: { x: sourceX, y: sourceY, width: sourceWidth, height: sourceHeight },
    zoom: scale,
  }
}
