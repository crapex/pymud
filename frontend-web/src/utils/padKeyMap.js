// 小键盘 → 方向 Pad 动态映射（纯函数）。
import { isPadNumpadCode } from './keyChord.js'

const NUMPAD_TO_BEARING = {
  Numpad8: 0,
  Numpad9: 45,
  Numpad6: 90,
  Numpad3: 135,
  Numpad2: 180,
  Numpad1: 225,
  Numpad4: 270,
  Numpad7: 315,
}

function pickBaseRingIndex(rings) {
  if (!rings.length) return -1
  let best = 0
  for (let i = 1; i < rings.length; i++) {
    if (rings[i].length > rings[best].length) best = i
  }
  // 并列取中环，偶数环时取靠内一侧
  const max = rings[best].length
  const tied = rings.map((r, i) => ({ r, i })).filter((x) => x.r.length === max).map((x) => x.i)
  if (tied.length <= 1) return best
  const mid = Math.floor((tied.length - 1) / 2)
  return tied[mid]
}

function groupRings(regions) {
  const byRing = new Map()
  for (const r of regions || []) {
    if (!r || r.isHub || !Number.isFinite(r.ring) || r.ring < 0) continue
    if (!byRing.has(r.ring)) byRing.set(r.ring, [])
    byRing.get(r.ring).push(r)
  }
  return [...byRing.keys()].sort((a, b) => a - b).map((k) => byRing.get(k))
}

export function resolvePadNumpadCommand(chord, regions, options = {}) {
  if (!chord || typeof chord.code !== 'string') return null
  const code = chord.code
  const hubEnabled = options.hub !== false

  if (hubEnabled && code === 'Numpad5') {
    if (chord.shift || chord.alt || chord.ctrl || chord.meta) return null
    return (regions || []).some((r) => r && r.isHub && r.code === 'u') ? 'u' : null
  }
  if (hubEnabled && code === 'Numpad0') {
    if (chord.shift || chord.alt || chord.ctrl || chord.meta) return null
    return (regions || []).some((r) => r && r.isHub && r.code === 'd') ? 'd' : null
  }

  if (!isPadNumpadCode(code)) return null
  // 轮毂键上面已处理；其它数字键不接受 Ctrl/Meta 参与方向映射
  if (chord.ctrl || chord.meta) return null
  if (chord.shift && chord.alt) return null

  const bearing = NUMPAD_TO_BEARING[code]
  if (bearing === undefined) return null
  const rings = groupRings(regions)
  if (!rings.length) return null
  const base = pickBaseRingIndex(rings)
  const offset = chord.shift ? 1 : chord.alt ? -1 : 0
  const target = base + offset
  if (target < 0 || target >= rings.length) return null
  const hit = rings[target].find((r) => r.bearing === bearing)
  return hit ? hit.code : null
}
