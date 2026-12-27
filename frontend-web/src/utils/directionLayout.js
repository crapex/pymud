// 罗盘几何：标准方向数组 → 区域数组（环层 + 角度窗口 + SVG path + 标签坐标）。
// 算法见 docs/design/direction-pad.md §3（径向轴 / 角向轴）与 §4 步骤 2～5。
// 纯函数：不依赖 Vue / DOM / store，几何正确性由单测锁住。
import {
  BASE_SLOT,
  CAP,
  LEVEL_MARK,
  LEVEL_ORDER,
  STANDARD_CODE_SET,
  decomposeCode,
  normalizeDirectionToken,
} from './directionConst.js'

// 盘面半径（SVG 用户坐标）。调用方用 viewBox="-100 -100 200 200"。
const RADIUS = 100

// 标准方向按码去重，分成「有水平方位的环方向」与「纯垂直 u/d 轮毂方向」。
function collectSpatialDirs(codes) {
  const dirs = []
  const hubs = []
  if (!Array.isArray(codes)) return { dirs, hubs }
  const seen = new Set()
  for (const raw of codes) {
    // 同时接受简称与全称（忽略大小写），统一按简称生成几何区域。
    const code = normalizeDirectionToken(raw)
    if (!code || seen.has(code) || !STANDARD_CODE_SET.has(code)) continue
    seen.add(code)
    const dir = decomposeCode(code)
    if (!dir) continue
    if (dir.bearing !== null) dirs.push(dir)
    else if (dir.code === 'u' || dir.code === 'd') hubs.push(dir)
  }
  return { dirs, hubs }
}

// 把「按竖直顺序排列的在场层」切成连续段；每段 = 一个环。
// 合法条件：段内不得出现同一真方位（否则径向重叠）。
function partitionRings(levels, dirs) {
  const n = levels.length
  const valid = []

  for (let mask = 0; mask < 1 << Math.max(0, n - 1); mask += 1) {
    const segments = []
    let current = [levels[0]]
    for (let i = 0; i < n - 1; i += 1) {
      if (mask & (1 << i)) {
        segments.push(current)
        current = [levels[i + 1]]
      } else {
        current.push(levels[i + 1])
      }
    }
    segments.push(current)

    const ok = segments.every((segment) => {
      const bearings = dirs.filter((d) => segment.includes(d.level)).map((d) => d.bearing)
      return new Set(bearings).size === bearings.length
    })
    if (ok) valid.push(segments)
  }

  // 最少段数 → 最外段尽量单层 → 段内层数自内向外递增最少者。
  const score = (segments) => [
    segments.length,
    segments[segments.length - 1].length > 1 ? 1 : 0,
    segments.reduce((sum, segment, i) => sum + segment.length * (i + 1), 0),
  ]
  valid.sort((a, b) => {
    const sa = score(a)
    const sb = score(b)
    for (let i = 0; i < sa.length; i += 1) {
      if (sa[i] !== sb[i]) return sa[i] - sb[i]
    }
    return 0
  })
  return valid[0]
}

// 角向轴：8 个基准槽 + 对称优先、单侧兜底的生长规则。
function angularWindows(bearings) {
  const present = new Set(bearings.map((b) => Math.round(b / BASE_SLOT) % 8))
  const windows = new Map()

  for (const bearing of bearings) {
    const i = Math.round(bearing / BASE_SLOT) % 8

    // 顺时针侧：紧邻的空槽，45° 整槽归本方位，或与另一侧相邻方位平分 22.5°。
    let gainCw = 0
    const cw = (i + 1) % 8
    if (!present.has(cw)) {
      const ccwOfCw = (cw + 7) % 8
      const cwOfCw = (cw + 1) % 8
      if (present.has(ccwOfCw) && present.has(cwOfCw)) gainCw += BASE_SLOT / 2
      else if (present.has(ccwOfCw)) gainCw += BASE_SLOT
    }

    // 逆时针侧（屏幕左侧、角度减小方向）同理。
    let gainCcw = 0
    const ccw = (i + 7) % 8
    if (!present.has(ccw)) {
      const ccwOfCcw = (ccw + 7) % 8
      const cwOfCcw = (ccw + 1) % 8
      if (present.has(ccwOfCcw) && present.has(cwOfCcw)) gainCcw += BASE_SLOT / 2
      else if (present.has(cwOfCcw)) gainCcw += BASE_SLOT
    }

    const growLeft = Math.min(gainCcw, CAP)
    const growRight = Math.min(gainCw, CAP)
    const span = BASE_SLOT + growLeft + growRight
    const a0 = (bearing - BASE_SLOT / 2 - growLeft + 360) % 360
    windows.set(bearing, { a0, a1: a0 + span })
  }

  return windows
}

const fmt = (value) => Number(value.toFixed(3))

// θ 从正北起、顺时针；0° 在屏幕上方。
function polar(angle, radius) {
  const rad = (angle * Math.PI) / 180
  return { x: fmt(radius * Math.sin(rad)), y: fmt(-radius * Math.cos(rad)) }
}

