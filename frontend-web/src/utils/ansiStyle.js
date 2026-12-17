// ANSI 样式工具：把「前景色 / 背景色」翻译成 ANSI 转义序列（xterm 256 色）。
//
// 存储格式与后端默认一致（``models/settings.py::StyleSettings``）：
//   背景 = `\x1b[48;5;Nm`，前景 = `\x1b[38;5;Nm`（N 是 0-255 的调色板索引）。
// 这些序列被**原样拼进终端文本**，由 xterm 自己解析——这里的职责只是
// 「索引 ↔ 颜色 ↔ 转义码」三者的互转，不碰渲染。
//
// 纯函数，无副作用：便于单测覆盖（tests/utils/ansiStyle.spec.js）。

const ESC = '\x1b'

/** 6×6×6 色立方与灰阶的档位（xterm 标准值）。 */
const CUBE_LEVELS = [0, 95, 135, 175, 215, 255]

/** 把 r/g/b（0-255）拼成 #rrggbb。 */
function rgbToHex(r, g, b) {
  const part = (v) => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, '0')
  return `#${part(r)}${part(g)}${part(b)}`
}

/**
 * xterm 256 色调色板（256 项）：
 *   0-15   系统色（xterm 默认配色）
 *   16-231 6×6×6 色立方
 *   232-255 24 级灰阶
 */
function buildPalette() {
  const palette = []
  const SYSTEM_COLORS = [
    '#000000', '#800000', '#008000', '#808000',
    '#000080', '#800080', '#008080', '#c0c0c0',
    '#808080', '#ff0000', '#00ff00', '#ffff00',
    '#0000ff', '#ff00ff', '#00ffff', '#ffffff',
  ]
  palette.push(...SYSTEM_COLORS)
  for (const r of CUBE_LEVELS) {
    for (const g of CUBE_LEVELS) {
      for (const b of CUBE_LEVELS) {
        palette.push(rgbToHex(r, g, b))
      }
    }
  }
  for (let i = 0; i < 24; i += 1) {
    const v = 8 + i * 10
    palette.push(rgbToHex(v, v, v))
  }
  return palette
}

/** xterm 256 色调色板（索引 = 数组下标）。 */
export const XTERM256_PALETTE = buildPalette()

/** 调色板的 rgb 分量表（换算用，避免每次重算）。 */
const PALETTE_RGB = XTERM256_PALETTE.map((hex) => [
  parseInt(hex.slice(1, 3), 16),
  parseInt(hex.slice(3, 5), 16),
  parseInt(hex.slice(5, 7), 16),
])

/**
 * 调色板索引 → #rrggbb。
 * @param {number} index 0-255
 * @returns {string}
 */
export function xterm256ToHex(index) {
  const i = Math.max(0, Math.min(255, Math.round(Number(index) || 0)))
  return XTERM256_PALETTE[i]
}

/**
 * #rrggbb → 最近的调色板索引（平方距离最近邻）。
 * @param {string} hex
 * @returns {number} 0-255
 */
export function hexToXterm256(hex) {
  const text = String(hex || '').trim()
  const match = /^#?([0-9a-f]{6})$/i.exec(text)
  if (!match) return 0
  const r = parseInt(match[1].slice(0, 2), 16)
  const g = parseInt(match[1].slice(2, 4), 16)
  const b = parseInt(match[1].slice(4, 6), 16)
  let nearest = 0
  let nearestDistance = Infinity
  for (let i = 0; i < PALETTE_RGB.length; i += 1) {
    const [pr, pg, pb] = PALETTE_RGB[i]
    const distance = (pr - r) ** 2 + (pg - g) ** 2 + (pb - b) ** 2
    if (distance < nearestDistance) {
      nearestDistance = distance
      nearest = i
    }
  }
  return nearest
}

/**
 * 解析一段 ANSI 样式 → 前景色 / 背景色的调色板索引。
 *
 * 只认 256 色写法（``\x1b[38;5;Nm`` / ``\x1b[48;5;Nm``）；认不出来时
 * ``recognized`` 为 false，页面据此退回「原始文本」编辑（老配置里可能有
 * 16 色或真彩序列，不能被悄悄改写）。
 *
 * @param {string} text
 * @returns {{bg: number|null, fg: number|null, recognized: boolean, raw: string}}
 */
export function parseAnsiStyle(text) {
  const raw = String(text ?? '')
  const bgMatch = /\x1b\[48;5;(\d{1,3})m/.exec(raw)
  const fgMatch = /\x1b\[38;5;(\d{1,3})m/.exec(raw)
  const toIndex = (match) => {
    if (!match) return null
    const n = Number(match[1])
    return n >= 0 && n <= 255 ? n : null
  }
  const bg = toIndex(bgMatch)
  const fg = toIndex(fgMatch)
  return {
    bg,
    fg,
    // 「有转义但不是 256 色写法」也算没认出来 → 走原始文本兜底
    recognized: bg !== null || fg !== null,
    raw,
  }
}

/**
 * 前景色 / 背景色 → ANSI 序列（背景在前、前景在后，与后端默认一致）。
 * @param {{bg?: number|null, fg?: number|null}} colors
 * @returns {string}
 */
export function buildAnsiStyle({ bg, fg } = {}) {
  let sequence = ''
  if (Number.isInteger(bg) && bg >= 0 && bg <= 255) sequence += `${ESC}[48;5;${bg}m`
  if (Number.isInteger(fg) && fg >= 0 && fg <= 255) sequence += `${ESC}[38;5;${fg}m`
  return sequence
}

/**
 * 把 ANSI 序列显示成人能读的转义码文本（页面上的「生成结果」用）：
 * 真正的 ESC 字符不可见，转成 `\x1b` 文本才看得见。
 * @param {string} text
 * @returns {string}
 */
export function ansiToReadable(text) {
  return String(text ?? '').replace(/\x1b/g, '\\x1b')
}
