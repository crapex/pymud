// 方向常量表：抄自 newpkuxkx/script/common.py 的 DIRS_ABBR（26 项）+ enter/out。
// 前端不能 import Python，因此本文件是唯一一份前端词表；上游变动时需人工同步。
// 分解/全称还原规则见 docs/design/direction-pad.md §2、§4 步骤 1。
// 纯常量与纯函数：不依赖 Vue / DOM / store，可直接单测。

// 28 项标准方向白名单（26 空间方向 + enter/out）。
export const STANDARD_CODES = [
  'd', 'e', 'ed', 'enter', 'eu', 'n', 'nd', 'ne', 'ned', 'neu', 'nu', 'nw', 'nwd', 'nwu',
  'out', 's', 'sd', 'se', 'sed', 'seu', 'su', 'sw', 'swd', 'swu', 'u', 'w', 'wd', 'wu',
]

export const STANDARD_CODE_SET = new Set(STANDARD_CODES)

// 缩写 → 全称。enter/out 在上游没有全称，悬停时直接用原码。
export const FULL_NAMES = {
  d: 'down',
  e: 'east',
  ed: 'eastdown',
  enter: 'enter',
  eu: 'eastup',
  n: 'north',
  nd: 'northdown',
  ne: 'northeast',
  ned: 'northeastdown',
  neu: 'northeastup',
  nu: 'northup',
  nw: 'northwest',
  nwd: 'northwestdown',
  nwu: 'northwestup',
  out: 'out',
  s: 'south',
  sd: 'southdown',
  se: 'southeast',
  sed: 'southeastdown',
  seu: 'southeastup',
  su: 'southup',
  sw: 'southwest',
  swd: 'southwestdown',
  swu: 'southwestup',
  u: 'up',
  w: 'west',
  wd: 'westdown',
  wu: 'westup',
}

// 全称（忽略大小写）→ 简称反查表；enter/out 全称与简称相同。
export const ABBR_BY_FULL_NAME = Object.fromEntries(
  Object.entries(FULL_NAMES).map(([abbr, full]) => [full.toLowerCase(), abbr]),
)

/**
 * 方向 token 规范化（忽略大小写）：
 * - 标准简称（含大写/首尾空格）→ 小写简称；
 * - 标准全称（如 southwestup / SOUTHWESTUP）→ 简称 swu；
 * - 未知方向码保持 trim 后的原值（不转小写），继续走「更多方向」下拉；
 * - 非字符串 / 空串 → null。
 *
 * @param {unknown} raw
 * @returns {string | null}
 */
export function normalizeDirectionToken(raw) {
  if (typeof raw !== 'string') return null
  const token = raw.trim()
  if (!token) return null
  const lower = token.toLowerCase()
  if (STANDARD_CODE_SET.has(lower)) return lower
  const abbr = ABBR_BY_FULL_NAME[lower]
  if (abbr) return abbr
  return token
}

// 8 个水平方位（真方位角，0° = 正北，顺时针）。
export const BEARINGS = {
  N: 0,
  NE: 45,
  E: 90,
  SE: 135,
  S: 180,
  SW: 225,
  W: 270,
  NW: 315,
}

// 层序：内 = 上、中 = 平、外 = 下（决策 D1）。
export const LEVEL_ORDER = ['up', 'flat', 'down']

// 合并环的层角标（单层环不画）。
export const LEVEL_MARK = { up: '↑', flat: '', down: '↓' }

// 几何常量（docs/design/direction-pad.md §8.3）。
export const MIN_D = 72
/**
 * 四环全满（3 个外环 + 中心轮毂）时，单环径向厚度占盘直径的比例：
 * 单环厚度 = R / 4 = (D / 2) / 4 = D / 8。
 * enter/out 底栏矩形高度与环宽保持同一口径。
 */
export const PAD_FULL_RING_PARTS = 4
export const PAD_BAR_HEIGHT_RATIO = 1 / (PAD_FULL_RING_PARTS * 2)
export const CAP = 22.5
export const BASE_SLOT = 45
export const MAX_SPAN = 90
export const MAX_DRIFT = 11.25

// Pad 配置上下界与默认值（§8.6；范围由前端 clamp）。
export const PAD_LIMITS = {
  max_size: { min: 80, max: 400, default: 160 },
  right_gap: { min: 0, max: 64, default: 12 },
  bottom_gap: { min: 0, max: 64, default: 8 },
}

// 响应式字号与底栏三列布局基准（默认值对应盘径 160 / 字号 14 的既有视觉）。
export const PAD_DEFAULT_DIAMETER = PAD_LIMITS.max_size.default
export const PAD_LABEL_FONT_MIN = 10
export const PAD_LABEL_FONT_MAX = 16
// 盘径大于默认值时的原有放大斜率（D × 0.075）。
export const PAD_LABEL_FONT_GROW_RATIO = 0.075
// 以下比例均以字号 em 计：14px 时 gap=4px、▾ 最小宽=24px，与旧视觉对齐。
export const PAD_BAR_GAP_EM = 4 / 14
export const PAD_BAR_MORE_MIN_EM = 24 / 14
export const PAD_BAR_COLUMN_COUNT = 3

