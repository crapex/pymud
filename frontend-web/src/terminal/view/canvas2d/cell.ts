// 单元格绘制计划 —— 四象限落地到「这个格子用哪个字体、往右挪多少、ink 在哪」。
//
// 一条链：**量字形宽度（当前字体 / defaultFont）→ 四象限裁决 → 选字体 → 落笔**。
// 宽度裁决的三层（专文 §7.2.4）：
//   · 替换层（width/replace.ts）—— 码位 1:1 替换，决定**引擎给的跨度**；
//   · 渲染层（本文件 + width/quadrant.ts）—— 决定**字形往哪儿落**；
//   · 导出层 —— 还原原文。
//
// 两条硬规矩：
//   ① **测量与绘制同源**（专文 §7.2.4(6.1)）：量字形宽度用的字号、格宽，
//      必须与绘制时**完全一致** → 一律由 `glyphCells()` 量，字号由调用方传入；
//   ② **测量用的字体 = 绘制用的字体**（专文 §7.2.4(6.1.2)）：溢出判定用
//      **ink 包围盒**，而 ink 是**某个字形**的 ink → 量错字体就量错字形。
//
// ⚠️ **D-R6 v1.8（2026-12-24 修订）**：合并字体 PymudMono SC 有**三个 face**
//   （Regular 400 / Bold 700 / Italic 400-italic）→ 有了**真 700 face**，
//   写 `bold` 就不再是「合成粗体」而是「用真 face」。
//   → **advance 侧**（`glyphCells()`）与 **ink 侧**（`measureCellInk()` →
//     `fontSpec()`）**两侧都带粗斜**，且**都走同一个 `cssFontSpec()`**
//     → 「要不要写 `bold` / `italic`」的判定只有一处 → 必然同源。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

import {
  decideQuadrant,
  currentFont as currentFontRole,
  defaultFont as defaultFontRole,
  fallbackFont as fallbackFontRole,
} from '../../width/quadrant.ts'
import type { QuadrantDecision } from '../../width/quadrant.ts'
import { glyphCells, glyphMeasureVersion } from './measure.ts'
import { measureInk } from './ink.ts'
import type { InkBox } from './ink.ts'
import { cssFontSpec } from './fontSpec.ts'
import { getScratchContext } from './scratch.ts'

/** 画一个单元格需要的全部输入。 */
export interface CellParams {
  /** 单元格里的**原字符**（不是替身码位 —— 替身码位在目标字体里可能没字形）。 */
  ch: string
  /** 引擎给出的单元格宽度（格）。 */
  span: number
  /** 格宽（像素）—— 调用方按绘制字号量的 'M' advance。 */
  cellWidth: number
  /** 绘制字号（像素）。 */
  fontSize: number
  /** 当前（用户自选）字体族名或字体栈。 */
  currentFont: string
  /** 往宽回落目标字体族名（默认宽体）。 */
  defaultFont: string
  /** 往窄回落目标字体族名（1 格宽的窄体）。 */
  fallbackFont: string
  /**
   * 粗体（引擎的 bold 属性）—— **进度量**（D-R6 v1.8）。
   *
   * ⚠️ D-R6 修订前是「只作元数据，不进度量」（绘制不合成粗体 → 量常规体）。
   *   合并字体有了**真 700 face** → 绘制用真 face → 度量**必须**量同一个 face，
   *   否则「量到的 advance」与「绘制实际用的 advance」不同源 → D-R8 字距修正
   *   按错误差值算 → 长 run 逐字累计漂移（D24）。
   *
   * 「要不要真的写 `bold`」由 `cssFontSpec()` 统一判定（**没有真 700 face 就
   * 不写** → 宁可不粗，也不要 faux bold）。
   */
  bold?: boolean
  /** 斜体（引擎的 italic 属性）—— 同上：进度量（合成斜体会毁掉框线）。 */
  italic?: boolean
}

