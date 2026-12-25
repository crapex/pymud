// 终端调色板（D-R2 / P1）—— 引擎给的 cell 样式 → 画的时候用的颜色。
//
// **口径来源（官方权威产物）**：xterm.js 5.5 的官方实现
// `src/browser/services/ThemeService.ts`（可从 xterm.js 源码取得），本模块的 256 色表与它的
// `DEFAULT_ANSI_COLORS` 生成逻辑**逐行一致**：
//
//   · 16 色槽位：主题的 black..brightWhite —— 与 xterm.js 的 `ITheme` **同名同序**，
//     也与后端 `models/settings.py` 的 `TERMINAL_COLOR_KEYS` 同名同序（已冻结口径）；
//   · 256 色表：0–15 → 16 色槽位；
//     16–231 → 6×6×6 立方体：v = [0x00, 0x5f, 0x87, 0xaf, 0xd7, 0xff]，
//              索引 = 16 + 36R + 6G + B（R/G/B ∈ 0..5）；
//     232–255 → 灰阶：c = 8 + 10 × (i - 232)；
//   · 真彩（tag=2）：引擎给的 RGB 三分量**直传**（不做 256 色量化）；
//   · 无色（tag=0）：fg → 主题 foreground，bg → 主题 background。
//
// **引擎侧的颜色编码**（见 core/bindings/style.ts 的 StyleColor）：
//   tag=0 → 无色；tag=1 → 调色板（value = 256 色表的**完整索引**，0..255）；
//   tag=2 → RGB（value = [r, g, b] 三分量）。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

import type { CellStyle, StyleColor } from '../../core/bindings/style.ts'
import { boldUsesBright, type BoldMode } from './styleModes.ts'

/**
 * 16 个 ANSI 槽位名（顺序 = 调色板索引 0..15）。
 *
 * 与 xterm.js 的 `ITheme`、v1 的 `src/terminalTheme.js`、后端
 * `models/settings.py` 的 `TERMINAL_COLOR_KEYS` **同名同序** —— 三方一致由
 * tests/render/palette.test.ts 的交叉校验钉住。
 */
export const ANSI_COLOR_KEYS = [
  'black', 'red', 'green', 'yellow', 'blue', 'magenta', 'cyan', 'white',
  'brightBlack', 'brightRed', 'brightGreen', 'brightYellow',
  'brightBlue', 'brightMagenta', 'brightCyan', 'brightWhite',
] as const

/** 终端主题（形状与 xterm.js 的 `ITheme` 一致）。 */
export interface TerminalTheme {
  /** 默认前景色（无 SGR 颜色的文字）。 */
  foreground: string
  /** 默认背景色。 */
  background: string
  /** 光标色。 */
  cursor: string
  /** 选区底色。 */
  selectionBackground: string
  /** 16 个 ANSI 槽位（键名见 {@link ANSI_COLOR_KEYS}）。 */
  [slot: string]: string | undefined
}

/**
 * 内核默认主题（xterm.js 的官方默认值）。
 *
 * 只是**兜底**：业务侧总是通过 `resolveTheme()` 传自己的主题进来
 * （形状相同 → 直接替换即可）。
 */
export const DEFAULT_TERMINAL_THEME: TerminalTheme = {
  foreground: '#ffffff',
  background: '#000000',
  cursor: '#ffffff',
  selectionBackground: 'rgba(255, 255, 255, 0.3)',
  black: '#2e3436', red: '#cc0000', green: '#4e9a06', yellow: '#c4a000',
  blue: '#3465a4', magenta: '#75507b', cyan: '#06989a', white: '#d3d7cf',
  brightBlack: '#555753', brightRed: '#ef2929', brightGreen: '#8ae234',
  brightYellow: '#fce94f', brightBlue: '#729fcf', brightMagenta: '#ad7fa8',
  brightCyan: '#34e2e2', brightWhite: '#eeeeec',
}

/** 6×6×6 立方体的 6 档亮度（xterm.js 官方表）。 */
const CUBE_LEVELS = [0x00, 0x5f, 0x87, 0xaf, 0xd7, 0xff]

/** 两字节十六进制（xterm.js 的 channels.toCss 同格式：小写 6 位）。 */
function toHex(r: number, g: number, b: number): string {
  const h = (v: number): string => v.toString(16).padStart(2, '0')
  return `#${h(r)}${h(g)}${h(b)}`
}

