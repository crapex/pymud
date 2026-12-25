// 终端几何口径（D-R1）—— 格宽 / 格高 / 网格 / canvas 尺寸。
//
// **口径（D-R1，已裁定）**
//   · **格宽 = 'M' 的实测 advance**（小数**不取整**）→ 与字体同源，字形严丝合缝；
//     换字体 / 换字号 → 重算；
//   · **格高 = 字号 × 1**（v1 基准：xterm.js 默认 `lineHeight: 1`）→ 格子 **2:1**；
//   · canvas 的 **CSS 尺寸固定为整格尺寸**，**内部分辨率 = CSS × dpr**
//     → 两边严格成比例，浏览器不会再整体拉伸。
//
// **为什么格高是 1em 而不是 1.3em**
//   自托管字体的权威口径是「英文 advance = 0.5em、中文 advance = 1.0em，严格 2:1」
//   （见 src/fonts.css）→ 横向一格 = 0.5em；纵向一格 = 1em → 格子正好 **2:1**。
//   用 1.3em 会让格子变成 **2.43:1**（横向挤、纵向松）—— 就是 v1 之前的那个坑。
//
// **⚠️ S-B1 / D-R4：格高多了「行框下限」**
//   上面的 1em 是**横向比例**的口径；但**纵向**要装得下字体的行框
//   （ascent + descent = 1.25em，PymudMono 实测）→ 格高下限 = 行框高：
//     格高 = max(字号 × 行高倍数, 字体行框高)
//   代价：格子从 2:1 变成 **2.5:1**（同一容器可见行数减少）。
//   收益：行内墨迹**不重叠**（格高 ≥ 行框高是必要条件）—— 用户反馈的
//   「拥挤 + 重叠」就是这个。
//
// **为什么格宽不取整**
//   取整（`round(0.5em)` = 7px，而实测 advance 是 6.5px）→ 字符间距松 7.7%，
//   而且中日英混排时误差不可控。**小数格宽**才能让字形严丝合缝。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

import { cssFontFamily } from './fontSpec.ts'
import { getScratchContext } from './scratch.ts'

/** 量格宽用的参考字形（等宽字体里任意拉丁字母都一样，取 'M' 是惯例）。 */
export const CELL_REFERENCE_CHAR = 'M'

/** 默认倍数（1 = 不放大格子，保持原口径）。 */
export const DEFAULT_METRIC_MULTIPLIER = 1

/** 量不到字体行框时的兜底行框标准值（1.25em，PymudMono 实测）。 */
const FALLBACK_LINE_BOX_EM = 1.25

/**
 * 倍数归一：非法值（≤0 / NaN / Infinity / 非数字）一律回退 1.0。
 *
 * 绝不能让倍率变成 0 或负数 —— 格宽/格高为 0 会让 `fitGrid` 除零、
 * 让画布尺寸算成 NaN，整块终端直接废掉。
 */
function normalizeMultiplier(multiplier: number): number {
  const value = Number(multiplier)
  if (!Number.isFinite(value) || value <= 0) return DEFAULT_METRIC_MULTIPLIER
  return value
}

/**
 * 格高 = **字体行框标准值 × 行高倍数**（用户 2026-12-25 裁定：0.8–1.2 倍缩放）。
 *
 * 行框标准值优先取**实测**（`lineBoxHeightOf(measureFontMetrics(...))`）；
 * 量不到时按 1.25em 兜底（PymudMono 实测值）。倍数 < 1 时允许相邻行墨迹重叠
 * （用户显式选择更紧的行距）；倍数 > 1 时放大行与行之间的留白。
 *
 * @param fontSize            绘制字号（像素；仅用于行框缺失时的 1.25em 兜底）
 * @param lineHeightMultiplier 行高倍数（缺省 1.0；非法值回退 1）
 * @param lineBoxHeight       字体行框高（像素；缺省 0 = 用 1.25em 兜底）
 */
export function cellHeightFor(
  fontSize: number,
  lineHeightMultiplier: number = DEFAULT_METRIC_MULTIPLIER,
  lineBoxHeight: number = 0,
): number {
  const measured = Number.isFinite(lineBoxHeight) && lineBoxHeight > 0
    ? lineBoxHeight
    : fontSize * FALLBACK_LINE_BOX_EM
  // 下限保护：字体行框至少按 1em 计（实测异常 / 桩环境小于字号时不至于把
  // 格子压到 1em 以下）；真实字体的行框通常 ≥1.25em，此保护不生效。
  const base = Math.max(measured, fontSize)
  return base * normalizeMultiplier(lineHeightMultiplier)
}

