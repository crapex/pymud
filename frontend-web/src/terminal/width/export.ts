// 宽度裁决 · **第三层：导出层**（web-frontend-rewrite.md §7.2.4(5)）。
//
// 职责：把用户拿到的文本（复制 / 选区 / 搜索命中）**还原成原文** ——
// 否则用户复制出去的是一串替身码位、搜索命中的位置对不上原文。
//
// 还原表与替换表**共用一份数据**（专文 §7.2.4(5)：反查表同时是导出侧的还原表）
// → 这里直接复用 Replacer 的反查，不再另存一份映射，避免两处漂移。
//
// **最容易做错的地方**：下标空间。
//   替换是 **1:1 的码点替换**，但**码点数相同 ≠ UTF-16 长度相同** ——
//   903 个 2 格替身里 **861 个在 BMP 之外**（最大 U+190BE）→ UTF-16 里是
//   **代理对**（2 个码元）→ 替换后文本的 UTF-16 下标与原文**对不上**。
//   所以下标映射必须**按码点走**；拿 UTF-16 下标直接当原文下标用，
//   搜索命中位置会整体偏移（每经过一个 BMP 外替身偏 1）。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

import type { Replacer } from './replace.ts'

/** 导出层能力。 */
export interface Exporter {
  /** 整段还原（复制用）。 */
  restoreText(text: string): string
  /** 取一段（**替换后**文本的 UTF-16 下标）→ 原文片段。 */
  sliceText(text: string, start: number, end: number): string
  /** **替换后**文本的 UTF-16 下标 → **原文**的 UTF-16 下标。 */
  originalIndex(text: string, index: number): number
}

/** 是否是 UTF-16 低代理（码元 0xDC00–0xDFFF）。 */
function isLowSurrogate(code: number): boolean {
  return code >= 0xdc00 && code <= 0xdfff
}

/**
 * 用替换器创建一个导出器。
 *
 * @param replacer 替换器（反查表就在它身上）
 */
export function createExporter(replacer: Replacer): Exporter {
  const restoreText = (text: string): string => replacer.restoreText(text)

  /**
   * 把下标吸附到**码点边界**（不切开代理对）。
   *
   * @param atStart true = 取片段的起点（往前吸），false = 终点（往后吸）
   */
  const snap = (text: string, index: number, atStart: boolean): number => {
    const clamped = Math.max(0, Math.min(index, text.length))
    // 下标正好落在代理对的低代理上 → 说明它切在了一个码点中间
    if (clamped > 0 && clamped < text.length && isLowSurrogate(text.charCodeAt(clamped))) {
      return atStart ? clamped - 1 : clamped + 1
    }
    return clamped
  }

  const sliceText = (text: string, start: number, end: number): string => {
    const from = snap(text, start, true)
    const to = snap(text, end, false)
    if (to <= from) return ''
    return restoreText(text.slice(from, to))
  }

  /**
   * 替换后文本的 UTF-16 下标 → 原文的 UTF-16 下标。
   *
   * 走法：**按码点**遍历替换后文本，同时累计两边的 UTF-16 偏移 ——
   * 替换后多出来的码元（代理对的第二个码元）只算在替换后这一侧。
   */
  const originalIndex = (text: string, index: number): number => {
    if (index <= 0) return 0
    let replacedOffset = 0
    let originalOffset = 0
    for (const ch of text) {
      const cp = ch.codePointAt(0)!
      const length = ch.length
      // 下标落在这个码点内部（代理对中间）→ 映射到它在原文里的起点
      if (replacedOffset + length > index) return originalOffset
      const original = replacer.originalOf(cp)
      originalOffset += original === undefined ? length : String.fromCodePoint(original).length
      replacedOffset += length
      if (replacedOffset === index) return originalOffset
    }
    // 下标越界 → 原文末尾
    return originalOffset
  }

  return { restoreText, sliceText, originalIndex }
}
