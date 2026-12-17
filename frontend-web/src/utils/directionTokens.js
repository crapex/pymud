// 方向码数组 → 标准 / 非标准两路拆分（docs/design/direction-pad.md §9.3）。
// 纯函数：不依赖 Vue / DOM / store。
import { STANDARD_CODE_SET } from './directionConst.js'

/**
 * @param {unknown} input 后端下发的方向码数组
 * @returns {{standard: string[], extra: string[]}}
 */
export function splitDirectionTokens(input) {
  if (!Array.isArray(input)) return { standard: [], extra: [] }

  const standard = []
  const extra = []
  const seen = new Set()

  for (const raw of input) {
    // 形状不对的项丢弃；非标准但形状合法的码保留到 extra。
    if (typeof raw !== 'string') continue
    const code = raw.trim()
    if (!code || seen.has(code)) continue
    seen.add(code)
    if (STANDARD_CODE_SET.has(code)) standard.push(code)
    else extra.push(code)
  }

  return { standard, extra }
}