/**
 * 格宽 = 参考字形的实测 advance × 格宽倍数（1 = 原口径）。
 *
 * @param baseCellWidth      参考字形实测 advance（像素）
 * @param cellWidthMultiplier 格宽倍数（1 = 不放大；非法值回退 1）
 */
export function cellWidthFor(
  baseCellWidth: number,
  cellWidthMultiplier: number = DEFAULT_METRIC_MULTIPLIER,
): number {
  return baseCellWidth * normalizeMultiplier(cellWidthMultiplier)
}

/**
 * 量出格宽：参考字形（'M'）的**实测 advance**（小数，不取整）。
 *
 * ⚠️ **必须在字体就位之后量** —— 否则量到的是系统回退字体的宽度 →
 * 格宽全错 → 列间距与字符宽度对不上。调用方负责等 `document.fonts.ready`。
 *
 * @param fontFamily 字体族名或字体栈
 * @param fontSize   绘制字号（像素）
 * @param ctx        量字形的上下文（缺省用离屏上下文）
 */
export function measureCellWidth(
  fontFamily: string,
  fontSize: number,
  ctx?: CanvasRenderingContext2D,
): number {
  const context = ctx ?? getScratchContext()
  const previousFont = context.font
  context.font = `${fontSize}px ${cssFontFamily(fontFamily)}`
  const width = context.measureText(CELL_REFERENCE_CHAR).width
  context.font = previousFont
  return width
}

/** 字体的行框度量。 */
export interface FontMetrics {
  /** 基线以上的高度（像素）。 */
  ascent: number
  /** 基线以下的高度（像素，正数）。 */
  descent: number
}

/**
 * 量字体的行框度量（ascent / descent）。
 *
 * 用 `measureText().fontBoundingBox*` —— 那是**字体级**度量（不是某个字符的
 * 墨迹）→ 全行共用一条基线时不会因字符而漂。
 *
 * @param fontFamily 字体族名或字体栈
 * @param fontSize   绘制字号（像素）
 * @param ctx        量字形的上下文（缺省用离屏上下文）
 */
export function measureFontMetrics(
  fontFamily: string,
  fontSize: number,
  ctx?: CanvasRenderingContext2D,
): FontMetrics {
  const context = ctx ?? getScratchContext()
  const previousFont = context.font
  context.font = `${fontSize}px ${cssFontFamily(fontFamily)}`
  const metrics = context.measureText(CELL_REFERENCE_CHAR)
  context.font = previousFont
  return {
    // 老浏览器没有 fontBoundingBox* → 退回经验值（0.8 / 0.2 em）
    ascent: metrics.fontBoundingBoxAscent ?? fontSize * 0.8,
    descent: metrics.fontBoundingBoxDescent ?? fontSize * 0.2,
  }
}

/**
 * 格宽对齐到**整数设备像素**（D-R8）。
 *
 * 格子边界 = 列号 × 格宽 → 格宽 × dpr **不是整数**时，每一列的边界都落在
 * 分数设备像素上 → 笔画被摊到两个像素（D5 的现象，在 1.25x / 1.5x 分数缩放下复发）。
 *
 * 例：advance 7px、dpr 1.25 → 7 × 1.25 = 8.75 → 取 **9** 设备像素 → 格宽 7.2px。
 *
 * @param advance 字体的自然 advance（CSS 像素）
 * @param dpr     设备像素比（非法值按 1 处理）
 */
export function alignCellWidthToDevicePixels(advance: number, dpr: number): number {
  const ratio = Number.isFinite(dpr) && dpr > 0 ? dpr : 1
  return Math.round(advance * ratio) / ratio
}

/**
 * 格高对齐到**整数设备像素**（D20）。
 *
 * ⚠️ **为什么格高也要对齐**（与格宽同理）：行顶 = 行号 × 格高 → 格高 × dpr
 *   **不是整数**时，每一行的顶边都落在分数设备像素上 → 画布把这一行**摊到两个
 *   设备像素** → 横线发虚、上下行的边界错开（dpr=1.25 时 18 × 1.25 = 22.5）。
 *   格宽早就有这个对齐（D-R8），格高此前**漏了** —— known-defects.md D20 记的
 *   「代码可证缺口」。
 *
 * 例：格高 18px、dpr 1.25 → 18 × 1.25 = 22.5 → 取 **23** 设备像素 → 格高 18.4px。
 *
 * @param height 格高（CSS 像素）
 * @param dpr    设备像素比（非法值按 1 处理）
 */
