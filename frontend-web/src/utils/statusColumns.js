// 状态面板的行内列对齐（docs/design/status-panel.md §6.11 / §12.5）。
//
// 纯函数：给一行 widget 的视图模型 + 各自实测渲染宽度（px）+ 当前字号下的标准字符宽（px），
// 算出每个 widget 的左偏移（px）。组件只负责测量与套用，不在这里判断协议。
//
// 列位单位是「标准字符宽」（等宽字体下 1 个英文字母的宽度，Web 端即 1ch）；
// 中日韩全角字符约占 2 列，与终端一致。

/**
 * 归一 col（§6.11 / §11.1）：合法 → 整数（1-based）；非法 → null（当作没有 col）。
 *
 * 非法 col 不报错、不参与对齐（§11.1「前端防御」）。
 */
export function normalizeCol(col) {
  return typeof col === 'number' && Number.isInteger(col) && col >= 1 ? col : null
}

/** 取某个 widget 的实测宽度（px）；未知 → 0。 */
function widthOf(widths, widget) {
  if (!widths || !widget) return 0
  const raw = widths instanceof Map ? widths.get(widget.key) : widths[widget.key]
  return typeof raw === 'number' && Number.isFinite(raw) && raw > 0 ? raw : 0
}

/**
 * 一行 widget 的左偏移（px）。
 *
 * 游标 = 当前内容末端的列位（0 基：0 = 第 1 列）：
 * - 普通 widget 从游标处开始，游标前进它占用的宽度；
 * - 带 col: N 的 widget 从 max(游标, N - 1) 列开始，目标列位已被越过则顺延（偏移 0，不重叠不回退）；
 * - 宽度未知 → 游标按 0 前进；标准字符宽未知 → 不做对齐（偏移全 0）。
 *
 * @param {Array} widgets 一行的 widget 视图模型数组
 * @param {Object|Map} widths 每个 widget 的实测渲染宽度（px），按 widget.key 索引
 * @param {number} charWidth 当前字号下的标准字符宽（px）
 * @returns {number[]} 与 widgets 等长的左偏移数组（px）
 */
export function computeColumnOffsets(widgets, widths, charWidth) {
  const list = Array.isArray(widgets) ? widgets : []
  const cw = typeof charWidth === 'number' && Number.isFinite(charWidth) && charWidth > 0 ? charWidth : 0
  const offsets = []
  let cursor = 0
  for (const widget of list) {
    const width = widthOf(widths, widget)
    const col = normalizeCol(widget && widget.col)
    // 目标列位（0 基）已经在内容末端之后 → 补空白；否则顺延，不重叠、不回退。
    const start = col === null ? cursor : Math.max(cursor, col - 1)
    offsets.push((start - cursor) * cw)
    cursor = start + (cw > 0 ? width / cw : 0)
  }
  return offsets
}
