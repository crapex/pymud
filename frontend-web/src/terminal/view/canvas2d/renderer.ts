// Canvas2D 渲染器（§4.5 的 V1 实现）。
//
// 只做**最小形态**（M1）：单视口、按 cell 绘制、宽字符占 2 格。
// 四象限的宽度裁决（往宽/往窄回落、ink 越界处理）在 M2 接上 ——
// 届时「字形往哪儿落」由 width 层决定，本文件只负责执行绘制指令。
//
// **P1 的修复落在这里**（渲染层规范 v0.2 §4 P1）：M1 的执行器只
// `ctx.fillText(op.text, x, y)`，**不读 `op.style` 的 fg/bg、不设 `fillStyle`**
// → 所有文字同色（黑），ANSI 颜色也被丢掉。现在：
//   · 前景色按 cell 的 `style.fg` 解析（调色板索引 / 真彩 / 无色→主题前景）；
//   · 背景色按**连续同色区间**铺（逐格铺会出接缝）；
//   · 属性（bold / italic / underline / inverse / faint / invisible…）生效。
//
// 本文件属于终端内核（src/terminal/），**不 import Vue**。

import { buildRowOps, buildTextRuns, type TextRun } from '../renderOps.ts'
import type {
  RenderFrame,
  RendererMetrics,
  RowRange,
  TerminalRenderer,
  ViewportProjection,
} from '../renderer.ts'
import {
  DEFAULT_TERMINAL_THEME,
  palette256Color,
  resolveCellColors,
  resolveStyleColor,
  withAlpha,
  type TerminalTheme,
} from './palette.ts'
import { planCell, fontSpecFor, type CellPlan } from './cell.ts'
import { cssFontFamily, DEFAULT_NARROW_FONT, DEFAULT_WIDE_FONT } from './fontSpec.ts'
import {
  BLINK_PERIOD_MS,
  blinkAppearance,
  createBlinkClock,
  type BlinkMode,
} from './blink.ts'
import {
  boldUsesFace,
  DEFAULT_BOLD_MODE,
  DEFAULT_ITALIC_MODE,
  italicUsesFace,
  normalizeBoldMode,
  normalizeItalicMode,
  type BoldMode,
  type ItalicMode,
} from './styleModes.ts'
import {
  alignCellWidthToDevicePixels,
  baselineOffsetFor,
  isAlignedCellWidth,
  letterSpacingFor,
  measureCellWidth,
  measureFontMetrics,
  type FontMetrics,
} from './geometry.ts'
import type { CellStyle } from '../../core/bindings/style.ts'
import type { RenderOp } from '../renderOps.ts'
import type { EngineRow } from '../../core/engine.ts'

/**
 * 触发器标记的颜色（M5 S5.4）。
 *
 * ⚠️ **ANSI 220**（亮黄）—— 与 v1 实时终端的 `38;5;220` 同一口径。
 */
const TRIGGER_MARK_COLOR = palette256Color(220) ?? '#d7af00'

/**
 * 触发器标记的**字形**（D29）—— ⚡（U+26A1）。
 *
 * ⚠️ 与**回放页的行首标记槽**同一个字符（`utils/replayRender.js` 的标记槽）
 * → 两个界面的触发标记观感一致。
 */
const TRIGGER_MARK_GLYPH = '\u26A1'

/** Canvas2D 渲染器的配置。 */
export interface Canvas2DOptions {
  cols: number
  rows: number
  /** 单格宽度（像素）。 */
  cellWidth: number
  /** 单格高度（像素）。 */
  cellHeight: number
  /**
   * 当前绘制字体（族名或**字体栈**）。
   *
   * 既是「普通字的绘制字体」，也是四象限裁决里的 **currentFont 角色**
   * （量的是这个字体里该字形的宽度）。
   */
  fontFamily: string
  fontSize: number
  /** 设备像素比（M2 起用于高清绘制）。 */
  dpr?: number
  /**
   * 主题（16 色板 + 前景 / 背景 / 光标 / 选区）。
   *
   * 形状与 xterm.js 的 `ITheme` 一致 → v1 的 `resolveTheme()` 的产物**直接可用**。
   * 缺省用内核默认主题（仅兜底；业务侧总是把自己的主题传进来）。
   */
  theme?: TerminalTheme
  /**
   * 「往宽回落」的目标字体（族名或字体栈）。
   *
   * 口径：框线 / 块元素**原生 2 格**的宽体（专文 §7.2.4(6.1)）。
   * 缺省 {@link DEFAULT_WIDE_FONT}。
   */
  defaultFont?: string
  /**
   * 「往窄回落」的目标字体（族名或字体栈）。
   *
   * 缺省 {@link DEFAULT_NARROW_FONT}。
   */
  fallbackFont?: string
  /**
   * 终端内是否画光标（`terminal.show_cursor`，默认 **false**）。
   *
   * ⚠️ 本项目的终端是**只读显示面**（输入与光标都在外部组件）→ **不画光标是
   *   设计决定**（与 xterm.js 不同是刻意的，渲染层规范 §12.5）。
   *   → 缺省 false；「画光标」的绘制分支见 {@link createCanvas2DRenderer} 的 TODO。
   */
  showCursor?: boolean
  /**
   * 闪烁（SGR 5/6）的**视觉形态**（M5 S5.1）。
   *
   * 缺省 `inverse`（前景/背景互换）—— 与后端配置项 `terminal.blink_mode` 的缺省一致。
   */
  blinkMode?: BlinkMode
  /** 粗体显示形态（terminal.bold_mode；缺省亮色 + 粗体）。 */
  boldMode?: BoldMode
  /** 斜体显示形态（terminal.italic_mode；缺省斜体）。 */
  italicMode?: ItalicMode
}

/** 调色板（索引 → CSS 颜色）。 */
export type Palette = Record<number, string>

/**
 * 一段**闪烁**的绘制记录（M5 S5.1）。
 *
 * 相位切换时要**只重画闪烁的那几格** → 引擎的脏行机制不知道这件事（引擎没有
 * 「闪烁」概念）→ 渲染器自己留一份「这些格子该怎么画」的记录。
 */
