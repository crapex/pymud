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

// ── 主窗体（首页 chrome）主题变量 ────────────────────────────────
//
// 终端主题的背景 / 前景顺带投影到主窗体的各个「面」：概览表、状态栏、右侧面板、
// 顶栏菜单、命令行…… 投影方式只有一个 —— CSS 变量。
//
// 为什么用变量而不是让每个组件自己算：主窗体有十来个互相独立的组件，
// 同一份派生规则复制 N 遍，就等于改一次算法要改 N 处，漏一处就出现
// 「某个面板没跟着变」。变量注入一次、组件只引用，漏不掉。
//
// 作用域：变量挂在**主窗体根节点**（Home.vue 视图根 div）上，不挂 :root ——
// 编辑器页即使同文档路由跳转，也不会被波及（见 useThemeVars.js）。
// 注意不是挂在 AppShell 上：触发器测试浮窗是 AppShell 的兄弟节点，只挂 AppShell
// 的话浮窗拿不到变量（见 Home.vue 的注释）。
export const WINDOW_THEME_VARS = {
  background: '--pymud-window-bg',
  foreground: '--pymud-window-fg',
  hover: '--pymud-window-hover',
  selected: '--pymud-window-selected',
  line: '--pymud-window-line',
  selection: '--pymud-window-selection',
}

// 16 个 ANSI 色的 CSS 变量：DOM 侧（上半年历史窗 / 触发器预览）的 ANSI 文本
// 靠它们与终端**同一套色板**。变量名与 ansi_up 的 class 名一一对应：
// class="ansi-<name>-fg" → var(--pymud-term-<name>)，
// <name> 是槽位名的 kebab 形式（brightBlack → bright-black）。
export const TERM_COLOR_VARS = {
  black: '--pymud-term-black',
  red: '--pymud-term-red',
  green: '--pymud-term-green',
  yellow: '--pymud-term-yellow',
  blue: '--pymud-term-blue',
  magenta: '--pymud-term-magenta',
  cyan: '--pymud-term-cyan',
  white: '--pymud-term-white',
  brightBlack: '--pymud-term-bright-black',
  brightRed: '--pymud-term-bright-red',
  brightGreen: '--pymud-term-bright-green',
  brightYellow: '--pymud-term-bright-yellow',
  brightBlue: '--pymud-term-bright-blue',
  brightMagenta: '--pymud-term-bright-magenta',
  brightCyan: '--pymud-term-bright-cyan',
  brightWhite: '--pymud-term-bright-white',
}

// 悬停 / 选中 / 描边底色由**前景色**派生：写死的深蓝（#04395e）配上浅色主题的
// 前景会糊成一片（浅灰字压深蓝底，几乎读不出来）。派生色在明暗两套主题下
// 都保得住对比度，且不必为每个主题手写一套配色。
const HOVER_ALPHA = 0.12
const SELECTED_ALPHA = 0.2
const LINE_ALPHA = 0.4

/** '#rrggbb' → 'rgba(r,g,b,a)'；不是 6 位 hex 就原样返回。 */
function hexToRgba(hex, alpha) {
  const m = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/.exec(hex)
  if (!m) return hex
  const [r, g, b] = [m[1], m[2], m[3]].map((part) => parseInt(part, 16))
  return `rgba(${r},${g},${b},${alpha})`
}

/**
 * 把解析好的终端主题投影成主窗体的 CSS 变量（内联 style 用）。
 *
 * 只投影背景 / 前景 + 三个由前景派生的交互色；边框、弱化灰、强调色等
 * 「其他颜色」保持原样（用户明确说过不必处理）。
 */
export function windowThemeStyle(theme) {
  const bg = normHex(theme?.background, DEFAULT_TERMINAL_THEME.background)
  const fg = normHex(theme?.foreground, DEFAULT_TERMINAL_THEME.foreground)
  const out = {
    [WINDOW_THEME_VARS.background]: bg,
    [WINDOW_THEME_VARS.foreground]: fg,
    [WINDOW_THEME_VARS.hover]: hexToRgba(fg, HOVER_ALPHA),
    [WINDOW_THEME_VARS.selected]: hexToRgba(fg, SELECTED_ALPHA),
    [WINDOW_THEME_VARS.line]: hexToRgba(fg, LINE_ALPHA),
    [WINDOW_THEME_VARS.selection]: normHex(theme?.selectionBackground, DEFAULT_TERMINAL_THEME.selectionBackground),
  }
  // 16 个 ANSI 色：DOM 侧的 ANSI 文本（历史窗 / 触发器预览）靠它们与终端同色
  for (const key of TERMINAL_COLOR_KEYS) {
    out[TERM_COLOR_VARS[key]] = normHex(theme?.[key], DEFAULT_TERMINAL_THEME[key])
  }
  return out
}
