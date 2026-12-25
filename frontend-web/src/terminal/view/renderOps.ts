// 绘制指令（RenderOp）—— 渲染器与 canvas 之间的一层中间表示。
//
// 为什么要这一层（§4.5 / §9.3）：
//   - 绘制逻辑（哪些 cell 画、画在第几列、占几格）可以**脱离 canvas** 检查；
//   - 交互测试能用 **fake renderer** 断言「引擎收到了什么」而不碰像素；
//   - 将来换 WebGL 后端时，这层指令可以复用（只换执行器）。
//
// 本期（M1）只做最小形态：单视口、按 cell 绘制、宽字符占 2 格。
// 四象限的宽度裁决（往宽/往窄回落）在 M2 接上。

import type { EngineRow } from '../core/engine.ts'
import type { CellStyle } from '../core/bindings/style.ts'
import { defaultReplacer, type Replacer } from '../width/replace.ts'

/** 一条绘制指令。 */
export interface RenderOp {
  kind: 'text'
  /**
   * 要画的字符 —— **原字符**（替身码位已还原）。
   *
   * ⚠️ 渲染侧必须用反查表把替身码位换回原字符：替身码位（U+18F2D 之类）是
   * **宽度裁决第一层**的产物，只为让引擎判出正确的格数；字体里没有这些字形
   * → 直接画替身码位就是「豆腐块」。
   */
  text: string
  /** 起始列（cells 数组下标 = 列号）。 */
  column: number
  /** 占用几格（宽字符 2，其余 1）。 */
  columns: number
  /** 码位（引擎给的原始码位；替身码位时仍是替身，用于溯源）。 */
  codepoint: number
  /** 样式。 */
  style: CellStyle
}

/**
 * 一段**合并后**的绘制指令（连续、同属性、可一次落笔）。
 *
 * S-A1（渲染层规范 §9 R12 / 计划 §4）：相邻且「画出来完全一样」的格子
 * 合并成一次 `fillText` → 一行 20 个同属性 ASCII 从 20 次画布调用降到 1 次。
 *
 * 合并是否**安全**由调用方给的合并键决定（见 {@link buildTextRuns}）——
 * 本模块不做任何测量，也不认识字体。
 */
export interface TextRun {
  /** 合并后的文本（各成员的 `text` 依次拼接）。 */
  text: string
  /** 起始列。 */
  column: number
  /** 成员列跨度之和（格）。 */
  columns: number
  /** 该段的样式（各成员一致 → 取第一个）。 */
  style: CellStyle
  /** 成员指令（按列升序）。 */
  ops: RenderOp[]
}

/**
 * 把一行绘制指令合并成若干「绘制段」。
 *
 * 合并条件（**三条都要满足**）：
 *   ① **合并键相同** —— 由调用方按「画出来完全一样」的口径给
 *      （字体族 / 粗斜体 / 水平偏移 / 前景色 / faint / 装饰线 / 列跨度）；
 *   ② **列相邻** —— 上一段的结束列 == 下一段的起始列。中间隔了空 cell
 *      （码位 0）就不能合：合了字符会整体前移；
 *   ③ 合并键**非 null** —— null = 该指令不与任何邻居合并
 *      （`invisible` 的字不画 → 不能混进别的段的文本里）。
 *
 * ⚠️ **调用方还必须保证「合并后字符的落点与逐格绘制一致」** ——
 * 浏览器按字体的自然 advance 排版一段文本，所以每个字的 advance 必须
 * 正好等于它占的格数（见 `canvas2d/cell.ts` 的 `advanceCells`）。
 *
 * @param ops   一行的绘制指令（按列升序）
 * @param keyOf 每条指令的合并键（null = 不合并）
 */
export function buildTextRuns(
  ops: RenderOp[],
  keyOf: (op: RenderOp) => string | null,
): TextRun[] {
  const runs: TextRun[] = []
  let current: TextRun | null = null
  let currentKey: string | null = null
  let currentEnd = 0
  for (const op of ops) {
    const key = keyOf(op)
    const mergeable =
      key !== null && current !== null && currentKey === key && op.column === currentEnd
    if (mergeable && current) {
      current.text += op.text
      current.columns += op.columns
      current.ops.push(op)
      currentEnd = op.column + op.columns
      continue
    }
    current = {
      text: op.text,
      column: op.column,
      columns: op.columns,
      style: op.style,
      ops: [op],
    }
    runs.push(current)
    currentKey = key
    currentEnd = op.column + op.columns
  }
  return runs
}

/**
 * 把一行单元格编译成绘制指令。
 *
 * 规则（M1 最小形态）：
 *   - **空格**（码位 0）不画 —— 背景由上层统一铺，不逐格画字；
 *   - **宽字符的占位尾格**（SPACER_TAIL）不画 —— 它是宽字符的第二格，
 *     由同一个字形一次画完；
 *   - 宽字符的指令声明 `columns = 2`。
 *
 * **宽度裁决第二层（渲染侧还原，P2）**：替身码位 → 原字符。
 * 反查表与导出侧还原表**同一份数据**（`width/replace.ts` 的 `defaultReplacer`）
 * → 画出来的字与复制出去的原文永远是同一个字符。
 *
 * @param row      一行单元格
 * @param replacer 替换器（带反查表）；缺省用随包分发的那个
 */
export function buildRowOps(row: EngineRow, replacer: Replacer = defaultReplacer): RenderOp[] {
  const ops: RenderOp[] = []
  row.cells.forEach((cell, column) => {
    if (cell.wide === 'SPACER_TAIL') return
    if (cell.codepoint === 0) return
    // 替身码位 → 原字符（查不到就按原码位走，不吞字符）
    const original = replacer.originalOf(cell.codepoint)
    const text =
      original === undefined
        ? String.fromCodePoint(cell.codepoint)
        : String.fromCodePoint(original)
    ops.push({
      kind: 'text',
      text,
      column,
      columns: cell.wide === 'WIDE' ? 2 : 1,
      codepoint: cell.codepoint,
      style: cell.style,
    })
  })
  return ops
}