export function alignCellHeightToDevicePixels(height: number, dpr: number): number {
  const ratio = Number.isFinite(dpr) && dpr > 0 ? dpr : 1
  return Math.round(height * ratio) / ratio
}

/**
 * 一格的**字距修正**（CSS px）—— D-R8。
 *
 * 浏览器排版时按字体的**自然 advance** 推进；格距（格宽）是**对齐后**的
 * advance → 两者差一点点 → 用 `ctx.letterSpacing` 补上 → 字形严丝合缝
 * （D-R1「字形严丝合缝」）。
 *
 * 宽字符（占 2 格）按「**2 倍格宽 − 它的自然 advance**」补 → 中英仍严格 2:1。
 *
 * ⚠️ **修正量超出容差 → 返回 `null`**（不可用）：那种情况说明字体不是等宽的
 *   （自然 advance 与格宽差太多）→ 拉伸字距会让字与格子对不上 → 逐格画。
 *
 * @param cellWidth      格距（CSS 像素）
 * @param naturalAdvance 字形的自然 advance（CSS 像素）
 * @param span           该字占几格（1 或 2）
 * @param dpr            设备像素比
 */
export function letterSpacingFor(
  cellWidth: number,
  naturalAdvance: number,
  span: number,
  dpr: number,
): number | null {
  const ratio = Number.isFinite(dpr) && dpr > 0 ? dpr : 1
  const correction = span * cellWidth - naturalAdvance
  // 容差 = 每格半个设备像素（对齐的取整误差）× 格数
  if (Math.abs(correction) > (span * 1) / ratio) return null
  return correction
}

/**
 * 格宽是否**就是**「对齐后的 advance」（= 格宽倍数没放大过格宽）。
 *
 * 格宽被**格宽倍数**放大时**不能**拉伸字形（倍数要的是「格与格之间更松」，
 * 不是「字更宽」）→ 逐格画、字距修正为 0。
 */
export function isAlignedCellWidth(cellWidth: number, alignedAdvance: number): boolean {
  return Math.abs(cellWidth - alignedAdvance) < 0.001
}

/**
 * 字体行框高 = ascent + descent（D-R4 的格高下限 / D-R5 的基线口径共用）。
 *
 * ⚠️ 这两个度量来自 `measureText().fontBoundingBox*` —— 是**字体级**的
 *   行框（不是某个字符的墨迹）→ 全行共用一条基线时不会因字符而漂。
 *
 * 真 Chromium 实测（PymudMono @ 40px）：ascent 39 + descent 11 = 50 = 1.25em
 * （与 fontTools 的权威值一致：hhea 965 + 215 + lineGap 70 → 1.25em）。
 */
export function lineBoxHeightOf(metrics: FontMetrics): number {
  return metrics.ascent + metrics.descent
}

/**
 * 基线相对格顶的偏移：**把字体的墨迹盒垂直居中放进格子**。
 *
 * 墨迹盒 = [基线 − descent, 基线 + ascent]，它的中心在基线上方
 * (ascent − descent) / 2 处 → 要让墨迹盒落在格心，基线就要往下挪那么多。
 *
 * 为什么不用「格高中线」：那样 ASCII 的墨迹会**顶出格顶**（本仓字体实测：
 * 墨迹高 0.735em，基线在 0.5em 处 → 顶到 −0.235em）—— 就是 P6 那个现象。
 *
 * ⚠️ **度量必须取「行内保守值」**（D-R5）：行内不只用主字体（往宽回落的目标
 *   字体也画框线 / 块元素）→ 基线度量若只按主字体取，跨字体的基线会差
 *   ≈1.34px。**本轮保守值只取主字体行框**（用户裁定 2026-12-23）：取目标字体
 *   的行框会把格高下限抬得过高 → 可见行数更少。目标字体框线的实际错位由
 *   **S-B6** 的探针量化（> 0.5px 再单独立项）。
 *
 * ⚠️ **v1.9（2026-12-25）起**：往宽回落的目标字体是**合并字体 PymudMono SC**
 *   （行框与主字体**同源**，都是 1.25em）→ 默认情形下**不再有跨字体基线差**；
 *   只有用户自选字体（行框更大）时才会出现。
 *
 * @param cellHeight 格高（CSS 像素）
 * @param metrics   字体度量（**保守值**，见上）
 */
