// 纯走位推算：给一段写入 xterm 的文本与起始 (row,col)，算出结束位置。
// 只用于「一次批量 write 后反推每条内容的起始行」，不渲染、不碰 DOM。
// 口径已与真实 @xterm/xterm 做过 16,000 条差分验证（见 tests/utils/terminalAdvance.spec.js）。
import { WIDE_RANGES, ZERO_WIDTH_RANGES, CONTROL_RANGES } from './eastAsianWidth.js'

const ANSI_RE = /^\x1b\[[0-9;]*[a-zA-Z]/

function inRanges(code, ranges) {
  return ranges.some(([start, end]) => code >= start && code <= end)
}

export function charWidth(ch) {
  const code = ch.codePointAt(0)
  if (inRanges(code, WIDE_RANGES)) return 2
  if (inRanges(code, CONTROL_RANGES) || inRanges(code, ZERO_WIDTH_RANGES)) return 0
  return 1
}

export function advance(text, row, col, cols, tabstop = 8) {
  let i = 0
  while (i < text.length) {
    const ch = text[i]
    if (ch === '\x1b') {
      const m = ANSI_RE.exec(text.slice(i, i + 30))
      if (m) {
        i += m[0].length
        continue
      }
      i++
      continue
    }
    if (ch === '\r') {
      col = 0
      i++
      continue
    }
    if (ch === '\n') {
      // convertEol:true → \n 等价 \r\n：先回列首、再下移一行（列必须归 0）
      col = 0
      row++
      i++
      continue
    }
    if (ch === '\t') {
      // 实测：越界钳到 cols-1；col>=cols 时不动
      if (col < cols) col = Math.min((Math.floor(col / tabstop) + 1) * tabstop, cols - 1)
      i++
      continue
    }
    const cp = text.codePointAt(i)
    const w = charWidth(String.fromCodePoint(cp))
    const adv = cp > 0xffff ? 2 : 1
    // deferred wrap：20 字符后 col=20，再打印才换行
    if (col >= cols) {
      row++
      col = 0
    }
    // 宽字符放不下
    if (col + w > cols) {
      row++
      col = 0
    }
    col += w
    i += adv
  }
  return [row, col]
}