// 环形扇区：外弧 → 径向线 → 内弧 → 径向线 → 闭合。
function sectorPath(a0, a1, r0, r1) {
  const span = a1 - a0
  const large = span > 180 ? 1 : 0
  const outerStart = polar(a0, r1)
  const outerEnd = polar(a1, r1)

  if (r0 <= 0) {
    return `M 0 0 L ${outerStart.x} ${outerStart.y} A ${r1} ${r1} 0 ${large} 1 ${outerEnd.x} ${outerEnd.y} Z`
  }

  const innerEnd = polar(a1, r0)
  const innerStart = polar(a0, r0)
  return (
    `M ${outerStart.x} ${outerStart.y} ` +
    `A ${r1} ${r1} 0 ${large} 1 ${outerEnd.x} ${outerEnd.y} ` +
    `L ${innerEnd.x} ${innerEnd.y} ` +
    `A ${r0} ${r0} 0 ${large} 0 ${innerStart.x} ${innerStart.y} Z`
  )
}

// 标签归一化坐标（÷RADIUS），供组件用真实 px 定位、不参与 viewBox 缩放。
function ratioOf(pos) {
  return { x: fmt(pos.x / RADIUS), y: fmt(pos.y / RADIUS) }
}

// 轮毂半圆：半圆弧 + 水平直径（docs §5.2）。
// u 走西→北→东（屏幕上半），d 走东→南→西（屏幕下半）。
function hubPath(upper, radius) {
  const a0 = upper ? 270 : 90
  const start = polar(a0, radius)
  const end = polar(a0 + 180, radius)
  return `M ${start.x} ${start.y} A ${radius} ${radius} 0 0 1 ${end.x} ${end.y} L ${start.x} ${start.y} Z`
}

function hubRegion(dir, radius) {
  const upper = dir.code === 'u'
  const labelPos = polar(upper ? 0 : 180, radius / 2)
  return {
    code: dir.code,
    path: hubPath(upper, radius),
    labelPos,
    labelRatio: ratioOf(labelPos),
    ring: -1,
    levelMark: '',
    bearing: null,
    level: dir.level,
    a0: upper ? 270 : 90,
    a1: upper ? 450 : 270,
    isHub: true,
  }
}

/**
 * @param {string[]} codes 标准方向码数组（enter/out 会被忽略）
 * @returns {Array<{code:string, path:string, labelPos:{x:number, y:number},
 *   labelRatio:{x:number, y:number}, ring:number, levelMark:string,
 *   bearing:number|null, level:string, a0:number, a1:number, isHub?:boolean}>}
 */
export function directionLayout(codes) {
  const { dirs, hubs } = collectSpatialDirs(codes)
  if (dirs.length === 0 && hubs.length === 0) return []

  const regions = []
  const hasHub = hubs.length > 0
  if (dirs.length > 0) {
    const levels = LEVEL_ORDER.filter((level) => dirs.some((d) => d.level === level))
    const segments = partitionRings(levels, dirs)
    const ringByLevel = new Map()
    segments.forEach((segment, ring) => {
      for (const level of segment) ringByLevel.set(level, ring)
    })

    const presentBearings = [...new Set(dirs.map((d) => d.bearing))]
    const windows = angularWindows(presentBearings)
    const ringCount = segments.length
    // 轮毂与环层平分整个半径（轮毂 = 额外的最内一环）；无轮毂时 parts=ringCount，inner=0。
    const parts = ringCount + (hasHub ? 1 : 0)
    const inner = hasHub ? RADIUS / parts : 0
    const span = RADIUS - inner

    for (const hub of hubs) {
      regions.push(hubRegion(hub, inner))
    }

    for (const dir of dirs) {
      const ring = ringByLevel.get(dir.level)
      const { a0, a1 } = windows.get(dir.bearing)
      // 无轮毂时保持原表达式，确保 path 与修改前逐字一致。
      const r0 = inner === 0 ? (ring / ringCount) * RADIUS : inner + (ring / ringCount) * span
      const r1 = inner === 0 ? ((ring + 1) / ringCount) * RADIUS : inner + ((ring + 1) / ringCount) * span
      const mid = (r0 + r1) / 2
      const ringLevels = segments[ring]
      const labelPos = polar(dir.bearing, mid)

      regions.push({
        code: dir.code,
        path: sectorPath(a0, a1, r0, r1),
        labelPos,
        labelRatio: ratioOf(labelPos),
        ring,
        // 层角标只在合并环里画（该环含多层时）。
        levelMark: ringLevels.length > 1 ? LEVEL_MARK[dir.level] : '',
        bearing: dir.bearing,
        level: dir.level,
        a0,
        a1,
      })
    }
  } else {
    // 只有 u/d、无环层：轮毂占满整个盘（parts = 1，r_hub = RADIUS）。
    for (const hub of hubs) {
      regions.push(hubRegion(hub, RADIUS))
    }
  }

  // 轮毂在中心（最前），其余内环在前、外环在后；同环按真方位角顺时针排列。
  return regions.sort((a, b) => {
    if (a.isHub || b.isHub) {
      if (a.isHub !== b.isHub) return a.isHub ? -1 : 1
      return LEVEL_ORDER.indexOf(a.level) - LEVEL_ORDER.indexOf(b.level)
    }
    return a.ring - b.ring || a.bearing - b.bearing
  })
}
