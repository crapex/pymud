// 宽度裁决 · **第二层：渲染层 · 四象限**（web-frontend-rewrite.md §7.2.4(6.1)）。
//
// 唯一一张表（用户 2026-12-21 逐条裁定，v1.11 已定稿）：
//
//   ┌──────┬───────┬───────┬──────────────────────────────────┐
//   │ span │ glyph │ wide  │ 处理                             │
//   ├──────┼───────┼───────┼──────────────────────────────────┤
//   │ 2    │ 2     │ —     │ 直绘铺满（当前字体）             │
//   │ 2    │ 1     │ 2     │ 往宽回落：从目标字体取字形直绘铺满 │
//   │ 2    │ 1     │ 1     │ 居中：dx = (span − glyph) / 2 格 │
//   │ 1    │ 1     │ —     │ 直绘（当前字体）                 │
//   │ 1    │ 2     │ —     │ 往窄回落：用窄体绘制             │
//   └──────┴───────┴───────┴──────────────────────────────────┘
//
//   span  = 引擎给出的单元格宽度（格）
//   glyph = 当前字体里该字形的宽度（格）
//   wide  = defaultFont（往宽回落目标，缺省 = **合并字体 PymudMono SC**）
//           里该字形的宽度（格）
//
// **不按字符类别分支**（§7.2.4(6.1)）：框线 / 块元素 / 几何图形 / 带圈数字 /
// 比例宽度西文…… 全部由这三个数的组合决定 → 本模块**不认识任何字符**，
// 也拿不到码点（它只认三个数）。
//
// 「字体回落」有**两个方向**（v1.11 修正 —— v1.10 把方向写反了）：
//   · **往宽回落**：span = 2 格、当前字体字形不足 2 格 → 改用 `defaultFont`
//     （缺省 = 合并字体 PymudMono SC）的 2 格字形直绘铺满 —— 这类字符
//     「本应渲染 2 个网格」；
//   · **往窄回落**：span = 1 格、当前字体字形超出 1 格 → 回落 `fallbackFont`
//     （1 格宽的窄体）—— 目标字体在这一支必然无效（它本身就是 2 格）。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

/** 处理方式（四个象限 + 两种回落方向）。 */
export type QuadrantMode = 'direct' | 'center' | 'wide-fallback' | 'narrow-fallback'

/**
 * 绘制来源的三个具名常量（专文 §7.2.4(6.1) 的措辞）。
 *
 * 这里存的是**角色**而不是具体字体名：角色 → 实际字体族的映射由渲染层按
 * 用户设置决定（默认 = 合并字体 PymudMono SC = `defaultFont`；窄体 = `fallbackFont`）。
 */
export const currentFont = 'currentFont' as const
export const defaultFont = 'defaultFont' as const
export const fallbackFont = 'fallbackFont' as const

/** 绘制来源（回落目标）。 */
export type FontSource = typeof currentFont | typeof defaultFont | typeof fallbackFont

/** 一个单元格的绘制决策。 */
export interface QuadrantDecision {
  /** 处理方式。 */
  mode: QuadrantMode
  /** 用哪个字体画。 */
  source: FontSource
  /** 水平偏移，单位 = 格。 */
  dx: number
}

/**
 * 字形宽度的判定阈值：≥ 1.5 格按「2 格字形」算。
 *
 * 依据：专文 §7.2.4(6.1.2)「advance ≥ 1.5 格」，与原型
 * 历史原型 `newOps()` 的实现一致。
 * 该阈值有两类已知偏差（专文 R23 / D-FB-3）：67 个「多余回落」、
 * 94 个「仍溢出 0.02–0.25 格」→ **本轮按现状实现，不加特判**。
 */
const WIDE_GLYPH_THRESHOLD = 1.5

/**
 * 四象限裁决 —— 纯函数。
 *
 * @param span  引擎给出的单元格宽度（格）
 * @param glyph 当前字体里该字形的宽度（格）
 * @param wide  defaultFont（往宽回落目标，缺省 = 合并字体 PymudMono SC）里
 *              该字形的宽度（格）；缺省时**不**往宽回落
 */
export function decideQuadrant(
  span: number,
  glyph: number,
  wide?: number,
): QuadrantDecision {
  if (span >= 2) {
    // 字形够 2 格 → 直接铺满
    if (glyph >= WIDE_GLYPH_THRESHOLD) {
      return { mode: 'direct', source: currentFont, dx: 0 }
    }
    // 字形不足 2 格、但目标字体里够 → 往宽回落（从目标字体取字形直绘）
    if (wide !== undefined && wide >= WIDE_GLYPH_THRESHOLD) {
      return { mode: 'wide-fallback', source: defaultFont, dx: 0 }
    }
    // 两边都不够 → 居中，左右各补 0.5 格空白
    return { mode: 'center', source: currentFont, dx: (span - glyph) / 2 }
  }
  // span = 1 格：字形超出 1 格 → 往窄回落（窄体才装得下）
  if (glyph >= WIDE_GLYPH_THRESHOLD) {
    return { mode: 'narrow-fallback', source: fallbackFont, dx: 0 }
  }
  return { mode: 'direct', source: currentFont, dx: 0 }
}
