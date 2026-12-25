// unicode.h 的绑定 —— **宽度裁决的唯一权威**（专文 §7.2.4 第一层）。
//
// 官方头文件（vendor/ghostty-vt-1.1.0/include/ghostty/vt/unicode.h）写得很死：
//
//   · `ghostty_unicode_codepoint_width(cp)` —— 单个码位的显示宽度（0 / 1 / 2）；
//   · `ghostty_unicode_grapheme_width(cps, len, width)` —— **第一个字素簇**的宽度，
//     返回消耗掉的码点数，簇宽写进 `width`（可为 NULL）。
//     「Unlike ghostty_unicode_codepoint_width(), this accounts for cluster-level
//     rules: emoji variation selectors, ZWJ sequences, combining marks, and
//     skin tone modifiers.」
//
// 为什么**必须**用引擎的裁决、不能在前端另算一份：
//   · EAW 的判定由 Unicode 定，但**引擎固定按 EAW=A = 1 格且不可配置**
//     （48 个 `TERMINAL_OPT_*` 里没有任何 ambiguous / width / locale 项）；
//   · 前端另算一套 → 与引擎逐格不一致 → 框线错位、块元素破格。
//   专文 §7.2.4(2)：「穷举验证，**不存在任何不可见码位**能让 A 类字素簇变 2 格」
//   → 唯一的出路就是**码位替换**，而替换表的依据正是这里的判宽。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

import type { GhosttyExports } from '../wasm.ts'
import { alloc, free, memoryView } from '../wasm.ts'

/** 一个字素簇的度量结果。 */
export interface GraphemeWidth {
  /** 消耗掉的码点数（>= 1；空串时为 0）。 */
  consumed: number
  /** 簇宽（格）：0 / 1 / 2。 */
  width: number
}

/**
 * 单个码位的显示宽度（格）。
 *
 * @param codepoint Unicode 码位
 */
export function codepointWidth(exports: GhosttyExports, codepoint: number): number {
  const fn = exports.ghostty_unicode_codepoint_width as (cp: number) => number
  return fn(codepoint)
}

/**
 * 第一个字素簇的宽度（格）+ 消耗掉的码点数。
 *
 * 整串的宽度按官方头文件给的写法在循环里累加：
 *
 * ```
 * size_t total = 0;
 * for (size_t i = 0; i < len;) {
 *   uint8_t width;
 *   i += ghostty_unicode_grapheme_width(cps + i, len - i, &width);
 *   total += width;
 * }
 * ```
 *
 * @param codepoints 码位序列（不是 JS 字符串 —— 官方签名要的是 `uint32_t *`）
 */
export function graphemeWidth(
  exports: GhosttyExports,
  codepoints: number[],
): GraphemeWidth {
  if (codepoints.length === 0) return { consumed: 0, width: 0 }

  const cpsPtr = alloc(exports, codepoints.length * 4)
  const widthPtr = alloc(exports, 1)
  try {
    // ⚠️ 内存视图**现取**：alloc 可能触发内存增长，旧 buffer 会被 detach。
    const view = memoryView(exports)
    codepoints.forEach((cp, index) => {
      view.setUint32(cpsPtr + index * 4, cp >>> 0, true)
    })
    const fn = exports.ghostty_unicode_grapheme_width as (
      cps: number,
      len: number,
      width: number,
    ) => number
    const consumed = fn(cpsPtr, codepoints.length, widthPtr)
    const width = memoryView(exports).getUint8(widthPtr)
    return { consumed, width }
  } finally {
    free(exports, cpsPtr)
    free(exports, widthPtr)
  }
}