/**
 * 16 色槽位取色（索引 0..15）。
 *
 * @param index 调色板索引
 * @param theme 主题
 * @returns 主题里该槽位的颜色；索引越界或槽位缺失 → undefined
 */
export function ansiSlotColor(index: number, theme: TerminalTheme): string | undefined {
  const key = ANSI_COLOR_KEYS[index]
  if (!key) return undefined
  const value = theme[key]
  return typeof value === 'string' && value ? value : undefined
}

/**
 * 256 色表里 16..255 的颜色（立方体 + 灰阶）。
 *
 * @param index 调色板索引（16..255）
 * @returns `#rrggbb`；索引越界 → undefined
 */
export function palette256Color(index: number): string | undefined {
  if (!Number.isInteger(index) || index < 16 || index > 255) return undefined
  if (index <= 231) {
    const i = index - 16
    const r = CUBE_LEVELS[Math.floor(i / 36)] as number
    const g = CUBE_LEVELS[Math.floor(i / 6) % 6] as number
    const b = CUBE_LEVELS[i % 6] as number
    return toHex(r, g, b)
  }
  const c = 8 + (index - 232) * 10
  return toHex(c, c, c)
}

/**
 * 解析引擎给的颜色 → CSS 颜色串。
 *
 * @param color   引擎的颜色（tag + 值）
 * @param theme   主题（16 色槽位 / foreground / background 的来源）
 * @param fallback 无色时用的兜底色
 */
export function resolveStyleColor(
  color: StyleColor,
  theme: TerminalTheme,
  fallback: string,
): string {
  if (color.tag === 2 && Array.isArray(color.value)) {
    const [r, g, b] = color.value
    return toHex(r, g, b)
  }
  if (color.tag === 1 && typeof color.value === 'number') {
    const slot = ansiSlotColor(color.value, theme)
    if (slot) return slot
    const cube = palette256Color(color.value)
    if (cube) return cube
  }
  return fallback
}

/** 一个 cell 解出来的前景 / 背景色。 */
export interface CellColors {
  fg: string
  bg: string
}

/**
 * **bold 的亮色映射**（D-R6）：ANSI bold 不再合成粗体 → 改用**亮色**表达。
 *
 * 口径（ANSI 惯例，ghostty 的 `bold_is_bright` 缺省开、xterm.js 同款）：
 * 前景是 16 色槽位的**普通色**（索引 0..7）+ bold → 换成对应的**亮色**
 * （索引 + 8）。
 *
 * ⚠️ **不映射**的情形（没有对应的亮色）：
 *   · 真彩（tag=2）；
 *   · 256 色（索引 ≥ 16）；
 *   · 默认色（tag=0 → 主题的 foreground，本来就是亮色）。
 */
function brightenIfBold(
  bold: boolean,
  color: string,
  source: StyleColor,
  theme: TerminalTheme,
): string {
  if (!bold) return color
  if (source.tag !== 1) return color
  const value = source.value
  if (typeof value !== 'number' || value < 0 || value > 7) return color
  return ansiSlotColor(value + 8, theme) ?? color
}

/**
 * 解析一个 cell 的前景 / 背景色（含 inverse 互换 + bold 的亮色映射）。
 *
 * inverse 的语义与 xterm.js 一致：**前景与背景互换**（含「默认色」那一侧）。
 */
export function resolveCellColors(
  style: CellStyle,
  theme: TerminalTheme,
  boldMode: BoldMode = 'bright_bold',
): CellColors {
  const fg = resolveStyleColor(style.fg, theme, theme.foreground)
  const bg = resolveStyleColor(style.bg, theme, theme.background)
  const bright = boldUsesBright(style.flags.bold, boldMode)
  if (style.flags.inverse) {
    // 互换后：前景 = 原背景 → bold 的亮色映射作用在**原背景**这个来源上
    return { fg: brightenIfBold(bright, bg, style.bg, theme), bg: fg }
  }
  return { fg: brightenIfBold(bright, fg, style.fg, theme), bg }
}

/**
 * 给颜色加透明度（faint 属性用）。
 *
 * 只认 `#rrggbb`（主题与本模块产出的颜色都是这个格式）；认不出就原样返回。
 */
export function withAlpha(color: string, alpha: number): string {
  const m = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(color)
  if (!m) return color
  const r = parseInt(m[1] as string, 16)
  const g = parseInt(m[2] as string, 16)
  const b = parseInt(m[3] as string, 16)
  return `rgba(${r},${g},${b},${alpha})`
}
