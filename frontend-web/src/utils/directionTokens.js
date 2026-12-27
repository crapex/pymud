// 方向码数组 → 标准 / 非标准两路拆分（docs/design/direction-pad.md §9.3）。
// 纯函数：不依赖 Vue / DOM / store。
import { STANDARD_CODE_SET, normalizeDirectionToken } from './directionConst.js'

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
    // 全称/大写先归一化为小写简称；未知方向保持原值，形状不对的项丢弃。
    // 去重在归一化之后：简称与全称同时出现时只保留一个标准简称。
    const code = normalizeDirectionToken(raw)
    if (!code || seen.has(code)) continue
    seen.add(code)
    if (STANDARD_CODE_SET.has(code)) standard.push(code)
    else extra.push(code)
  }

  return { standard, extra }
}