export function baselineOffsetFor(cellHeight: number, metrics: FontMetrics): number {
  return cellHeight / 2 + (metrics.ascent - metrics.descent) / 2
}

/**
 * **余量分摊**（D-R12）：宿主高 − 网格高 的余量分摊到整块终端的**上下两端**。
 *
 * · 上 = 对半，且**设备像素对齐**（`topOffset × dpr` 必须是整数）→ 否则整个
 *   网格平移了半像素 → D5 的「笔画摊到两个像素」复发，与 D-R8 冲突；
 * · 下 = 余下（`slack − topOffset`）→ 上下差 < 1/dpr px（肉眼不可见）。
 *
 * @param slack 余量（宿主高 − 网格高，CSS 像素；非正数按 0 处理）
 * @param dpr   设备像素比
 */
export function distributeSlack(
  slack: number,
  dpr: number,
): { topOffset: number; bottomOffset: number } {
  const ratio = Number.isFinite(dpr) && dpr > 0 ? dpr : 1
  const rest = Math.max(0, Number.isFinite(slack) ? slack : 0)
  // 向下取到**设备像素**（上 ≤ 下 → 差 < 1/dpr）
  const topOffset = Math.floor((rest / 2) * ratio) / ratio
  return { topOffset, bottomOffset: rest - topOffset }
}

/** 网格 + 余量分摊的结果。 */
export interface GridFit {
  /** 列数。 */
  cols: number
  /** 行数。 */
  rows: number
  /** 余量（宿主高 − 网格高，CSS 像素）。 */
  slack: number
  /** 上边界下移的偏移（设备像素对齐）—— 画布相对宿主的纵向位置。 */
  topOffset: number
  /** 下边界留白（CSS 像素）。 */
  bottomOffset: number
}

/**
 * 按容器尺寸算列数 / 行数**并分摊余量**（D-R1 + D-R12）。
 *
 * 列数 = floor(容器宽 ÷ 格宽)，行数 = floor(容器高 ÷ 格高)；
 * 容器没有尺寸（还没布局 / 被隐藏）→ 用兜底行列。
 *
 * @param hostWidth  容器宽（CSS 像素）
 * @param hostHeight 容器高（CSS 像素）
 * @param cellWidth  格宽（CSS 像素）
 * @param cellHeight 格高（CSS 像素）
 * @param dpr        设备像素比（余量分摊要用）
 * @param limits     约束（缺省见 {@link DEFAULT_GRID_LIMITS}）
 */
export function fitGridWithSlack(
  hostWidth: number,
  hostHeight: number,
  cellWidth: number,
  cellHeight: number,
  dpr: number,
  limits: Partial<GridLimits> = {},
): GridFit {
  const grid = fitGrid(hostWidth, hostHeight, cellWidth, cellHeight, limits)
  const slack = Math.max(0, hostHeight - grid.rows * cellHeight)
  const { topOffset, bottomOffset } = distributeSlack(slack, dpr)
  return { ...grid, slack, topOffset, bottomOffset }
}

/** 终端绘制区四边内边距（CSS 像素）。 */
export interface PaddingInsets {
  left: number
  right: number
  top: number
  bottom: number
}

/** 扣除 padding 之后的网格几何（偏移均为相对宿主的 CSS 像素）。 */
export interface GridPaddingFit extends GridFit {
  /** 网格左上角在宿主里的横坐标（= left padding）。 */
  leftOffset: number
  /** 网格左上角在宿主里的纵坐标（= top padding + 余量分摊的上偏移）。 */
  topOffset: number
  /** 网格底边到宿主底边的总距离（= bottom padding + 余量分摊的下偏移）。 */
  bottomOffset: number
  /** 扣除左右 padding 后的可用宽度。 */
  contentWidth: number
  /** 扣除上下 padding 后的可用高度。 */
  contentHeight: number
}

/** 把单个 padding 值归一成非负有限数（非法值按 0）。 */
function normalizePaddingValue(value: number): number {
  const n = Number(value)
  if (!Number.isFinite(n) || n < 0) return 0
  return n
}

/**
 * 按容器尺寸与四边 padding 算网格、并给出网格原点（D-R1 / D-R12）。
 *
 * 可用尺寸先扣掉 padding，再在剩余区域里按格尺寸切分并分摊上下余量；
 * `leftOffset` 直接等于左边距（横向仍靠左，余量留在右侧）。
 */
