// 字形宽度测量 —— 折合成多少格。
//
// **测量与绘制必须同源**（专文 §7.2.4(6.1) 记录的 v1.9 真 bug）：
// 量字形宽度时**测量字号必须与绘制字号一致**。若把 `ctx.font` 写成硬编码的
// `20px` 而实际绘制用别的字号 → `measureText` 返回的宽度与 `cellW` **不同源**
// → 字形宽度被系统性缩小一半 → 2 格字形被误判成 1 格 → **全部走「2×1 居中」**
// → 看起来「正常中文被偏移了 0.5 格」。
//
// 两条规矩：
//   ① **字号由调用方传入**（`fontSize`）—— 本模块不猜、不硬编码；
//   ② **缓存键必须含字号**（`font|fs|ch`）—— 否则换个字号就拿到别的字号的
//      测量值，① 会被缓存悄悄绕过去。
//
// 缓存里存的是 **advance 宽度（像素）**，折格在调用时才做 → 缓存与格宽无关，
// 同一份度量可以在不同格宽下复用。
//
// **字重 / 斜体也进缓存键**（专文 §7.2.4(6.1) 的「测量与绘制必须同源」）：
// 粗体字的 advance 与常规体不同 → 测量用的字体必须与绘制用的**完全一致**。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

import { cssFontSpec } from './fontSpec.ts'

/** 缓存：字体族 + 字号 + 字符 → advance 宽度（像素）。 */
const advanceCache = new Map<string, number>()

/**
 * 度量版本号 —— 每清空一次缓存就 +1。
 *
 * 上层（如 `cell.ts` 的绘制计划缓存）把它拼进缓存键 / 比对版本 →
 * 度量缓存一失效（字体晚加载、往宽回落字体就位），依赖度量的派生缓存**一起
 * 失效**（D25：不能留着按回退字体算出来的旧计划）。
 */
let measureVersion = 0

/** 当前度量版本号（见 {@link clearGlyphMeasureCache}）。 */
export function glyphMeasureVersion(): number {
  return measureVersion
}

/**
 * 清空字形度量缓存。
 *
 * 什么时候需要：字体是**晚加载**的（`document.fonts.load` 之后才有真字形）。
 * 在字体就位前量过一次，缓存里存的就是系统回退字体的宽度 → 必须清一次。
 */
export function clearGlyphMeasureCache(): void {
  advanceCache.clear()
  measureVersion += 1
}

/**
 * 量出一个字形的 advance 宽度（**像素**）。
 *
 * 与 {@link glyphCells} 同源（同一份缓存、同一套缓存键）—— 只是不折格，
 * 保留原始像素值。
 *
 * ⚠️ **为什么需要像素值**：S-A1（绘制指令合并）要判定「这个字在**最终绘制
 * 字体**里的 advance 是否正好等于它占的格数 × 格宽」→ 必须是像素级的比较
 * （跨字体的格宽基准不同，折成「格」再比会串味）。
 *
 * @param ctx       2D 上下文（调用方已按绘制字号设好 font）
 * @param ch        要测的字符
 * @param fontName  字体族名或字体栈（会按 CSS 规则规范化）
 * @param fontSize  绘制字号（像素）
 * @param bold      粗体 —— ⚠️ **两端必须一致**（D-R6 v1.8）：字体族有真 700 face
 *                   时量的是**那个 face** 的 advance；没有真 face 则**不写**
 *                   `bold`（浏览器合成 faux bold → 与绘制不同源）。
 * @param italic    斜体 —— 同上。
 */
export function glyphAdvancePx(
  ctx: CanvasRenderingContext2D,
  ch: string,
  fontName: string,
  fontSize: number,
  bold = false,
  italic = false,
): number {
  const key = `${fontName}|${fontSize}|${bold ? 'b' : ''}${italic ? 'i' : ''}|${ch}`
  let advance = advanceCache.get(key)
  if (advance === undefined) {
    const previousFont = ctx.font
    // ⚠️ 这里的字号**必须**是调用方给的绘制字号 —— 硬编码会让测量与绘制脱钩。
    // ⚠️ 字体串**必须**走 `cssFontSpec()`（与落笔同一个函数）→ 两端的
    //   「粗 / 斜要不要写」判定必然一致 → 测量与绘制同源（D-R15 / D-R6）。
    ctx.font = cssFontSpec(fontSize, fontName, bold, italic)
    advance = ctx.measureText(ch).width
    ctx.font = previousFont
    advanceCache.set(key, advance)
  }
  return advance
}

/**
 * 量出一个字形折合多少格。
 *
 * @param ctx       2D 上下文（调用方已按绘制字号设好 font）
 * @param ch        要测的字符
 * @param cellWidth 格宽（像素，调用方按**绘制字号**量的 'M' advance）
 * @param fontName  字体族名或字体栈（会按 CSS 规则规范化）
 * @param fontSize  绘制字号（像素）
 * @param bold      粗体 —— ⚠️ **两端必须一致**（D-R6 v1.8），见 {@link glyphAdvancePx}。
 * @param italic    斜体 —— 同上。
 */
export function glyphCells(
  ctx: CanvasRenderingContext2D,
  ch: string,
  cellWidth: number,
  fontName: string,
  fontSize: number,
  bold = false,
  italic = false,
): number {
  return glyphAdvancePx(ctx, ch, fontName, fontSize, bold, italic) / cellWidth
}
