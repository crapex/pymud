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

function inControl(code) {
  return inRanges(code, CONTROL_RANGES)
}

function charDisplayWidth(ch) {
  const code = ch.codePointAt(0)
  if (inControl(code)) return -1
  if (inRanges(code, ZERO_WIDTH_RANGES)) return 0
  return inRanges(code, WIDE_RANGES) ? 2 : 1
}

/**
 * 段感知矫正（链接协议 D6）。
 * 不变量：correctSegments(segs, tabstop).map(s=>s.text).join('') === lineCorrection(segs.map(s=>s.text).join(''), tabstop)
 * 必须复刻 tabCorrection 的怪癖：displayWidth(左侧整串) 遇控制符(
/) 返回 -1，该 tab 恰好补 1 列。
 */
export function correctSegments(segments, tabstop = 8) {
  const src = Array.isArray(segments) ? segments : []
  if (!src.length) return []
  // 1) 宽度矫正逐段进行（无状态，可安全按段套用）
  const widened = src.map((seg) => ({ ...seg, text: widthCorrection(String(seg?.text ?? '')) }))

  // 2) tab 矫正跨段维护累计显示宽度与“是否见过控制符”状态
  let sawControl = false
  let width = 0 // 仅在 !sawControl 时有意义
  const out = []
  for (const seg of widened) {
    let text = String(seg.text ?? '')
    let i = 0
    let buf = ''
    while (i < text.length) {
      // ANSI CSI：不计宽度，原样透传
      if (text[i] === '\x1b') {
        const m = ANSI_RE.exec(text.slice(i, i + 30))
        if (m && m.index === 0) {
          buf += m[0]
          i += m[0].length
          continue
        }
      }
      const ch = text[i]
      if (ch === '\t') {
        const leftWidth = sawControl ? -1 : width
        const tabWidth = tabstop - (((leftWidth % tabstop) + tabstop) % tabstop)
        buf += ' '.repeat(tabWidth)
        if (!sawControl) width += tabWidth
        i += 1
        continue
      }
      const cp = text.codePointAt(i)
      const charStr = String.fromCodePoint(cp)
      const w = charDisplayWidth(charStr)
      if (w < 0) {
        sawControl = true
      } else if (!sawControl) {
        width += w
      }
      buf += charStr
      i += cp > 0xffff ? 2 : 1
    }
    out.push({ ...seg, text: buf })
  }
  return out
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
