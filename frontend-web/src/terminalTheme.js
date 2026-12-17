// 终端主题：把「预设目录 / 自定义配置」解析成 xterm 的 ITheme。
//
// ⚠️ 这里**不能**从 utils/ansiStyle.js 导入 THEME_COLOR_KEYS——该模块没有这个导出，
// 浏览器（dev 模式原生 ESM）会直接抛 SyntaxError 让整个前端起不来；Vite 构建只是
// 降级成警告，死代码被摇掉，生产包反而能跑——这种「构建绿、真机白屏」的坑最费时间。
// 16 个槽位名在本文件自己定义（与后端 models/settings.py 的 TERMINAL_COLOR_KEYS 同名同序）。
export const TERMINAL_COLOR_KEYS = [
  'black', 'red', 'green', 'yellow', 'blue', 'magenta', 'cyan', 'white',
  'brightBlack', 'brightRed', 'brightGreen', 'brightYellow',
  'brightBlue', 'brightMagenta', 'brightCyan', 'brightWhite',
]

export const DEFAULT_TERMINAL_THEME = {
  background: '#1e1e1e',
  foreground: '#d4d4d4',
  cursor: '#ffffff',
  selectionBackground: '#264f78',
  black: '#2e3436', red: '#cc0000', green: '#4e9a06', yellow: '#c4a000',
  blue: '#3465a4', magenta: '#75507b', cyan: '#06989a', white: '#d3d7cf',
  brightBlack: '#555753', brightRed: '#ef2929', brightGreen: '#8ae234',
  brightYellow: '#fce94f', brightBlue: '#729fcf', brightMagenta: '#ad7fa8',
  brightCyan: '#34e2e2', brightWhite: '#eeeeec',
}

const HEX_RE = /^#[0-9a-fA-F]{6}$/
function normHex(value, fallback) {
  return typeof value === 'string' && HEX_RE.test(value.trim()) ? value.trim().toLowerCase() : fallback
}

export function resolveTheme(name, custom, catalog) {
  const themes = catalog?.themes || {}
  const preset = themes[name] || themes.default || null
  // ⚠️ 展开顺序：默认值必须**先**铺底，预设的 background/foreground/selectionBackground
  // 才能覆盖它。写反了（默认值在后）会让预设只剩 16 色板生效、背景永远是默认深色——
  // 浅色预设（如 Solarized Light）会变成「浅色板 + 深色底」，预览也跟着一起错。
  const base = preset ? {
    ...DEFAULT_TERMINAL_THEME,
    background: normHex(preset.background, DEFAULT_TERMINAL_THEME.background),
    foreground: normHex(preset.foreground, DEFAULT_TERMINAL_THEME.foreground),
    cursor: '#ffffff',
    selectionBackground: normHex(preset.selectionBackground, DEFAULT_TERMINAL_THEME.selectionBackground),
    ...(preset.palette || {}),
  } : { ...DEFAULT_TERMINAL_THEME }

  if (name !== 'custom') return base

  const customColors = custom?.colors && typeof custom.colors === 'object' ? custom.colors : {}
  const out = {
    ...base,
    background: normHex(custom?.background, DEFAULT_TERMINAL_THEME.background),
    foreground: normHex(custom?.foreground, DEFAULT_TERMINAL_THEME.foreground),
    cursor: '#ffffff',
    selectionBackground: DEFAULT_TERMINAL_THEME.selectionBackground,
  }
  for (const key of TERMINAL_COLOR_KEYS) {
    out[key] = normHex(customColors[key], DEFAULT_TERMINAL_THEME[key])
  }
  return out
}

// 主题里真正影响画面的字段：背景 / 前景 / 光标 / 选区底色 + 16 个 ANSI 色。
const THEME_COMPARE_KEYS = [
  'background', 'foreground', 'cursor', 'selectionBackground',
  ...TERMINAL_COLOR_KEYS,
]

/**
 * 主题的内容签名：只比较真正影响画面的字段。
 *
 * 用它判断「主题是否真的变了」——`config.terminalTheme` getter 每次求值都返回
 * **新对象**，任何一次配置重载都会触发终端的 theme watcher。若无差别地
 * `term.options.theme = {...}`，xterm 会重建 canvas 字符图集并整屏重绘
 * （表现为每存一个配置字段就闪一下）。
 */
export function themeSignature(theme) {
  if (!theme || typeof theme !== 'object') return ''
  return THEME_COMPARE_KEYS.map((key) => `${key}=${theme[key] ?? ''}`).join('|')
}

export function applyTheme(term, theme) {
  if (!term || !theme) return
  // 内容没变就别动 term.options.theme（理由见 themeSignature 的注释）
  if (term.options?.theme && themeSignature(term.options.theme) === themeSignature(theme)) return
  term.options.theme = { ...theme }
  try {
    term.refresh(0, Math.max(0, (term.rows || 1) - 1))
  } catch {
    // terminal may be disposed
  }
}