export function fitGridWithPadding(
  hostWidth: number,
  hostHeight: number,
  padding: Partial<PaddingInsets> | null | undefined,
  cellWidth: number,
  cellHeight: number,
  dpr: number,
  limits: Partial<GridLimits> = {},
): GridPaddingFit {
  const left = normalizePaddingValue(padding?.left ?? 0)
  const right = normalizePaddingValue(padding?.right ?? 0)
  const top = normalizePaddingValue(padding?.top ?? 0)
  const bottom = normalizePaddingValue(padding?.bottom ?? 0)
  const contentWidth = Math.max(0, (Number(hostWidth) || 0) - left - right)
  const contentHeight = Math.max(0, (Number(hostHeight) || 0) - top - bottom)
  const fit = fitGridWithSlack(contentWidth, contentHeight, cellWidth, cellHeight, dpr, limits)
  return {
    ...fit,
    leftOffset: left,
    topOffset: top + fit.topOffset,
    bottomOffset: bottom + fit.bottomOffset,
    contentWidth,
    contentHeight,
  }
}

/** 网格约束。 */
export interface GridLimits {
  /** 最少列数（容器太小时不低于它）。 */
  minCols: number
  /** 最少行数。 */
  minRows: number
  /** 容器没有尺寸时的兜底列数。 */
  fallbackCols: number
  /** 容器没有尺寸时的兜底行数。 */
  fallbackRows: number
}

/** 网格约束的缺省值。 */
export const DEFAULT_GRID_LIMITS: GridLimits = {
  minCols: 20,
  minRows: 5,
  fallbackCols: 80,
  fallbackRows: 24,
}

/**
 * 按容器尺寸算列数 / 行数。
 *
 * 列数 = floor(容器宽 ÷ 格宽)，行数 = floor(容器高 ÷ 格高)；
 * 容器没有尺寸（还没布局 / 被隐藏）→ 用兜底行列。
 *
 * @param hostWidth  容器宽（CSS 像素）
 * @param hostHeight 容器高（CSS 像素）
 * @param cellWidth  格宽（CSS 像素）
 * @param cellHeight 格高（CSS 像素）
 * @param limits     约束（缺省见 {@link DEFAULT_GRID_LIMITS}）
 */
export function fitGrid(
  hostWidth: number,
  hostHeight: number,
  cellWidth: number,
  cellHeight: number,
  limits: Partial<GridLimits> = {},
): { cols: number; rows: number } {
  const minCols = limits.minCols ?? DEFAULT_GRID_LIMITS.minCols
  const minRows = limits.minRows ?? DEFAULT_GRID_LIMITS.minRows
  const fallbackCols = limits.fallbackCols ?? DEFAULT_GRID_LIMITS.fallbackCols
  const fallbackRows = limits.fallbackRows ?? DEFAULT_GRID_LIMITS.fallbackRows
  const cols = Math.floor(hostWidth / cellWidth)
  const rows = Math.floor(hostHeight / cellHeight)
  return {
    cols: cols > 0 ? Math.max(minCols, cols) : fallbackCols,
    rows: rows > 0 ? Math.max(minRows, rows) : fallbackRows,
  }
}

/** canvas 的尺寸。 */
export interface CanvasSizes {
  /** CSS 尺寸（像素）—— 固定为整格尺寸。 */
  cssWidth: number
  cssHeight: number
  /** 内部分辨率（像素）—— CSS 尺寸 × dpr。 */
  internalWidth: number
  internalHeight: number
}
/**
 * 算 canvas 的 CSS 尺寸与内部分辨率（D-R1）。
 *
 * **CSS 尺寸固定为整格尺寸**（不足一格留白，露容器底色），
 * **内部分辨率 = CSS × dpr** → 两边严格成比例 → 浏览器不会整体拉伸。
 *
 * @param cols       列数
 * @param rows       行数
 * @param cellWidth  格宽（CSS 像素）
 * @param cellHeight 格高（CSS 像素）
 * @param dpr        设备像素比
 */
export function canvasSizes(
  cols: number,
  rows: number,
  cellWidth: number,
  cellHeight: number,
  dpr: number,
): CanvasSizes {
  const cssWidth = Math.max(1, Math.round(cols * cellWidth))
  const cssHeight = Math.max(1, Math.round(rows * cellHeight))
  return {
    cssWidth,
    cssHeight,
    internalWidth: Math.max(1, Math.round(cssWidth * dpr)),
    internalHeight: Math.max(1, Math.round(cssHeight * dpr)),
  }
}
