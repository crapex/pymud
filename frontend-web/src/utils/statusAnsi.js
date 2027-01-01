// 状态面板的 ANSI 解析：文本 → 分色片段（runs）。
//
// 为什么状态面板要认 ANSI（docs/design/status-panel.md §6.3）：
// 脚本经常要显示**服务端原文**（战斗伤害、装备描述……），那些原文自带 ANSI 颜色。
// 若面板不解析，ESC 会以字面形式露出来；若让脚本自己剥色，就等于把终端的
// 转义知识塞进每个脚本。解析放在客户端，脚本原样透传即可。
//
// 为什么只认 16 基本前景色：
// - 载荷里出现色值会把协议绑死到某个平台（§1.1 的反面案例）；
// - 16 基本色可以映射到**终端主题色板**（--pymud-term-*），与终端里的同色文本一致，
//   且换终端主题时面板一起换 —— 仍是「颜色走主题变量」（§12.2）；
// - 256 色 / 真彩色是内联 rgb，不参与主题，是「载荷内色值」的变种，一律忽略。
//
// 其它 SGR（下划线 / 闪烁 …）**识别到但忽略**：序列被吃掉，
// 不在面板里留字面残渣，也不改颜色。
// 背景色（40–47 / 100–107）与前景同口径支持，49 / 0 复位回基础背景；
// 256 色 / 真彩色（38/48/58 扩展段）仍整段剥除。
//
// 安全边界（面板禁止 HTML、禁止 innerHTML）：
// - 只输出 { text, color } 数据，组件用 textContent 渲染，天然无 XSS 面；
// - OSC 序列（含 OSC 8 超链接）整段剥除 —— 终端里的 OSC 8 是可点击链接，
//   搬进状态面板会变成协议外的可点元素；
// - 非 SGR 的 CSI（清屏 / 光标移动）剥除：面板是 DOM，不是终端。
//
// 纯函数，不碰 DOM：可单独测，其它平台也能照同一套规则实现。
const ESC = '\x1b'

/**
 * 16 基本前景色 → 终端主题色板变量。
 *
 * 用终端色板（而不是面板语义色）是有意的：ANSI 色的语义就是「终端里的那个颜色」，
 * 面板里的 tone 色是另一套语义（danger / success …），两者不该混。
 */
export const ANSI_FG_VARS = {
  30: 'var(--pymud-term-black)',
  31: 'var(--pymud-term-red)',
  32: 'var(--pymud-term-green)',
  33: 'var(--pymud-term-yellow)',
  34: 'var(--pymud-term-blue)',
  35: 'var(--pymud-term-magenta)',
  36: 'var(--pymud-term-cyan)',
  37: 'var(--pymud-term-white)',
  90: 'var(--pymud-term-bright-black)',
  91: 'var(--pymud-term-bright-red)',
  92: 'var(--pymud-term-bright-green)',
  93: 'var(--pymud-term-bright-yellow)',
  94: 'var(--pymud-term-bright-blue)',
  95: 'var(--pymud-term-bright-magenta)',
  96: 'var(--pymud-term-bright-cyan)',
  97: 'var(--pymud-term-bright-white)',
}

/**
 * 16 基本背景色（40–47 / 100–107）→ 同一个终端主题色板变量。
 *
 * 终端里前景/背景共用同一套调色板槽位；背景色同样走主题变量，换主题一起换。
 * 亮背景只由 100–107 选择，**不随 bold 变化**（bold 只影响前景，与终端一致）。
 */
export const ANSI_BG_VARS = {
  40: ANSI_FG_VARS[30],
  41: ANSI_FG_VARS[31],
  42: ANSI_FG_VARS[32],
  43: ANSI_FG_VARS[33],
  44: ANSI_FG_VARS[34],
  45: ANSI_FG_VARS[35],
  46: ANSI_FG_VARS[36],
  47: ANSI_FG_VARS[37],
  100: ANSI_FG_VARS[90],
  101: ANSI_FG_VARS[91],
  102: ANSI_FG_VARS[92],
  103: ANSI_FG_VARS[93],
  104: ANSI_FG_VARS[94],
  105: ANSI_FG_VARS[95],
  106: ANSI_FG_VARS[96],
  107: ANSI_FG_VARS[97],
}

/** 基本色（30–37）→ 亮色（90–97）：终端里「粗体 + 基本色」画成亮色。 */
const BRIGHT_OF_BASIC = {
  30: 90, 31: 91, 32: 92, 33: 93, 34: 94, 35: 95, 36: 96, 37: 97,
}

/**
 * 跳过一条转义序列，返回结束位置（不含）。
 *
 * 识别的形态：
 * - CSI（ESC [）：参数 + 最终字节（0x40–0x7E），如 ESC[31m / ESC[2J；
 * - OSC（ESC ]）：到 BEL 或 ST（ESC \）为止，如 ESC]8;;url BEL；
 * - DCS / SOS / PM / APC（ESC P / X / ^ / _）：字符串序列，到 ST 为止；
 * - 其它：ESC + 一个字节（两字节序列）。
 */
