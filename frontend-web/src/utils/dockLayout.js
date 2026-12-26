// 浮窗停靠几何：让开右侧系统信息面板，宽度跟着 xterm 区自适应。
//
// 布局事实（AppShell + RightSidebar），从右往左：
//   视口 = [xterm 区][splitter 4px][右侧面板 panels.width][活动条 32px]
//
// 活动条（panel-activity）是竖排的面板标题按钮 + 底部「收起/展开」按钮，
// **始终渲染** —— 面板折叠时它也在（折叠只把 panel-content 的宽度置 0）。
// 所以右侧占位里活动条那 32px 是恒定的，不能漏。
//
// 浮窗贴在 xterm 区的右缘上，所以：
//   right = 活动条 + splitter + 面板宽（面板折叠时面板宽为 0）
//   width = xterm 区宽度减去边距，再夹在 [MIN, MAX] 之间
//
// 纯函数：几何计算不掺组件状态，便于单测。

// 浮窗宽度区间：太窄就没法用；太宽会盖满 xterm 区。
export const MIN_DOCK_WIDTH = 320
// 未提供「标准终端宽度」时的回退默认（保持原自适应行为）。
export const MAX_DOCK_WIDTH = 452

// 触发器测试窗口除预览网格外的固定横向占用：
// 面板左右边框 2 + 内容区 px-3 24 + 预览框边框 2 + 预览内边距 12 = 40。
export const TRIGGER_TEST_DIALOG_CHROME_WIDTH = 40

// 标准终端列数：触发器测试预览默认按 80 列展开，复制来的 80 列文本不再折行。
export const STANDARD_TERMINAL_COLS = 80

// 浮窗与 xterm 区右缘之间留的缝（也是 splitter 的宽度，两者同一个值）。
export const SIDEBAR_GAP = 4

// 右侧活动条宽度（panel-activity 的 w-8 = 32px），始终占位。
export const ACTIVITY_BAR_WIDTH = 32

/**
 * 触发器测试浮窗显示标准终端宽度所需的宽度（像素）。
 *
 * @param {number} cellWidth 终端格宽（像素）
 * @param {number} cols 列数（缺省 80）
 * @returns {number} 浮窗总宽；格宽 / 列数非法时返回 0（调用方回退默认宽度）
 */
export function standardTerminalDialogWidth(cellWidth, cols = STANDARD_TERMINAL_COLS) {
  const width = Number(cellWidth)
  const columns = Number(cols)
  if (!Number.isFinite(width) || width <= 0 || !Number.isFinite(columns) || columns <= 0) {
    return 0
  }
  return Math.ceil(width * columns) + TRIGGER_TEST_DIALOG_CHROME_WIDTH
}

/**
 * @param {{viewportWidth:number, sidebarWidth:number, sidebarCollapsed:boolean, preferredWidth?:number}} input
 * @returns {{right:number, width:number, maxWidth:number}}
 *   right 是距视口右缘的像素，width 是默认宽度（优先 preferredWidth，
 *   缺省 / 非法回退 MAX_DOCK_WIDTH；受可用宽度与最小宽度约束），
 *   maxWidth 是**用户主动拖宽**的上限（xterm 区宽度，不受 452 约束）
 */
export function dockGeometry({
  viewportWidth,
  sidebarWidth,
  sidebarCollapsed,
  preferredWidth,
} = {}) {
  const viewport = Number.isFinite(viewportWidth) ? viewportWidth : 0
  const panel = Number.isFinite(sidebarWidth) && sidebarWidth > 0 ? sidebarWidth : 0
  // 折叠只把面板本身收掉；活动条与 splitter 的处理不同 —— 活动条始终在，
  // splitter 随 v-if 一起消失。
  const occupied =
    ACTIVITY_BAR_WIDTH + (sidebarCollapsed ? 0 : panel + SIDEBAR_GAP)

  const xtermWidth = viewport - occupied
  // xterm 区宽度减去右侧的缝，得到浮窗可用宽度。
  const available = xtermWidth - SIDEBAR_GAP
  const upper = Math.max(MIN_DOCK_WIDTH, available)
  // 默认宽度优先用调用方目标（触发器测试窗口 = 80 列标准终端宽度），
  // 但不能超过 xterm 区可用宽度；无目标时沿用 MAX_DOCK_WIDTH 回退。
  const preferred =
    Number.isFinite(preferredWidth) && preferredWidth > 0 ? preferredWidth : MAX_DOCK_WIDTH
  const width = Math.min(upper, Math.max(MIN_DOCK_WIDTH, preferred))

  // 用户主动拖宽的上限：就是 xterm 区宽度（不能盖满终端），
  // 不受默认宽度约束；xterm 区比下限还窄时保底 320。
  const maxWidth = upper

  return { right: occupied, width, maxWidth }
}

// ---------------------------------------------------------------------------
// 拖动定位（方案 B）：拖动跟手，靠近右缘时吸附回去。
// ---------------------------------------------------------------------------

// 吸附阈值：松手时浮窗右缘离 xterm 区右缘不超过这么多像素就吸附。
export const SNAP_THRESHOLD = 24

/**
 * 把位置夹进视口内：不能拖出左右上边，也不能拖到底边以下。
 * 浮窗比视口还大时贴左上（坐标不能为负）。
 */
export function clampPosition({ left, top, width, height, viewportWidth, viewportHeight } = {}) {
  const w = Number.isFinite(width) ? width : 0
  const h = Number.isFinite(height) ? height : 0
  const vw = Number.isFinite(viewportWidth) ? viewportWidth : 0
  const vh = Number.isFinite(viewportHeight) ? viewportHeight : 0
  const maxLeft = Math.max(0, vw - w)
  const maxTop = Math.max(0, vh - h)

  return {
    left: Math.min(Math.max(0, Number.isFinite(left) ? left : 0), maxLeft),
    top: Math.min(Math.max(0, Number.isFinite(top) ? top : 0), maxTop),
  }
}

/**
 * 浮窗右缘是否离 xterm 区右缘足够近（该吸附了）。
 * xterm 区右缘 = 视口右缘 - dockRight（右侧面板占位）。
 */
export function shouldSnap({ left, width, dockRight, viewportWidth } = {}) {
  const w = Number.isFinite(width) ? width : 0
  const dock = Number.isFinite(dockRight) ? dockRight : 0
  const vw = Number.isFinite(viewportWidth) ? viewportWidth : 0
  const xtermRight = vw - dock
  const dialogRight = (Number.isFinite(left) ? left : 0) + w

  return Math.abs(xtermRight - dialogRight) <= SNAP_THRESHOLD
}

/**
 * 松手时定位置。
 *
 * 横向与纵向是**两件独立的事**：
 *   - 横向：吸附时改回 right 锚定（贴着 xterm 区右缘），否则停在拖出来的 left；
 *   - 纵向：无论吸不吸附，都保留用户拖出来的 top —— 不能跳回初始位置。
 * 所以这里只负责「夹进视口」和「判不吸附」，吸附后的横向定位由 right 锚定完成。
 *
 * @returns {{left:number, top:number, snapped:boolean}}
 */
export function resolveDropPosition({
  left,
  top,
  width,
  height,
  viewportWidth,
  viewportHeight,
  dockRight,
} = {}) {
  const clamped = clampPosition({ left, top, width, height, viewportWidth, viewportHeight })

  return {
    ...clamped,
    snapped: shouldSnap({ left: clamped.left, width, dockRight, viewportWidth }),
  }
}
