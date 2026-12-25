// 消息行 → **引擎形状的格子行**（专文 §5.4「渲染器对三者一视同仁」）。
//
// 为什么要这一层：
//   三种行来源（`EngineViewportSource` / `EngineScrollbackSource` /
//   `MessageListSource`）产出的行必须**同形**，否则渲染器要写两套绘制路径 ——
//   「一视同仁」就成了一句空话。本模块把消息级行来源的产物
//   （文本 + 样式分段）摊成**引擎形状的格子行**（一串带样式的码位），
//   于是渲染器只认一种行。
//
// 形状与引擎一致（core/bindings/style.ts + core/engine.ts）：
//   · 窄字符 → 一个 NARROW 格；
//   · 宽字符 → 一个 WIDE 格 + 一个 SPACER_TAIL 占位格（码位 0）；
//   · 颜色 → `StyleColor`：tag=0 无色 / tag=1 调色板（256 色表索引）/ tag=2 RGB；
//   · 标志位 → `StyleFlags`（没开的全部关掉）。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

import type { EngineCell, EngineRow } from '../core/engine.ts'
import type { CellStyle, StyleColor } from '../core/bindings/style.ts'
import type { Row, TermStyle } from './rowsource.ts'

/**
 * SGR 颜色码 → 256 色表的**调色板索引**。
 *
 * · 前景：30–37 → 0–7（黑红绿黄蓝品青白）；90–97 → 8–15（亮色）；
 * · **背景**：40–47 → 0–7；100–107 → 8–15（ANSI 标准：背景码 = 前景码 + 10）。
 *
 * ⚠️ **背景码也要算**（D6 / D-R9）：之前只认前景码 → 背景落到「无色」→
 *   回落主题底色 → **分屏上半屏的 ANSI 背景色整片消失**。
 *
 * 其余（38;5;n / 38;2;r;g;b）不走这里 —— 由 {@link toStyleColor} 处理。
 */
function paletteIndex(code: number): number {
  if (code >= 30 && code <= 37) return code - 30
  if (code >= 90 && code <= 97) return code - 90 + 8
  if (code >= 40 && code <= 47) return code - 40
  if (code >= 100 && code <= 107) return code - 100 + 8
  return -1
}

/**
 * 颜色 → 引擎的颜色表示。
 *
 * ⚠️ **口径必须与引擎侧逐项对齐**（D-R9；真 WASM 实测：`38;5;4` → fg
 *   tag=1 value=4、`48;5;4` → bg tag=1 value=4、`42` → bg tag=1 value=2、
 *   `38;2;1;2;3` → fg tag=2 value=[1,2,3]）：
 *   · **256 色索引**（`38;5;n` / `48;5;n`）→ **调色板索引**（tag=1，索引原样保留）
 *     —— 渲染层再按「0–15 主题槽位 / 16–231 立方体 / 232–255 灰阶」解析；
 *   · **真彩**（`38;2;r;g;b`）→ RGB（tag=2）；
 *   · **基础码**（30–37 / 40–47 / 90–97 / 100–107）→ 调色板索引（tag=1）。
 *
 * @param code  SGR 基础色码；null = 没有
 * @param rgb   内联真彩（0xRRGGBB）
 * @param index 256 色表索引（`38;5;n` / `48;5;n`）；null = 没有
 */
function toStyleColor(
  code: number | null,
  rgb: number | null,
  index: number | null,
): StyleColor {
  if (typeof index === 'number' && Number.isFinite(index)) {
    return { tag: 1, value: index }
  }
  if (typeof rgb === 'number' && Number.isFinite(rgb)) {
    return { tag: 2, value: [(rgb >> 16) & 0xff, (rgb >> 8) & 0xff, rgb & 0xff] }
  }
  if (typeof code === 'number') {
    const p = paletteIndex(code)
    if (p >= 0) return { tag: 1, value: p }
  }
  return { tag: 0, value: null }
}

/** 消息级样式 → 引擎的 cell 样式。 */
export function toCellStyle(style: TermStyle): CellStyle {
  return {
    flags: {
      bold: style.bold,
      italic: style.italic,
      faint: style.faint,
      blink: style.blink,
      inverse: style.inverse,
      invisible: style.invisible,
      strikethrough: style.strikethrough,
      overline: style.overline,
      underline: style.underline,
    },
    fg: toStyleColor(style.fg, style.fgRgb, style.fgIndex),
    bg: toStyleColor(style.bg, style.bgRgb, style.bgIndex),
    underlineColor: toStyleColor(null, style.underlineColorRgb, style.underlineColorIndex),
  }
}

/**
 * 消息行 → 引擎形状的格子行。
 *
 * @param rows    消息级行（文本 + 样式分段；行号 = 在来源行空间里的位置）
 * @param widthOf 码位 → 占几格（与排版时**同一个**口径，否则列位会错）
 */
export function toEngineRows(
  rows: Row[],
  widthOf: (codepoint: number) => number,
): EngineRow[] {
  return rows.map((row, index) => {
    const cells: EngineCell[] = []
    const links = Array.isArray(row.links) && row.links.length ? row.links : null
    /** 某列是否落在链接里（链接区间闭开）。 */
    const cellLinked = (col: number): boolean =>
      links !== null && links.some((link) => col >= link.start && col < link.end)
    for (const segment of row.segments) {
      const style = toCellStyle(segment.style)
      // 链接格带常显下划线（与下半屏的 SGR 4 同口径，link-protocol D9）；
      // 只在碰到链接格时才克隆样式 —— 不要污染同段其它格。
      let linkStyle: CellStyle | null = null
      const styleFor = (col: number): CellStyle => {
        if (!cellLinked(col)) return style
        if (!linkStyle) {
          linkStyle = { ...style, flags: { ...style.flags, underline: true } }
        }
        return linkStyle
      }
      for (const ch of segment.text) {
        const codepoint = ch.codePointAt(0)!
        const width = widthOf(codepoint)
        // 宽度 ≤ 0 = 控制符：不占列，也不进可见内容
        if (width <= 0) continue
        const col = cells.length
        const cellStyle = styleFor(col)
        cells.push({
          codepoint,
          wide: width >= 2 ? 'WIDE' : 'NARROW',
          style: cellStyle,
        })
        // 宽字符的占位尾格：码位 0（空格）+ SPACER_TAIL（与引擎一致）
        if (width >= 2) {
          cells.push({ codepoint: 0, wide: 'SPACER_TAIL', style: cellStyle })
        }
      }
    }
    const result: EngineRow = { index, cells }
    if (links) result.links = links
    return result
  })
}