/** 一个单元格的绘制计划。 */
export interface CellPlan {
  /** 原字符。 */
  ch: string
  /** 引擎给出的跨度（格）。 */
  span: number
  /** 四象限裁决结果。 */
  decision: QuadrantDecision
  /** 实际用来绘制的字体族名。 */
  fontFamily: string
  /** 水平偏移（格）。 */
  dxCells: number
  /** 水平偏移（像素）。 */
  dxPixels: number
  /** 当前字体里的字形宽度（格）。 */
  glyphCells: number
  /** 往宽回落目标字体里的字形宽度（格）。 */
  wideCells: number
  /** 格宽（像素）。 */
  cellWidth: number
  /** 绘制字号（像素）。 */
  fontSize: number
  /** 粗体。 */
  bold: boolean
  /** 斜体。 */
  italic: boolean
  /**
   * **最终绘制字体**里该字形的 advance（单位：格）。
   *
   * S-A1（绘制指令合并）的**安全前提**：浏览器排版一段文本时按字体的
   * 自然 advance 逐字推进 → 只有当每个字的 advance **正好等于它占的格数**
   * 时，合并成一次 `fillText` 才会与「逐格绘制」落在同一个像素位置。
   *
   * · `currentFont` 角色 → 当前字体里的实测 advance；
   * · `defaultFont` 角色（往宽回落）→ 目标字体里的实测 advance；
   * · `fallbackFont` 角色（往窄回落）→ **未知**（`null`）——
   *   那个窄体尚未构建、advance 没量过 → 一律**不合并**（宁可少合并，
   *   也不能让字符整体偏移）。
   */
  advanceCells: number | null
}

/**
 * 绘制计划缓存（D25）—— `planCell()` 是纯函数（输入 = 字符 / 跨度 / 格宽 /
 * 字号 / 三套字体 / 粗斜体，与主题、行号无关）→ 同输入直接复用。
 *
 * 键 = 全部影响结果的输入；度量版本（`glyphMeasureVersion()`）变化时整表清空
 * （字体晚加载 / 往宽回落字体就位 → 度量变了 → 旧计划不能留）。
 */
const planCache = new Map<string, CellPlan>()
let planCacheVersion = -1
/** 缓存条目上限（终端字符集有限；超限整表清空，避免异常输入撑爆内存）。 */
const PLAN_CACHE_LIMIT = 4096

/**
 * 算出这个单元格该怎么画（不落笔）。
 *
 * @param params 字符、跨度、格宽、字号与三套字体
 */
export function planCell(params: CellParams): CellPlan {
  const version = glyphMeasureVersion()
  if (planCacheVersion !== version) {
    planCache.clear()
    planCacheVersion = version
  }
  const bold = params.bold ?? false
  const italic = params.italic ?? false
  const cacheKey = [
    params.fontSize,
    params.cellWidth,
    params.span,
    bold ? 'b' : '',
    italic ? 'i' : '',
    params.currentFont,
    params.defaultFont,
    params.fallbackFont,
    params.ch,
  ].join('|')
  const cached = planCache.get(cacheKey)
  if (cached) return cached

  const ctx = getScratchContext()
  // ⚠️ **不再在这里给 `ctx.font` 赋值**（D25）：`glyphAdvancePx()` 在缓存未命中时
  //   自己会设（并在退出前还原）→ 每次调用都重新解析 CSS font 串是纯浪费。
  // ⚠️ **粗 / 斜要进测量**（D-R6 v1.8）：绘制用真 700 / italic face → 测量也
  //   必须量**同一个 face**（`glyphCells()` 内部走 `cssFontSpec()`，与落笔同一
  //   个函数）→ 两侧的「写不写 `bold`」判定必然一致 → 测量与绘制同源。
  const glyph = glyphCells(
    ctx,
    params.ch,
    params.cellWidth,
    params.currentFont,
    params.fontSize,
    bold,
    italic,
  )
  // 往宽回落目标字体里的同一个字形（当前字体就是 defaultFont 时命中缓存，零成本）
  const wide = glyphCells(
    ctx,
    params.ch,
    params.cellWidth,
    params.defaultFont,
    params.fontSize,
    bold,
    italic,
  )
  const decision = decideQuadrant(params.span, glyph, wide)

  // 角色 → 实际字体族
  const fontFamily =
    decision.source === defaultFontRole
      ? params.defaultFont
      : decision.source === fallbackFontRole
        ? params.fallbackFont
        : params.currentFont

  // ⚠️ **advance 必须量「实际绘制用的那个字体」** —— 别的字体的 advance
  // 与绘制无关（合并时浏览器按绘制字体的 advance 推进）。
  const advanceCells =
    decision.source === defaultFontRole
      ? wide
      : decision.source === fallbackFontRole
        ? null
        : glyph

  const plan: CellPlan = {
    ch: params.ch,
    span: params.span,
    decision,
    fontFamily,
    dxCells: decision.dx,
    dxPixels: decision.dx * params.cellWidth,
    glyphCells: glyph,
    wideCells: wide,
    cellWidth: params.cellWidth,
    fontSize: params.fontSize,
    bold,
    italic,
    advanceCells,
  }
  if (planCache.size >= PLAN_CACHE_LIMIT) planCache.clear()
  planCache.set(cacheKey, plan)
  return plan
}