/**
 * 方向 Pad 标签字号（环标签与底栏共用）。
 *
 * - D < 默认盘径：按 D / 160 比例缩小基准终端字号（下限 PAD_LABEL_FONT_MIN）；
 * - D >= 默认盘径：沿用原 D × 0.075 放大逻辑（上限 PAD_LABEL_FONT_MAX）；
 * - 默认盘径处与原公式完全一致。
 *
 * @param {number} diameter 盘直径 D（px）
 * @param {number} termFontSize 终端字号（px）
 * @returns {number} 字号（px）
 */
export function padLabelFontSize(diameter, termFontSize = 13) {
  const d = Number.isFinite(diameter) && diameter > 0 ? diameter : 0
  const term = Number.isFinite(termFontSize) && termFontSize > 0 ? termFontSize : 13
  const scale = Math.min(1, d / PAD_DEFAULT_DIAMETER)
  return Math.min(
    PAD_LABEL_FONT_MAX,
    Math.max(
      PAD_LABEL_FONT_MIN,
      Math.max(term * scale, d * PAD_LABEL_FONT_GROW_RATIO),
    ),
  )
}

/**
 * 底栏三列布局度量（全部由盘径 D 与字号推导）。
 *
 * 基准列宽扣除最多三按钮之间的两处 gap：3 × base + 2 × gap = D。
 * `moreMin` 是最右「更多方向」▾ 被压缩时的最小可点击宽度。
 *
 * @param {number} diameter 盘直径 D（px）
 * @param {number} labelFontSize 底栏字号（px）
 * @returns {{gap:number, columnBase:number, moreMin:number}}
 */
export function padBarMetrics(diameter, labelFontSize) {
  const d = Number.isFinite(diameter) && diameter > 0 ? diameter : 0
  const fs = Number.isFinite(labelFontSize) && labelFontSize > 0
    ? labelFontSize
    : PAD_LABEL_FONT_MIN
  const gap = fs * PAD_BAR_GAP_EM
  const columnBase = Math.max(0, (d - gap * 2) / PAD_BAR_COLUMN_COUNT)
  const moreMin = fs * PAD_BAR_MORE_MIN_EM
  return { gap, columnBase, moreMin }
}

const NS_NAMES = { n: 'north', s: 'south' }
const EW_NAMES = { e: 'east', w: 'west' }
const V_NAMES = { u: 'up', d: 'down' }

const BEARING_BY_NS_EW = {
  n: 0,
  ne: 45,
  e: 90,
  se: 135,
  s: 180,
  sw: 225,
  w: 270,
  nw: 315,
}

const DIR_BY_BEARING = {
  0: 'N',
  45: 'NE',
  90: 'E',
  135: 'SE',
  180: 'S',
  225: 'SW',
  270: 'W',
  315: 'NW',
}

/**
 * 把一个标准方向码拆成 NS / EW / V 分量，并推出水平方位与层。
 * 非标准或形状不合法时返回 null。
 * @param {string} code
 * @returns {null | {code:string, ns:string|null, ew:string|null, v:string|null,
 *   bearing:number|null, level:'up'|'flat'|'down'|null, dir:string|null}}
 */
export function decomposeCode(code) {
  if (typeof code !== 'string') return null
  const s = code.trim()
  if (!s) return null

  if (s === 'enter' || s === 'out') {
    return { code: s, ns: null, ew: null, v: null, bearing: null, level: null, dir: null }
  }

  let rest = s
  let v = null
  if (s.length > 1 && (s.endsWith('u') || s.endsWith('d'))) {
    v = s.slice(-1)
    rest = s.slice(0, -1)
  } else if (s === 'u' || s === 'd') {
    v = s
    rest = ''
  }

  let ns = null
  let ew = null
  for (const ch of rest) {
    if (ch === 'n' || ch === 's') {
      if (ns) return null
      ns = ch
    } else if (ch === 'e' || ch === 'w') {
      if (ew) return null
      ew = ch
    } else {
      return null
    }
  }

  // 纯 u/d：没有水平方位，不进罗盘。
  if (!ns && !ew) {
    if (!v) return null
    return { code: s, ns: null, ew: null, v, bearing: null, level: v === 'u' ? 'up' : 'down', dir: null }
  }

  const bearing = BEARING_BY_NS_EW[`${ns || ''}${ew || ''}`]
  if (bearing === undefined) return null

  return {
    code: s,
    ns,
    ew,
    v,
    bearing,
    level: v ? (v === 'u' ? 'up' : 'down') : 'flat',
    dir: DIR_BY_BEARING[bearing],
  }
}

/**
 * 方向码 → 可读全称。规则：NS + EW + V 三段拼接（§2.1）。
 * enter/out 直接返回原码。非标准码返回空串。
 * @param {string} code
 * @returns {string}
 */
export function fullNameOf(code) {
  if (code === 'enter' || code === 'out') return code
  const d = decomposeCode(code)
  if (!d) return ''
  return `${NS_NAMES[d.ns] || ''}${EW_NAMES[d.ew] || ''}${V_NAMES[d.v] || ''}`
}
