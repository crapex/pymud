// UI 亮度档位与应用中性色板。
//
// 为什么需要这一层：终端主题（`terminal.theme`）描述的是**一块 xterm 画布长什么样**
// ——背景 / 前景 / 16 色 ANSI 槽位 / 选区色。而界面其余部分——边框、次要文字、
// 强调色、面板底——是**应用 UI 的中性色**，跟 ANSI 槽位没有一一对应关系：
// 把「代码关键字色」映射到 ansi-blue 只会更难读。
//
// 但它们仍需跟随主题，否则浅色主题下会拼出三套配色：
// 「米色终端 + 深灰边框 + 纯白 EP 弹层」。所以这里把终端主题压成一个**二值档位**
// （亮底 / 暗底），再由档位选出一整套中性色。
//
// 判定依据是**背景色的相对亮度**（WCAG 定义），不是预设名单：自定义主题的底色
// 是任意的，按名单判会漏。阈值取 0.5 —— WCAG 区分「亮底 / 暗底」的惯例值；
// 内置 9 套预设里只有 solarized-light 是亮底，其余 8 套的底色亮度都远在阈值
// 另一侧（默认主题 L≈0.013，solarized-light L≈0.92），阈值怎么微调都不影响
// 内置预设的判定结果。
//
// ⚠️ **暗色档位的取值 = 改动前写死的 VS Code 深色常量**，像素级不变。
// 这是回归钉桩：暗色主题下的界面必须与改动前一致，浅色才是新增能力。
import { DEFAULT_TERMINAL_THEME } from './terminalTheme.js'

// ── 变量名 ──────────────────────────────────────────────────────
export const UI_THEME_VARS = {
  surface: '--pymud-ui-surface',
  surface2: '--pymud-ui-surface-2',
  border: '--pymud-ui-border',
  fg: '--pymud-ui-fg',
  fgStrong: '--pymud-ui-fg-strong',
  dim: '--pymud-ui-dim',
  dim2: '--pymud-ui-dim-2',
  accent: '--pymud-ui-accent',
  accent2: '--pymud-ui-accent-2',
  warning: '--pymud-ui-warning',
  danger: '--pymud-ui-danger',
  success: '--pymud-ui-success',
  warningBg: '--pymud-ui-warning-bg',
  dangerBg: '--pymud-ui-danger-bg',
  infoBg: '--pymud-ui-info-bg',
  successBg: '--pymud-ui-success-bg',
  // WS 状态指示灯专用（绿 / 黄 / 红）：深色底用亮色、浅色底用普通色；
  // 不复用 ui-success/warning/danger（那组是配置校验 / 错误文案等的中低饱和语义色）。
  wsOpen: '--pymud-ui-ws-open',
  wsConnecting: '--pymud-ui-ws-connecting',
  wsClosed: '--pymud-ui-ws-closed',
}

// ── 暗色档位（= 改动前的 VS Code 深色常量） ────────────────────
export const UI_DARK_VALUES = {
  surface: '#252526',
  surface2: '#2d2d30',
  border: '#3c3c3c',
  fg: '#d4d4d4',
  fgStrong: '#e5e5e5',
  dim: '#858585',
  dim2: '#8c8c8c',
  accent: '#007acc',
  accent2: '#0e639c',
  warning: '#d18616',
  danger: '#f14c4c',
  success: '#89d185',
  warningBg: '#3a3320',
  dangerBg: '#3b1d1d',
  infoBg: '#2f5a7a',
  successBg: '#2f6b41',
  wsOpen: '#3fb950',
  wsConnecting: '#e3b341',
  wsClosed: '#f85149',
}

// ── 亮色档位（VS Code Light 风格的浅色中性色） ──────────────────
export const UI_LIGHT_VALUES = {
  surface: '#f3f3f3',
  surface2: '#ffffff',
  border: '#d4d4d4',
  fg: '#333333',
  fgStrong: '#1f1f1f',
  dim: '#6e6e6e',
  dim2: '#9a9a9a',
  accent: '#0a5fb4',
  accent2: '#0060a0',
  warning: '#a06000',
  danger: '#c42b1c',
  success: '#1a7f37',
  warningBg: '#fff4d6',
  dangerBg: '#fdecea',
  infoBg: '#e3f0fb',
  successBg: '#e7f6ec',
  wsOpen: '#1a7f37',
  wsConnecting: '#9a6700',
  wsClosed: '#cf222e',
}

/**
 * 颜色的相对亮度（WCAG 2.1 定义）。
 *
 * 取 0–1；非法输入按 0（最暗）处理 —— 调用方据此判「亮底 / 暗底」，
 * 拿不准时宁可当暗色（暗色是本项目的默认值）。
 */
export function relativeLuminance(hex) {
  const m = /^#([0-9a-fA-F]{6})$/.exec(String(hex ?? '').trim())
  if (!m) return 0
  const n = parseInt(m[1], 16)
  const chan = (v) => {
    const c = v / 255
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  }
  return (
    0.2126 * chan((n >> 16) & 255) +
    0.7152 * chan((n >> 8) & 255) +
    0.0722 * chan(n & 255)
  )
}

/** 亮暗分档的阈值（WCAG 惯例值）。 */
const DARK_LUMINANCE_THRESHOLD = 0.5

/**
 * 终端主题 → 亮暗档位。
 *
 * 只看**背景色**：终端画布的底色决定了这块区域整体是亮是暗。
 * 前景色不参与判定（深色主题配浅色前景是常见组合，用前景判会翻车）。
 */
export function isDarkTheme(theme) {
  const bg = theme?.background
  const hex = typeof bg === 'string' && /^#[0-9a-fA-F]{6}$/.test(bg.trim())
    ? bg.trim().toLowerCase()
    : DEFAULT_TERMINAL_THEME.background
  return relativeLuminance(hex) < DARK_LUMINANCE_THRESHOLD
}

/**
 * 档位 → CSS 变量表。
 * @param {boolean} isDark true = 暗色档位
 * @returns {Record<string, string>} CSS 变量名 → 颜色值
 */
export function uiThemeStyle(isDark) {
  /** @type {Record<string, string | undefined>} */
  const table = isDark ? UI_DARK_VALUES : UI_LIGHT_VALUES
  /** @type {Record<string, string | undefined>} */
  const out = {}
  for (const [key, name] of Object.entries(UI_THEME_VARS)) {
    out[name] = table[key]
  }
  return out
}