function skipEscape(src, start) {
  const next = src[start + 1]
  if (next === '[') {
    // CSI：最终字节是 0x40–0x7E
    let i = start + 2
    while (i < src.length) {
      const code = src.charCodeAt(i)
      if (code >= 0x40 && code <= 0x7e) return i + 1
      i += 1
    }
    return src.length
  }
  if (next === ']') {
    // OSC：BEL 或 ST 结束
    let i = start + 2
    while (i < src.length) {
      if (src[i] === '\x07') return i + 1
      if (src[i] === ESC && src[i + 1] === '\\') return i + 2
      i += 1
    }
    return src.length
  }
  if (next === 'P' || next === 'X' || next === '^' || next === '_') {
    // DCS / SOS / PM / APC：到 ST 为止
    let i = start + 2
    while (i < src.length) {
      if (src[i] === ESC && src[i + 1] === '\\') return i + 2
      i += 1
    }
    return src.length
  }
  // 两字节序列（ESC + 1 字节）
  return Math.min(start + 2, src.length)
}

/**
 * 前景色码 → CSS 变量。
 *
 * 粗体 + 基本色（30–37）→ 亮色（90–97）：终端惯例（xterm 的 drawBoldTextInBrightColors）。
 * 亮色不因粗体再升一级。
 */
function fgColor(code, bold) {
  if (code >= 90) return ANSI_FG_VARS[code]
  return ANSI_FG_VARS[bold ? BRIGHT_OF_BASIC[code] : code]
}

/**
 * 解析一段 SGR 参数 → 更新颜色状态。
 *
 * 只认前景色相关的参数；其余（含 256 色 / 真彩色）整段跳过。
 * 注意 38 / 48 / 58 会**吞掉后续参数**（38;5;n / 38;2;r;g;b），
 * 否则 38;5;1 里的 "1" 会被误读成 bold，把后面的基本色升成亮色。
 *
 * 粗体与颜色的先后顺序无关紧要：粗体是「当前前景色」的属性，
 * 所以记的是**色码**（fg）而不是颜色字符串 —— 色码变了要按当前粗体状态重算，
 * 粗体变了也要按当前色码重算。
 */
function applySgr(params, state) {
  for (let i = 0; i < params.length; i += 1) {
    const value = params[i]
    if (value === 38 || value === 48 || value === 58) {
      // 扩展色：跳过整段（5;n 或 2;r;g;b）
      const mode = params[i + 1]
      if (mode === 5) i += 2
      else if (mode === 2) i += 4
      continue
    }
    if (value === 0) {
      state.fg = null
      state.bg = null
      state.bold = false
      state.color = state.base
      state.background = state.baseBackground
    } else if (value === 1) {
      state.bold = true
      if (state.fg !== null) state.color = fgColor(state.fg, true)
    } else if (value === 22) {
      state.bold = false
      if (state.fg !== null) state.color = fgColor(state.fg, false)
    } else if (value === 39) {
      state.fg = null
      state.color = state.base
    } else if (value === 49) {
      state.bg = null
      state.background = state.baseBackground
    } else if (ANSI_FG_VARS[value]) {
      state.fg = value
      state.color = fgColor(value, state.bold)
    } else if (ANSI_BG_VARS[value]) {
      state.bg = value
      state.background = ANSI_BG_VARS[value]
    }
    // 其余参数（下划线、闪烁、未知值）一律忽略
  }
}

/**
 * 文本 → 分色片段数组 [{ text, color, background }]。
 *
 * @param {string} text 原始文本（可能含 ANSI）
 * @param {string} baseColor 基础色：没有 ANSI 颜色时用它（通常是 tone 色 / 宿主缺省色）
 * @param {string | null} [baseBackground] 基础背景：ANSI 49 / 0 复位时回到它（缺省透明）
 * @returns {Array<{text: string, color: string, background: string | null}>} 颜色与背景都相同的相邻片段已合并
 */
export function parseAnsiRuns(text, baseColor, baseBackground = null) {
  const src = String(text ?? '')
  if (!src) return []

  const baseBg = baseBackground ?? null
  const state = {
    color: baseColor,
    background: baseBg,
    fg: null,
    bg: null,
    bold: false,
    base: baseColor,
    baseBackground: baseBg,
  }
  const runs = []
  let buffer = ''
  let i = 0

  const flush = () => {
    if (!buffer) return
    const last = runs[runs.length - 1]
    const bg = state.background ?? null
    if (last && last.color === state.color && (last.background ?? null) === bg) last.text += buffer
    else runs.push({ text: buffer, color: state.color, background: bg })
    buffer = ''
  }

  while (i < src.length) {
    const esc = src.indexOf(ESC, i)
    if (esc === -1) {
      buffer += src.slice(i)
      break
    }
    buffer += src.slice(i, esc)
    const end = skipEscape(src, esc)
    // 只有 SGR（最终字节 'm'）才改状态，其余转义序列只被剥除
    if (src[esc + 1] === '[' && src[end - 1] === 'm') {
      flush()
      const body = src.slice(esc + 2, end - 1)
      const params = body === '' ? [0] : body.split(';').map((p) => {
        const n = Number(p)
        return Number.isFinite(n) ? n : 0
      })
      applySgr(params, state)
    }
    i = end
  }
  flush()
  return runs
}