/**
 * 拼 CSS font 简写（size → family）。
 *
 * ⚠️ **D-R6 v1.8（2026-12-24 修订）**：粗 / 斜**要**带 —— 合并字体
 *   PymudMono SC 有**真 700 face** 与**真 italic face** → 带上去是「用真 face」，
 *   不是合成。
 *   「要不要真的写」由 `cssFontSpec()` 判定（**字体族没有对应 face 就不写**）——
 *   写了而没有 → 浏览器**合成** faux bold / faux italic → 合成斜体把满高的
 *   `│` 变成斜杠 → 框线全毁。
 *
 * ⚠️ 测量与绘制**同源**：这里与 `glyphAdvancePx()` 都调 `cssFontSpec()`
 *   → 同一份判定 → 同一份度量 ✓。
 */
function fontSpec(
  fontSize: number,
  fontFamily: string,
  bold: boolean,
  italic: boolean,
): string {
  return cssFontSpec(fontSize, fontFamily, bold, italic)
}

/**
 * 按计划落笔。
 *
 * @param ctx 目标 2D 上下文
 * @param plan 绘制计划
 * @param x    单元格左边界（像素）
 * @param y    基线（像素）
 */
export function drawCell(
  ctx: CanvasRenderingContext2D,
  plan: CellPlan,
  x: number,
  y: number,
): void {
  ctx.font = fontSpec(plan.fontSize, plan.fontFamily, plan.bold, plan.italic)
  ctx.textBaseline = 'alphabetic'
  ctx.textAlign = 'left'
  ctx.fillText(plan.ch, x + plan.dxPixels, y)
}

/**
 * 这个绘制计划对应的 **CSS font 串**。
 *
 * S-A1（合并绘制）：合并后的一段文本要用**同一个** font 串画 →
 * 渲染器需要能拿到它（而不只是「画一个格子」）。
 */
export function fontSpecFor(plan: CellPlan): string {
  return fontSpec(plan.fontSize, plan.fontFamily, plan.bold, plan.italic)
}

/**
 * 量这个单元格的 ink 包围盒（相对**单元格左边界**，已含 dx 偏移）。
 *
 * 测量用的字体**必须与绘制用的字体一致** —— 否则量的是另一个字形的 ink。
 */
export function measureCellInk(plan: CellPlan): InkBox {
  const ctx = getScratchContext()
  ctx.font = fontSpec(plan.fontSize, plan.fontFamily, plan.bold, plan.italic)
  const ink = measureInk(ctx, plan.ch, plan.cellWidth)
  return {
    ...ink,
    minX: ink.minX + plan.dxPixels,
    maxX: ink.maxX + plan.dxPixels,
    centerX: ink.centerX + plan.dxPixels,
  }
}