interface BlinkOp {
  /** 段起点 x（CSS 像素）。 */
  x: number
  /** 该段的行顶 y（CSS 像素）—— 同时用作 map 的键。 */
  rowTop: number
  /** 基线 y（CSS 像素）。 */
  baselineY: number
  /** 段文本。 */
  text: string
  /** 段占的像素宽（用于铺底）。 */
  width: number
  /** 绘制计划（字体族 / 字形偏移 / 跨度）。 */
  plan: CellPlan
  /** **亮相位**的前景色。 */
  fg: string
  /** **亮相位**的背景色。 */
  bg: string
  /** faint 属性（前景色要半透明）。 */
  faint: boolean
  /** 该段里被选区覆盖的横向区间（`null` = 未被选中）—— 重画时保留选区高亮。 */
  selected: { x: number; width: number } | null
}

/**
 * 创建 Canvas2D 渲染器。
 *
 * @param ctx   目标 2D 上下文
 * @param options 尺寸与字体配置
 */
export function createCanvas2DRenderer(
  ctx: CanvasRenderingContext2D,
  options: Canvas2DOptions,
): TerminalRenderer {
  let cols = options.cols
  let rows = options.rows
  let dpr = options.dpr ?? 1
  let cellWidth = options.cellWidth
  let cellHeight = options.cellHeight
  let theme: TerminalTheme = options.theme ?? DEFAULT_TERMINAL_THEME
  let disposed = false

  let fontSize = options.fontSize
  /**
   * 终端内是否画光标（`terminal.show_cursor`，默认 **false**）。
   *
   * ⚠️ 缺省 false = **不画**（设计决定，渲染层规范 D-R11 / §12.5）→
   *   「画光标」的分支目前是 TODO（见 {@link render} 里的说明）。
   */
  const showCursor = options.showCursor ?? false
  /**
   * 闪烁的**视觉形态**（M5 S5.1）—— 可热更新（配置页改了就生效）。
   *
   * 缺省 `inverse`（前景/背景互换）—— 与后端 `terminal.blink_mode` 的缺省一致。
   */
  let blinkMode: BlinkMode = options.blinkMode ?? 'inverse'
  /** 粗体 / 斜体显示形态（config 热更新）。 */
  let boldMode: BoldMode = normalizeBoldMode(options.boldMode ?? DEFAULT_BOLD_MODE)
  let italicMode: ItalicMode = normalizeItalicMode(options.italicMode ?? DEFAULT_ITALIC_MODE)
  /**
   * 当前相位（`true` = **暗相位**）。
   *
   * 亮相位 = 按 cell 原本的样式画；暗相位 = 按 {@link blinkAppearance} 的形态画。
   */
  let blinkDark = false
  /**
   * 待重画的**闪烁段**（键 = 该段的行顶 y）。
   *
   * ⚠️ **为什么渲染器要自己记**：引擎的脏行机制只认「内容变了」，
   *   **相位变化不是内容变化** → 引擎不会把闪烁的行标脏 → 没人通知渲染器重画。
   *   → 渲染器自己留一份「这些格子该怎么画」，相位切换时只重画它们
   *   （不必整屏重画）。
   *
   * 键用**行顶 y**（不是行号）：分屏时上下两块行号空间不同、但 y 不重叠 ✓。
   */
  const blinkOps = new Map<number, BlinkOp[]>()
  /** 三套字体角色（专文 §7.2.4(6.1)）：当前 / 往宽回落 / 往窄回落。 */
  let currentFont = options.fontFamily
  const wideFont = options.defaultFont ?? DEFAULT_WIDE_FONT
  const narrowFont = options.fallbackFont ?? DEFAULT_NARROW_FONT

  /**
   * **是否需要整屏重绘**（S-A3 的全量 / 增量开关）。
   *
   * 脏行增量重绘的前提是「画布上已有的像素是可信的」—— 一旦有**画布之外**
   * 的因素变了（主题 / 字体 / 字号 / 格子尺寸 / 视口矩形），旧像素就不可信
   * → 必须整屏重画（D-R10）。
   *
   * 初值 `true`：渲染器刚建好时画布上**什么都没有** → 首帧必须全量。
   */
  let fullRedraw = true

  /**
   * **上一次**赋给 `ctx.font` 的字体串（S-A2）。
   *
   * `ctx.font = ...` 每次都要让浏览器重新解析一遍 CSS font shorthand →
   * 同值重复赋值是纯浪费。缓存它 → 只有**变了**才赋值。
   *
   * ⚠️ 换字体 / 换字号 → 缓存必须失效（否则会拿旧字体串去比）。
   */
  let lastFont: string | null = null

  /** 设 `ctx.font`（只在字体串真的变了时才赋）。 */
  const setFont = (spec: string): void => {
    if (lastFont === spec) return
    ctx.font = spec
    lastFont = spec
  }

  /** 字体度量的缓存（键 = 字体 + 字号）。 */
  let metricsCache: { key: string; metrics: FontMetrics; baseAdvance: number } | null = null

  /**
   * 当前字体的行框度量（ascent / descent）—— **行内保守值**（D-R5）。
   *
   * ⚠️ **本轮保守值只取主字体行框**（用户裁定 2026-12-23）：行内还会用到
   *   往宽回落的目标字体 → 它的行框可能比主字体大 → 取它作保守值会把
   *   **格高下限**抬得过高（可见行数更少）→ 本轮不取。
   *   ⚠️ **v1.9（2026-12-25）起**：目标字体是**合并字体 PymudMono SC**
   *     （行框与主字体**同源**，都是 1.25em）→ 默认情形下**不再有跨字体的
   *     基线差**；只有用户自选字体（行框更大）时才会出现（历史实测 ≈1.34px）。
   *
   * 换字体 / 换字号 → 缓存失效 → 重量（基线随之改变）。
   */
  const metricsOf = (): FontMetrics => {
    const key = `${currentFont}|${fontSize}`
    if (!metricsCache || metricsCache.key !== key) {
      metricsCache = {
        key,
        metrics: measureFontMetrics(currentFont, fontSize),
        // D-R8 的基准 advance（'M' 的实测 advance）—— 与度量同一次缓存。
        baseAdvance: measureCellWidth(currentFont, fontSize),
      }
    }
    return metricsCache.metrics
  }

  /**
   * 当前字体的**基准 advance**（'M' 的实测 advance，CSS 像素）。
   *
   * D-R8：格距 = **对齐后**的 advance → 字距修正 = 格距 − 基准 advance。
   */
  const baseAdvanceOf = (): number => {
    const key = `${currentFont}|${fontSize}`
    if (!metricsCache || metricsCache.key !== key) metricsOf()
    return metricsCache?.baseAdvance ?? 0
  }

  /**
   * 一个 cell 的**实际背景色**。
   *
   * ⚠️ 必须走 `resolveCellColors`：inverse 的语义是「前景与背景互换」，
   * 直接拿 `style.bg` 解析会让 inverse 的背景仍是原背景色 → 前后景色不对。
   */
  const bgOf = (cell: EngineRow['cells'][number]): string =>
    resolveCellColors(cell.style, theme, boldMode).bg

  /**
   * 铺这一行的背景。
   *
   * ① 先把**整行**铺成主题背景色 —— 顺带把上一帧的残迹擦掉；
   * ② 再把「背景色 ≠ 主题背景色」的**连续同色区间**各铺一段。
   *    逐格铺会出接缝（相邻两格各画一次 → 边界抗锯齿叠出亮线）。
   *
   * ⚠️ **整行都要铺**（哪怕这一行一个 cell 都没有）：增量重绘时只画脏行，
   *   脏行的底色没铺 → 上一帧的残迹会留在这一行（S-A3）。
   */
  const paintBackgroundRuns = (
    row: EngineRow,
    rowTop: number,
    xOffset: number,
    width: number,
  ): void => {
    const cells = row.cells
    ctx.fillStyle = theme.background
    ctx.fillRect(xOffset, rowTop, width, cellHeight)
    if (cells.length === 0) return

    let start = 0
    let current = bgOf(cells[0] as EngineRow['cells'][number])
    for (let i = 1; i <= cells.length; i += 1) {
      const next = i < cells.length ? bgOf(cells[i] as EngineRow['cells'][number]) : null
      if (next !== current) {
        if (current !== theme.background) {
          ctx.fillStyle = current
          ctx.fillRect(
            xOffset + start * cellWidth,
            rowTop,
            (i - start) * cellWidth,
            cellHeight,
          )
        }
        start = i
        if (next !== null) current = next
      }
    }
  }

  /**
   * 把**整块画布**铺成主题背景色。
   *
   * **为什么必须铺整块**（2026-12-23 人工验收）：
   *   可见画布的 2D 上下文用 `alpha: false`（S-A4）→ 画布**不透明** →
   *   **初始内容是纯黑**。而：
   *   · **分屏**：分隔线占网格中的一整行（D-R13）→ 它既不在上半屏的矩形里、
   *     也不在下半屏的矩形里（两块紧邻）→ 只铺「视口矩形」的话，
   *     **这一行没人铺** → 那一条是**黑带**（不是主题背景色）；
   *   · **改尺寸**：`canvas.width = …` 会**清空**画布 → 清空后是纯黑 →
   *     在下一帧重画之前会露一次黑。
   *   → 先铺整块 → 这两种黑都不再出现。
   *
   * **尺寸用 `ceil`**：画布的 CSS 尺寸是 `round(cols × cellWidth)`（D-R1）
   * → 向上取整才能**盖满**（差的那半像素也是黑）。
   *
   * ⚠️ **单视口（连续模式）的增量路径不能铺整块** —— 增量重绘只画脏行，
   *   铺整块会把上一帧的像素全擦掉（S-A3 的增量优化就废了）。
   *   → 本函数只在「整屏重画」语义下调用（多视口路径 / 建器 / 改尺寸）。
   */
  const paintCanvasBackground = (): void => {
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.fillStyle = theme.background
    ctx.fillRect(0, 0, Math.ceil(cols * cellWidth), Math.ceil(rows * cellHeight))
  }

  /**
   * 把一整块矩形铺成主题背景色。
   *
   * 视口级铺底：**分区渲染时**视口矩形要先整体铺一遍 —— 视口里可能有空行
   * （`cells.length === 0` → 行级铺底会跳过）→ 不整体铺就会留着上一帧的残迹。
   */
  const paintBackground = (
    x: number,
    y: number,
    width: number,
    height: number,
  ): void => {
    ctx.fillStyle = theme.background
    ctx.fillRect(x, y, width, height)
  }

  /** 画一条装饰线（下划线 / 删除线 / 上划线）。 */
  const drawLine = (
    style: CellStyle,
    x: number,
    y: number,
    width: number,
    fallback: string,
    useUnderlineColor: boolean,
  ): void => {
    ctx.fillStyle =
      useUnderlineColor && style.underlineColor.tag !== 0
        ? resolveStyleColor(style.underlineColor, theme, fallback)
        : fallback
    ctx.fillRect(x, y, width, Math.max(1, Math.round(fontSize / 12)))
  }

  /**
   * 这一格的**字距修正**（CSS px）—— D-R8。
   *
   * 浏览器排版时按字体的**自然 advance** 推进；格距（格宽）是**对齐后**的
   * advance → 两者差一点点 → 用 `ctx.letterSpacing` 补上 → 字形严丝合缝。
   *
   * ⚠️ **返回 `null` = 这一格不能与任何邻居合并**（逐格画、字距修正 0）：
   *   · 自然 advance **未知**（往窄回落字体没量过）；
   *   · 格宽被「**格宽倍数**」放大过 → 拉伸字形会把字撑肥（倍数要的是
   *     「格与格之间更松」，不是「字更宽」）；
   *   · 修正量超出容差（字体不是等宽的 → 拉伸字距会让字与格子对不上）。
   */
  const letterSpacingOf = (plan: CellPlan, span: number): number | null => {
    if (plan.advanceCells === null) return null
    const aligned = alignCellWidthToDevicePixels(baseAdvanceOf(), dpr)
    if (!isAlignedCellWidth(cellWidth, aligned)) return null
    const spacing = letterSpacingFor(cellWidth, plan.advanceCells * cellWidth, span, dpr)
    if (spacing === null) return null
    // 归一到**千分之一像素**（测量噪声不该把一段拆成两段；但要比设备像素细 ——
    // 字距修正本来就是**亚设备像素**的量）
    return Math.round(spacing * 1000) / 1000
  }

  /**
   * 算一个格子的**合并键**（S-A1）。
   *
   * 键 = 「画出来完全一样」的全部判据：
   *   · **四象限裁决结果** —— 最终字体族 + 水平偏移（`dxCells`）。
   *     ⚠️ 必须取 `planCell()` 的输出，**不是**原始 `RenderOp.style`：
   *     「往宽回落」的框线与相邻文字虽然样式相同，绘制字体却不同 →
   *     并进同一个 run → 框线位置错。
   *   · 前景色 / faint（进 `ctx.fillStyle`）—— ⚠️ **bold 的亮色映射**（D-R6）
   *     也在这一项里体现（bold 的普通色前景 → 亮色槽位 → 颜色不同 → 不并段）。
   *   · 装饰线：下划线 / 删除线 / 上划线（各自独立画 → 也要一致）。
   *   · **下划线颜色** —— 下划线是整段一条线，颜色必须一致。
   *   · **字距修正**（D-R8，进 `ctx.letterSpacing`）—— 修正量不同 → 不能并成一段。
   *   · blink —— 当前渲染层未实现闪烁（无视觉差异），但**先钉进键**：
   *     将来做闪烁动画时，同一段里的格子必须一起闪。
   *
   * ⚠️ **粗 / 斜要进键**（D-R6 v1.8）：合并字体有了**真 700 / italic face**
   *   → 粗体格的字形与常规格**不一样** → 必须分开成两段，否则整段用同一个
   *   font 串画 → 粗体不粗。
   *   （D-R6 修订前是「不进键」—— 那时绘制不合成粗体 → 字形完全一样 →
   *   只有颜色可能不同（bold 的亮色映射）→ 由前景色那一项区分 ✓。）
   *
   * **返回 `null` = 这一格不能与任何邻居合并**（独立成段）：
   *   · `invisible` —— 字不画；它仍占着列 → 两侧的格子**不相邻**，
   *     合并会让后面的字符整体左移一格。
   *   · **字距修正不可用**（见 {@link letterSpacingOf}）—— 合并的前提是
   *     「浏览器按自然 advance 推进 → 落点与逐格绘制逐像素相同」，
   *     修正不可用时这条前提不成立。
   */
  const mergeKeyOf = (op: RenderOp, plan: CellPlan): string | null => {
    const style = op.style
    if (style.flags.invisible) return null
    const spacing = letterSpacingOf(plan, op.columns)
    if (spacing === null) return null
    const colors = resolveCellColors(style, theme, boldMode)
    const fg = style.flags.faint ? withAlpha(colors.fg, 0.5) : colors.fg
    return [
      plan.fontFamily,
      plan.dxCells,
      // 粗 / 斜（D-R6 v1.8）：字形不同 → 不能并段
      plan.bold ? 'b' : '-',
      plan.italic ? 'i' : '-',
      fg,
      style.flags.underline ? 'u' : '-',
      style.flags.strikethrough ? 's' : '-',
      style.flags.overline ? 'o' : '-',
      style.flags.blink ? 'k' : '-',
      // 字距修正（D-R8）
      spacing,
      // 下划线颜色（只有画下划线时才影响画面）
      style.flags.underline ? resolveStyleColor(style.underlineColor, theme, colors.fg) : '',
    ].join('|')
  }

  /**
   * 画**一段**（run）绘制指令 —— S-A1 的核心。
   *
   * 一段 = 一串相邻且「画出来完全一样」的格子 → **一次 `fillText`**。
   *
   * ⚠️ **落点必须与逐格绘制一致**：浏览器把整段文本当成一个字符串排版，
   * 逐字按字体的自然 advance 推进 → 只有当每个字的 advance 正好等于
   * 它占的格数 × 格宽（见 {@link mergeKeyOf} 的校验），合并后的落点才
   * 与逐格绘制逐像素相同。
   */
  const drawRun = (
    run: TextRun,
    plan: CellPlan,
    rowTop: number,
    baselineOffset: number,
    xOffset: number,
    selection: { startX: number; endX: number } | null,
  ): void => {
    const style = run.style
    // invisible：字不画（背景照铺 —— 背景是按 cell 铺的，与字无关）
    if (style.flags.invisible) return
    const colors = resolveCellColors(style, theme, boldMode)

    const x = xOffset + run.column * cellWidth
    const y = rowTop + baselineOffset
    const width = run.columns * cellWidth
    // 该段与选区相交的横向区间（列坐标 → 像素）—— 闪烁段重画/铺底时不能把它盖掉
    const overlapStart = selection ? Math.max(selection.startX, run.column) : 0
    const overlapEnd = selection
      ? Math.min(selection.endX, run.column + run.columns - 1)
      : -1
    const selectedRect =
      selection && overlapEnd >= overlapStart
        ? {
            x: xOffset + overlapStart * cellWidth,
            width: (overlapEnd - overlapStart + 1) * cellWidth,
          }
        : null

    // ⚠️ **暗相位形态只对闪烁格生效**（D14）：普通格按原本样式画 ——
    //   若对所有 run 套用暗相位形态，暗相位期间重绘会把普通格画成
    //   「前景色 == 背景色」（`inverse`）或干脆不画（`hidden`）→ 偶发不可见。
    const isBlink = style.flags.blink
    const appearance = isBlink
      ? blinkAppearance(
          blinkMode,
          blinkDark ? 'off' : 'on',
          { fg: colors.fg, bg: colors.bg },
          theme.background,
        )
      : { fg: colors.fg, bg: colors.bg, visible: true }

    // 闪烁段：留一份记录，供相位切换时**只重画这几格**（引擎的脏行机制不认闪烁）。
    if (isBlink) {
      // ⚠️ 暗相位整帧重绘时也要铺闪烁段自己的底色（与 `repaintBlinkOps` 同口径）——
      //   行级铺底铺的是 cell 原本的 bg，`inverse` 下文字色 = 原 bg → 会不可见。
      if (blinkDark && appearance.bg !== colors.bg) {
        ctx.fillStyle = appearance.bg
        ctx.fillRect(x, rowTop, width, cellHeight)
        // 选区高亮在行级铺底之后、本次闪烁铺底之后都要保持可见
        if (selectedRect) {
          ctx.fillStyle = theme.selectionBackground
          ctx.fillRect(selectedRect.x, rowTop, selectedRect.width, cellHeight)
        }
      }
      const ops = blinkOps.get(rowTop) ?? []
      ops.push({
        x,
        rowTop,
        baselineY: y,
        text: run.text,
        width,
        plan,
        fg: colors.fg,
        bg: colors.bg,
        faint: style.flags.faint,
        selected: selectedRect,
      })
      blinkOps.set(rowTop, ops)
    }

    // 暗相位的 `hidden` 形态：**不画字**（背景照铺 → 由行级铺底负责）。
    if (appearance.visible) {
      ctx.fillStyle = style.flags.faint ? withAlpha(appearance.fg, 0.5) : appearance.fg
      setFont(fontSpecFor(plan))
      // ⚠️ **字距修正**（D-R8）：浏览器按字体的**自然 advance** 推进 →
      //   差的那一点点用 `ctx.letterSpacing` 补上 → 字形严丝合缝。
      //   不可用时补 0（那一格是**逐格画**的 → 字距不影响它的落点）。
      ctx.letterSpacing = `${letterSpacingOf(plan, plan.span) ?? 0}px`
      ctx.textBaseline = 'alphabetic'
      ctx.textAlign = 'left'
      ctx.fillText(run.text, x + plan.dxPixels, y)
    }

    const underlineOffset = Math.max(1, Math.round(fontSize * 0.12))
    const strikeOffset = Math.max(1, Math.round(fontSize * 0.25))
    if (style.flags.underline) {
      drawLine(style, x, y + underlineOffset, width, colors.fg, true)
    }
    if (style.flags.strikethrough) {
      drawLine(style, x, y - strikeOffset, width, colors.fg, false)
    }
    if (style.flags.overline) {
      drawLine(style, x, rowTop + 1, width, colors.fg, false)
    }
  }

  /**
   * **重画所有闪烁段**（相位切换时调用）。
   *
   * ⚠️ **只重画闪烁的那几格** —— 引擎的脏行机制不认「相位变了」→ 没人通知
   *   渲染器整屏重画 → 这里自己画（引擎的整屏重画会把闪烁段也重画一遍，
   *   但那是**浪费**：整屏 24×80 格 vs 闪烁的那几格）。
   */
  const repaintBlinkOps = (): void => {
    if (blinkOps.size === 0) return
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    for (const ops of blinkOps.values()) {
      for (const op of ops) {
        const appearance = blinkAppearance(
          blinkMode,
          blinkDark ? 'off' : 'on',
          { fg: op.fg, bg: op.bg },
          theme.background,
        )
        // 背景：按当前相位的底色铺这一段（亮相位时与行级铺底同色 → 无副作用）
        ctx.fillStyle = appearance.bg
        ctx.fillRect(op.x, op.rowTop, op.width, cellHeight)
        // ⚠️ 选区高亮必须在闪烁底色之后重铺（否则相位切换会把高亮擦掉，
        //   看起来像「选中后闪烁就退出选中了」）
        if (op.selected) {
          ctx.fillStyle = theme.selectionBackground
          ctx.fillRect(op.selected.x, op.rowTop, op.selected.width, cellHeight)
        }
        if (!appearance.visible) continue
        ctx.fillStyle = op.faint ? withAlpha(appearance.fg, 0.5) : appearance.fg
        setFont(fontSpecFor(op.plan))
        ctx.letterSpacing = `${letterSpacingOf(op.plan, op.plan.span) ?? 0}px`
        ctx.textBaseline = 'alphabetic'
        ctx.textAlign = 'left'
        ctx.fillText(op.text, op.x + op.plan.dxPixels, op.baselineY)
      }
    }
  }

  /**
   * 相位计时器（**只推进相位**，重画由 {@link repaintBlinkOps} 做）。
   *
   * ⚠️ **画面上没有闪烁 cell 时不跑** → 没有闪烁的终端不做无谓的定时重画。
   */
  const blinkClock = createBlinkClock(BLINK_PERIOD_MS, () => {
    blinkDark = !blinkDark
    repaintBlinkOps()
  })

  /**
   * 作废全部闪烁记录并停表（D27）。
   *
   * ⚠️ **为什么必须显式清**：`blinkOps` 以画布 y 为键，只有 `drawRowContent()`
   *   画到某个 y 时才会 `delete` 旧键 —— 一旦整屏重绘 / 多视口布局变化 /
   *   `resize()` 换格高，某些旧 y 再也不会被画到，旧记录就会一直留着；相位
   *   计时器随后以**陈旧坐标**重画旧闪烁段 → 画面多出闪烁行并覆盖其它文本。
   *   → 凡是「整屏语义」的路径（全量重绘 / 多视口每帧 / 几何或样式变更）都
   *   必须先把旧记录作废，再由当前帧重画时重新登记。
   */
  const discardBlinkOps = (): void => {
    blinkOps.clear()
    blinkClock.stop()
  }

  /**
   * 画**触发器标记**（M5 S5.4 / D29）—— 行的**装饰**，不占文本列。
   *
   * ⚠️ **画 ⚡ 字形**（2026-12-24，D29）：原先画的是**画布路径的小三角** ——
   *   理由是「画布走受控等宽字体栈 → ⚡（U+26A1，EAW=W，2 格）落不到字体里 →
   *   豆腐块」。**真浏览器实测推翻了这个前提**（Chromium + PymudMono /
   *   Noto Sans Mono CJK SC 两套栈）：⚡ **能正常渲染**，且渲染出来就是
   *   熟悉的锯齿闪电（墨迹与私用区缺字方框**形状不同** → 不是豆腐块）。
   *   → 改画字形：与**回放页行首标记槽**是同一个字符 → 两个界面观感一致。
   *
   * ⚠️ **位置 = 行的最后一格**（与 v1 实时终端同口径：`computeMarkLayout` 的
   *   `left = originX + (cols - 1) * cellW`）→ 标记浮在行尾，不挤正文。
   *
   * ⚠️ **字号 = 终端正文字号**（`fontSize`）：⚡ 的墨迹约 0.47em 宽 → 正好
   *   装进 0.5em 宽的格子 → **末列的标记不会被画布右缘裁掉**（画得再大就
   *   会越界 → 被裁成半个 ⚡）。
   */
  const drawTriggerMark = (x: number, y: number, width: number, height: number): void => {
    // ⚠️ **保存 / 恢复绘制状态**：字体串缓存（`lastFont`）与画布状态必须
    //   **同步** —— `restore()` 把字体退回保存前那个，而缓存若不同步，下一次
    //   `setFont()` 会以为「字体没变」而**跳过赋值**（第二个标记就画错字体）。
    const previousFont = lastFont
    ctx.save()
    ctx.fillStyle = TRIGGER_MARK_COLOR
    // ⚠️ 用**往宽回落**的字体栈（与引擎绘制一个 ⚡ 格时同一套）→ 观感一致。
    setFont(`${fontSize}px ${cssFontFamily(wideFont)}`)
    ctx.textAlign = 'center'
    ctx.textBaseline = 'middle'
    ctx.fillText(TRIGGER_MARK_GLYPH, x + width / 2, y + height / 2)
    ctx.restore()
    lastFont = previousFont
  }

  /**
   * 画一整行的内容（背景 + 文字）。
   *
   * S-A1：文字按「合并段」绘制 —— 一行 20 个同属性 ASCII → **1 次** `fillText`。
   */
  const drawRowContent = (
    row: EngineRow,
    rowTop: number,
    xOffset: number,
    width: number,
    baselineOffset: number,
  ): void => {
    // ⚠️ **这一行的闪烁记录先作废**（M5 S5.1）：该行马上要重画 →
    //   旧记录（上一版内容）留着会在相位切换时**画出已经不在那里的字**。
    //   → 画完这一行再由 drawRun 追加新记录。
    blinkOps.delete(rowTop)
    paintBackgroundRuns(row, rowTop, xOffset, width)
    // ⚠️ **选区高亮**（M5 S5.2）：行内选区（引擎给的 `ROW_DATA_SELECTION`）
    //   → 该列区间铺**主题的高亮色**。
    //   ⚠️ 必须**在行背景之后、文字之前** → 高亮被文字压在上面（不然字看不清）。
    const selection = row.selection
      ? {
          startX: Math.max(0, row.selection.startX),
          endX: Math.min(cols - 1, row.selection.endX),
        }
      : null
    const activeSelection = selection && selection.endX >= selection.startX ? selection : null
    if (activeSelection) {
      ctx.fillStyle = theme.selectionBackground
      ctx.fillRect(
        xOffset + activeSelection.startX * cellWidth,
        rowTop,
        (activeSelection.endX - activeSelection.startX + 1) * cellWidth,
        cellHeight,
      )
    }
    const ops = buildRowOps(row)
    if (ops.length === 0) return

    // 先算每个格子的绘制计划与合并键
    // （`planCell()` 的字形测量带缓存 → 同一行重复字符几乎零成本）
    const plans = new Map<RenderOp, CellPlan>()
    const keys = new Map<RenderOp, string | null>()
    for (const op of ops) {
      const style = op.style
      const plan = planCell({
        ch: op.text,
        span: op.columns,
        cellWidth,
        fontSize,
        currentFont,
        defaultFont: wideFont,
        fallbackFont: narrowFont,
        bold: boldUsesFace(style.flags.bold, boldMode),
        italic: italicUsesFace(style.flags.italic, italicMode),
      })
      plans.set(op, plan)
      keys.set(op, mergeKeyOf(op, plan))
    }

    const runs = buildTextRuns(ops, (op) => keys.get(op) ?? null)
    for (const run of runs) {
      const first = run.ops[0]
      if (!first) continue
      const plan = plans.get(first)
      if (!plan) continue
      drawRun(run, plan, rowTop, baselineOffset, xOffset, activeSelection)
    }
  }

  return {
    resize(metrics: RendererMetrics): void {
      cols = metrics.cols
      rows = metrics.rows
      cellWidth = metrics.cellWidth
      cellHeight = metrics.cellHeight
      dpr = metrics.dpr
      // 格子尺寸变了 → 旧像素的位置全错（D-R10 ③）
      fullRedraw = true
      // ⚠️ **D27**：格高 / 宽度变了 → 旧 blink op 的 rowTop / baselineY 全部失效
      //   （例如格高 20→30 时行 2 从 y=40 变 y=60，旧键 y=40 再也不会被画到）
      //   → 不清的话相位计时器会拿旧坐标把旧闪烁文字画回来。
      discardBlinkOps()
      // ⚠️ **字体串缓存必须失效**（D13，2026-12-23 人工验收）：
      //   宿主改画布尺寸（`canvas.width = …`）会**复位 2D 上下文的绘制状态**
      //   （font → 浏览器缺省 `10px sans-serif`、fillStyle → `#000000`…）
      //   → 缓存的 `lastFont` 与上下文里**实际的字体**已经不一致
      //   → 不失效的话 `setFont()` 会认为「字体没变」→ **跳过 `ctx.font` 赋值**
      //   → 之后每一帧都用浏览器的缺省字体画字 → 字号、字宽（advance）、
      //     字距修正全错 → **字符的尺寸与位置都歪**（且要换字体才恢复）。
      //
      //   ⚠️ 这条浏览器行为本仓**早已记录在案**：`canvas2d/ink.ts` 改自己的
      //   离屏画布尺寸后，专门把 `ctx.font` 存回来再设回去 —— 同一个事实，
      //   两处处理（D13 就是这处漏了）。
      //
      //   ⚠️ **耦合**：宿主必须「先改画布尺寸、再调 `resize()`」（mount.ts 的
      //   `resize()` 就是这个顺序）→ 本方法被调用时，画布尺寸**一定**刚被改过。
      lastFont = null
      // ⚠️ **画布刚被改过尺寸**（`canvas.width = …` 会清空画布 → 变成纯黑）
      //   → 立刻铺一遍主题背景 → 下一帧重画之前不露黑（2026-12-23 人工验收）。
      paintCanvasBackground()
    },

    setTheme(next: TerminalTheme): void {
      theme = next
      // 换主题 → 旧主题的像素必须被覆盖（D-R10 ①）
      fullRedraw = true
      // ⚠️ **D27**：旧 op 记的是旧主题解析出的 fg/bg → 在下一帧整屏重画前
      //   若相位计时器先跳，会用旧配色把旧闪烁段画回去 → 一并作废。
      discardBlinkOps()
    },

    /**
     * 换闪烁的**视觉形态**（M5 S5.1）—— 配置页改了立即生效。
     *
     * ⚠️ 形态变了 → 已在画布上的闪烁段要按新形态重画 →
     *   置全量失效（下一帧整屏重画 → 闪烁段自然按新形态画）。
     */
    setBlinkMode(mode: BlinkMode): void {
      if (mode === blinkMode) return
      blinkMode = mode
      fullRedraw = true
      // ⚠️ **D27**：旧 op 在下一帧重画前可能被旧相位计时器按旧形态重画 → 作废。
      discardBlinkOps()
    },

    /** 换粗体显示形态（terminal.bold_mode）→ 整屏重画。 */
    setBoldMode(mode: BoldMode): void {
      const next = normalizeBoldMode(mode)
      if (next === boldMode) return
      boldMode = next
      fullRedraw = true
      discardBlinkOps()
    },

    /** 换斜体显示形态（terminal.italic_mode）→ 整屏重画。 */
    setItalicMode(mode: ItalicMode): void {
      const next = normalizeItalicMode(mode)
      if (next === italicMode) return
      italicMode = next
      fullRedraw = true
      discardBlinkOps()
    },

    setFont(fontFamily: string, nextFontSize: number): void {
      currentFont = fontFamily
      fontSize = nextFontSize
      metricsCache = null
      // ⚠️ 字体串变了 → S-A2 的缓存必须失效（否则会拿旧字体串去比 → 永不重设）
      lastFont = null
      // 换字体 / 换字号 → 格宽、基线、四象限角色全变（D-R10 ②）
      fullRedraw = true
      // ⚠️ **D27**：字号变了 → 旧 op 的 baselineY / 绘制计划全失效 → 作废。
      discardBlinkOps()
    },

    render(viewports: ViewportProjection[], frame: RenderFrame): void {
      if (disposed) return
      // ⚠️ 进入本帧时的全量标记（D27 的闪烁记录生命周期判定用）。
      const wasFullRedraw = fullRedraw

      // ⚠️ **TODO（D-R11 / S-B9）：画光标的分支** —— 实现时要做四件事：
      //   ① 在光标所在格画**主题的 cursor 色**（宽字符的占位尾格要一起处理）；
      //   ② 光标移动 / 闪烁 → **强制全量重绘**（D-R10 的第 ⑧ 类触发）；
      //   ③ 分屏下半屏：光标坐标是**引擎视口**的行号 → 要按该视口的行号空间换算；
      //   ④ 光标所在行的**旧像素**要擦掉（引擎 ABI 已保证：光标移动时**旧行 +
      //      新行**都进脏行集合 —— 真 WASM 实测）。
      //
      //   ⚠️ 输入已就绪：`showCursor`（配置面，本项默认 false）+ `frame.cursor`
      //   （引擎读回的视口坐标 / 可见性 / 闪烁 / 颜色）。
      //   本项目**默认不画光标**（终端是只读显示面）→ `showCursor` 为 false 时
      //   这里什么都不做（与 xterm.js 的差异是刻意的）。
      if (showCursor && frame.cursor?.visible) {
        // TODO（S-B9）：真正画光标 —— ① 在光标所在格画主题的 cursor 色（宽字符的
        //   占位尾格一起处理）；② 光标移动 / 闪烁 → 强制全量重绘（D-R10 第 ⑧ 类
        //   触发）；③ 分屏下半屏：光标坐标是引擎视口的行号 → 按该视口的行号空间
        //   换算；④ 旧行像素要擦掉（引擎 ABI 已保证旧行 + 新行都进脏行集合）。
      }

      // ⚠️ **绘制坐标按 CSS 像素**（D-R1）：canvas 的**内部分辨率** =
      // CSS 尺寸 × dpr，浏览器再把内部像素映射回 CSS 尺寸。
      // 这里用变换把坐标系整体放大 dpr 倍 → 后面所有绘制代码都写 CSS 像素，
      // 不用到处乘 dpr（乘漏一处就是「某一项被拉伸」）。
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
      ctx.textBaseline = 'alphabetic'
      ctx.textAlign = 'left'

      // ⚠️ 基线 = 格顶 + 「墨迹盒垂直居中」偏移（P6）：
      // 用格高中线会让 ASCII 的墨迹**顶出格顶**（实测顶到 −0.235em）。
      const baselineOffset = baselineOffsetFor(cellHeight, metricsOf())

      // ── 单视口（老用法）：`viewports` 为空 → 整帧从 originY 起画 ──────────
      if (viewports.length === 0) {
        // ⚠️ **D27**：整屏重绘时，当前帧里已消失的行不会被 `drawRowContent()`
        //   触达 → 其旧 blink op 必须在这里先整体作废（清空后由本帧重新登记）。
        //   ⚠️ **增量脏行渲染不能清**：未脏行的 op 仍在画面上有效（闪烁动画靠它）。
        if (wasFullRedraw) blinkOps.clear()
        for (const row of frame.rows) {
          const rowTop = frame.originY + row.index * cellHeight
          drawRowContent(row, rowTop, 0, cols * cellWidth, baselineOffset)
        }
        // ⚠️ **触发器标记**（M5 S5.4）：画在**文字之后**（标记浮在行尾）。
        //   行号空间 = 引擎的视口行号（与 `row.index` 同一空间）。
        //   ⚠️ **带 `viewport` 的标记不画在这里**（那是别的视口的行号空间，
        //     D18）—— 单视口模式下只有引擎这一套坐标。
        for (const mark of frame.marks ?? []) {
          if (mark.viewport !== undefined) continue
          const rowTop = frame.originY + mark.row * cellHeight
          drawTriggerMark(mark.column * cellWidth, rowTop, cellWidth, cellHeight)
        }
        fullRedraw = false
        // ⚠️ **相位计时器跟着画面走**（M5 S5.1）：画面上有闪烁 cell 才跑；
        //   没有 → 停掉（不做无谓的定时重画）。
        if (blinkOps.size > 0) blinkClock.start()
        else blinkClock.stop()
        return
      }

      // ── 多视口（分区渲染，专文 §5.5）─────────────────────────────────────
      // 每个视口：自己的行区间 + 自己的屏幕矩形 → 一个 canvas 上互不干扰。
      //
      // ⚠️ **先铺整块画布**：分屏时**分隔线占的那一整行**（D-R13）既不在上半屏
      //   的矩形里、也不在下半屏的矩形里 → 只铺视口矩形的话这一行没人铺
      //   → 画布不透明（`alpha: false`）→ 那一条是**纯黑**（2026-12-23 人工验收）。
      //
      // ⚠️ 多视口路径**恒为整屏重绘**（`mount.ts` 的 `readRowsForFrame('split')`
      //   → `full = true`）→ 铺整块不会破坏 S-A3 的增量优化。
      // ⚠️ **D27**：多视口每帧都是整屏重绘 —— 分隔线占一整行（D-R13）、上半屏
      //   行数可少于容量 → 旧 y 不会全部被 `drawRowContent()` 触达 → 先整体作废，
      //   再由本帧所有视口的行重新登记。
      blinkOps.clear()
      paintCanvasBackground()
      for (const vp of viewports) {
        // 视口整块先铺底（行级铺底会跳过空行 → 视口里的空行会留着上一帧残迹）
        paintBackground(vp.rect.x, vp.rect.y, vp.rect.w, vp.rect.h)
        // 视口专属的行优先；缺省则从整帧里按行区间切（同引擎的不同区域）
        const rows =
          vp.rows ??
          frame.rows.filter(
            (row) => row.index >= vp.rowRange.start && row.index < vp.rowRange.end,
          )
        for (const row of rows) {
          const rowTop = vp.rect.y + (row.index - vp.rowRange.start) * cellHeight
          drawRowContent(row, rowTop, vp.rect.x, vp.rect.w, baselineOffset)
        }
        // ⚠️ **触发器标记**（M5 S5.4 / D18）：标记的**行号空间**由它自己的
        //   `viewport` 决定：
        //   · `viewport` **缺省** = 引擎的视口行号 → 只画在**没有自带行**的
        //     视口（= 下半屏）；
        //   · `viewport` **有值** = 该视口自己的行号空间（= 上半屏的局部
        //     行号）→ 画在那个视口上。
        //   ⚠️ 两套空间**不能混**：上半屏的标记画到下半屏的同号行上 = 肉眼
        //     可见的错位（这正是 D18 的现象）。
        for (const mark of frame.marks ?? []) {
          if (mark.viewport === undefined) {
            if (vp.rows) continue
          } else if (mark.viewport !== vp.id) {
            continue
          }
          if (mark.row < vp.rowRange.start || mark.row >= vp.rowRange.end) continue
          const rowTop = vp.rect.y + (mark.row - vp.rowRange.start) * cellHeight
          drawTriggerMark(vp.rect.x + mark.column * cellWidth, rowTop, cellWidth, cellHeight)
        }
      }
      fullRedraw = false
      if (blinkOps.size > 0) blinkClock.start()
      else blinkClock.stop()
    },

    invalidate(_viewportId: string | null, _rows: RowRange): void {
      // S-A5 的口径：**保守地按整屏失效处理** —— 宁可多画，不可漏画
      // （漏画的症状是旧像素残留，而这类 bug 在脏行机制下**极难肉眼发现**）。
      //
      // ⚠️ 作用域（视口 id + 行区间）已经落在**接口**上：按视口细分要等
      //   **S-B9**（光标行）—— 那时才有可观测效果（分屏时两个视口的行号
      //   空间不同，不区分视口会互相误伤）。
      fullRedraw = true
      // ⚠️ **D27**：整屏失效 → 旧 blink op 一律作废（等待下一帧重建）。
      discardBlinkOps()
    },

    invalidateAll(): void {
      fullRedraw = true
      // ⚠️ **D27**：同上 —— 整屏重绘前旧坐标的闪烁记录不可再用。
      discardBlinkOps()
    },

    needsFullRedraw(): boolean {
      return fullRedraw
    },

    dispose(): void {
      disposed = true
      // ⚠️ **相位计时器要停掉**（M5 S5.1）：否则卸载后还在定时重画 →
      //   往已释放的画布上写。
      blinkClock.stop()
      blinkOps.clear()
    },
  }
}
