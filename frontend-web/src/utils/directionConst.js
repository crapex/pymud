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
