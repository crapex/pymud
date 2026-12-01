// 宽度 / 制表矫正与后端 pymud/src/pymud/extras/extras.py 的 TextWidthCorrection 逐条对齐；
// 唯独 lineCorrection 有意分叉：不追加后端末尾的空格（那是原控制台特性，xterm 不需要）。
import {
  AMBIGUOUS_RANGES,
  WIDE_RANGES,
  ZERO_WIDTH_RANGES,
  CONTROL_RANGES,
} from './eastAsianWidth.js'

// 四个特例集照抄后端；TABLE_LINES / *_LEFT 在 width_correction 里未被使用。
const FULL_BLOCKS = new Set('▂▃▅▆▇▄█')
const SINGLE_LINES = new Set('┠┌└├┬┼┴╭╰─')
const DOUBLE_LINES = new Set('╔╚╠╦╪╩═')
const THICK_LINES = new Set('┏┗━')
const ANSI_RE = /\x1b\[[0-9;]*[a-zA-Z]/g

function inRanges(code, ranges) {
  return ranges.some(([start, end]) => code >= start && code <= end)
}

export function widthCorrection(line) {
  let result = ''
  for (const ch of line) {
    if (!inRanges(ch.codePointAt(0), AMBIGUOUS_RANGES)) {
      result += ch
      continue
    }
    let suffix = ' '
    if (FULL_BLOCKS.has(ch)) suffix = ch
    else if (SINGLE_LINES.has(ch)) suffix = '─'
    else if (DOUBLE_LINES.has(ch)) suffix = '═'
    else if (THICK_LINES.has(ch)) suffix = '━'
    result += ch + suffix
  }
  return result
}

export function tabCorrection(line, tabstop = 8) {
  while (line.includes('\t')) {
    const index = line.indexOf('\t')
    const left = line.slice(0, index)
    const right = line.slice(index + 1)
    const leftWidth = displayWidth(left)
    // Python 的 % 对负数取正余数；JS 原生 % 在 leftWidth 为 -1 时会多补一列。
    const tabWidth = tabstop - (((leftWidth % tabstop) + tabstop) % tabstop)
    line = left + ' '.repeat(tabWidth) + right
  }
  return line
}

// 后端 line_correction 末尾的空格用于原控制台选中最后一个字符；xterm 用不上，故有意分叉。
export function lineCorrection(line, tabstop = 8) {
  return tabCorrection(widthCorrection(line), tabstop)
}

export function displayWidth(text) {
  let width = 0
  for (const ch of text.replace(ANSI_RE, '')) {
    const code = ch.codePointAt(0)
    if (inRanges(code, CONTROL_RANGES)) return -1
    if (inRanges(code, ZERO_WIDTH_RANGES)) continue
    width += inRanges(code, WIDE_RANGES) ? 2 : 1
  }
  return width
}
