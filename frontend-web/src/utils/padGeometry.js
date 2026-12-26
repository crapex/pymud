// Pad 位置与尺寸计算：实测 body / xterm / status 的视口绝对 rect + 后端配置 → 几何结果。
// 公式与显示判定链见 docs/design/direction-pad.md §8.2～§8.4。纯函数，不碰 DOM。
import { MIN_D, PAD_BAR_HEIGHT_RATIO, PAD_LIMITS } from './directionConst.js'
import { splitDirectionTokens } from './directionTokens.js'

const HIDDEN = { visible: false, diameter: 0, right: 0, bottom: 0 }

function finiteRect(rect) {
  return (
    rect &&
    Number.isFinite(rect.left) &&
    Number.isFinite(rect.top) &&
    Number.isFinite(rect.right) &&
    Number.isFinite(rect.bottom)
  )
}

// 越界值 clamp 到配置区间；缺失或非有限值回落默认值。
function clampConfig(value, limit) {
  if (!Number.isFinite(value)) return limit.default
  return Math.min(limit.max, Math.max(limit.min, value))
}

/**
 * @param {{
 *   bodyRect?: {left:number, top:number, right:number, bottom:number},
 *   xtermRect?: {left:number, top:number, right:number, bottom:number},
 *   statusRect?: {left:number, top:number, right:number, bottom:number},
 *   config?: {enabled?:boolean, max_size?:number, right_gap?:number, bottom_gap?:number},
 *   directions?: string[],
 *   hasActiveSession?: boolean,
 * }} input
 * @returns {{visible:boolean, diameter:number, right:number, bottom:number}}
 */
export function padGeometry({
  bodyRect,
  xtermRect,
  statusRect,
  config,
  directions,
  hasActiveSession = true,
} = {}) {
  // 判定链顺序敏感（§8.4）：总开关 → 活动会话 → rect → 方向集合 → 最小直径。
  if (config?.enabled !== true) return HIDDEN
  if (!hasActiveSession) return HIDDEN
  if (!finiteRect(bodyRect) || !finiteRect(xtermRect) || !finiteRect(statusRect)) return HIDDEN
  if (!Array.isArray(directions) || directions.length === 0) return HIDDEN

  const maxSize = clampConfig(config.max_size, PAD_LIMITS.max_size)
  const rightGap = clampConfig(config.right_gap, PAD_LIMITS.right_gap)
  const bottomGap = clampConfig(config.bottom_gap, PAD_LIMITS.bottom_gap)

  const widthAvail = xtermRect.right - xtermRect.left - rightGap
  const heightAvail = statusRect.top - xtermRect.top - bottomGap
  // 底栏（enter/out 或「更多方向」触发器）高度 = D/8（四环全满时单环的径向厚度）。
  // 总高 = D + D/8，必须不超过可用高度 → D <= H_avail / (1 + 1/8)。
  const split = splitDirectionTokens(directions)
  const hasBar =
    split.standard.includes('enter') ||
    split.standard.includes('out') ||
    split.extra.length > 0
  const heightLimit = hasBar ? heightAvail / (1 + PAD_BAR_HEIGHT_RATIO) : heightAvail

  const diameter = Math.min(maxSize, widthAvail, heightLimit)
  if (diameter < MIN_D) return HIDDEN

  // right/bottom 是 CSS position:absolute 的偏移量：距 pane-body 右/下边缘的距离。
  // 全程用视口绝对坐标计算，避免调用方平移坐标系出错。
  return {
    visible: true,
    diameter,
    right: bodyRect.right - (xtermRect.right - rightGap),
    bottom: bodyRect.bottom - (statusRect.top - bottomGap),
  }
}
