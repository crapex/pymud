// 概览表列宽算法（纯函数，可单测）。
//
// 新口径（2026-12-26 用户裁定）：
//   · 数据变化时尽量保持原有列宽，只让变化的列参与调整；
//   · 硬约束：只要所有列当前真实内容宽度总和 <= 容器宽，表格总宽必须恰好等于容器宽，
//     绝不能出现横向滚动；只有内容确实放不下（总和 > 容器宽）时才允许滚动；
//   · 内容从超宽状态缩短回可容纳时，必须重新收敛回整屏宽，不能保留历史最大值。

/** 表格总宽 = 各列列宽之和（配合 table-layout: fixed 固定列宽）。 */
export function tableWidthOf(widths, keys) {
  let total = 0
  for (const key of keys || []) {
    const width = Number(widths?.[key])
    if (Number.isFinite(width) && width > 0) total += width
  }
  return total
}

/** 数值归一：非负有限数向上取整，否则 0。 */
function widthValue(raw) {
  const n = Number(raw)
  return Number.isFinite(n) && n > 0 ? Math.ceil(n) : 0
}

/**
 * 当前内容所需宽度归一：只保留当前列，非法 / 负数归 0，小数向上取整。
 *
 * @param required 各列当前内容所需宽度 `{ [key]: px }`（含单元格内边距）
 * @param keys     当前列顺序
 * @returns `{ [key]: px }`
 */
export function normalizeColumnWidths(required, keys) {
  const out = {}
  for (const key of Array.isArray(keys) ? keys : []) {
    out[key] = widthValue(required?.[key])
  }
  return out
}

/** 把整数 `total` 按非负权重 `weights` 拆成整数数组，和恰好等于 total。 */
function allocateInteger(total, weights) {
  const list = Array.isArray(weights) ? weights : []
  const n = list.length
  if (!n) return []
  const amount = Math.max(0, Math.floor(Number(total) || 0))
  if (amount <= 0) return list.map(() => 0)
  const sumWeights = list.reduce((sum, value) => sum + Math.max(0, Number(value) || 0), 0)
  if (sumWeights <= 0) {
    const base = Math.floor(amount / n)
    const rem = amount - base * n
    return list.map((_, index) => base + (index < rem ? 1 : 0))
  }
  const raw = list.map((value) => (amount * Math.max(0, Number(value) || 0)) / sumWeights)
  const out = raw.map((value) => Math.floor(value))
  let remainder = amount - out.reduce((sum, value) => sum + value, 0)
  if (remainder > 0) {
    const order = raw
      .map((value, index) => ({ index, frac: value - Math.floor(value) }))
      .sort((a, b) => b.frac - a.frac || a.index - b.index)
    for (let i = 0; i < remainder; i += 1) {
      out[order[i % order.length].index] += 1
    }
  }
  return out
}

/**
 * 首次布局 / 重置时：在保证各列不小于内容最小宽度的前提下，
 * 按最小宽度比例把容器剩余宽度分配给各列，使表格铺满容器。
 *
 * 容器宽度不足以容纳所有最小宽度时保持最小宽度（由外层横向滚动）。
 *
 * @param minWidths      各列内容最小宽度 `{ [key]: px }`
 * @param keys           列顺序
 * @param containerWidth 概览栏容器宽度（px）
 * @returns 各列展示宽度（正整数 px，总和尽量等于容器宽度）
 */
export function distributeColumnWidths(minWidths, keys, containerWidth) {
  const list = Array.isArray(keys) ? keys : []
  if (!list.length) return {}
  const mins = list.map((key) => widthValue(minWidths?.[key]))
  const minSum = mins.reduce((sum, value) => sum + value, 0)
  const cwRaw = Number(containerWidth)
  const target = Number.isFinite(cwRaw) ? Math.max(0, Math.floor(cwRaw)) : 0
  if (target <= minSum) {
    return Object.fromEntries(list.map((key, index) => [key, mins[index]]))
  }

  const extra = allocateInteger(target - minSum, mins)
  const widths = mins.map((min, index) => min + extra[index])
  return Object.fromEntries(list.map((key, index) => [key, widths[index]]))
}

/**
 * 按容量（`widths[i] - needs[i]` 的富余量）回收指定列的宽度，最多回收 `amount`。
 * 返回实际回收的整数像素数。
 */
function reduceBySlack(widths, needs, indices, amount) {
  if (amount <= 0 || !indices.length) return 0
  const capacities = indices.map((index) => Math.max(0, widths[index] - needs[index]))
  const totalCapacity = capacities.reduce((sum, value) => sum + value, 0)
  if (totalCapacity <= 0) return 0
  const take = Math.min(amount, totalCapacity)
  const reductions = allocateInteger(take, capacities)
  for (let i = 0; i < indices.length; i += 1) {
    widths[indices[i]] -= reductions[i]
  }
  return take
}

/**
 * 按当前内容宽度与容器约束求解下一版展示列宽。
 *
 * 不变量：
 *   · `sum(needs) > containerWidth`：`widths = needs`（真实放不下，允许横向滚动）；
 *   · `sum(needs) <= containerWidth`：`sum(widths) === containerWidth` 且
 *     `widths[i] >= needs[i]`（一定铺满、绝不超屏）。
 *
 * 稳定性策略：
 *   · 未超过原展示宽度的列保持原宽；
 *   · 需要扩宽时先保留已有宽度，超出容器的部分从各列富余中回收；
 *   · 优先回收「本次内容变短」的列的富余，不够时再按富余比例回收其他列；
 *   · 容器变宽时在原有列宽基础上按比例分配新增空间。
 *
 * @param {{ previousWidths?: Record<string, number>, previousContent?: Record<string, number>, content?: Record<string, number>, keys?: string[], containerWidth?: number }} options
 * @returns {Record<string, number>}
 */
export function fitColumnWidths({
  previousWidths = {},
  previousContent = {},
  content = {},
  keys = [],
  containerWidth = 0,
} = {}) {
  const list = Array.isArray(keys) ? keys : []
  if (!list.length) return {}
  const normalized = normalizeColumnWidths(content, list)
  const needs = list.map((key) => normalized[key] || 0)
  const totalNeed = needs.reduce((sum, value) => sum + value, 0)
  const cwRaw = Number(containerWidth)
  const target = Number.isFinite(cwRaw) ? Math.max(0, Math.floor(cwRaw)) : 0

  // 1) 真实内容总宽超过容器：按真实需求展示，交给外层横向滚动。
  if (totalNeed > target) {
    return Object.fromEntries(list.map((key, index) => [key, needs[index]]))
  }

  // 2) 放得下：从上一版展示宽度出发，只扩到内容所需宽度。
  const widths = list.map((key, index) => {
    const prevRaw = Number(previousWidths?.[key])
    const prev = Number.isFinite(prevRaw) && prevRaw > 0 ? Math.floor(prevRaw) : 0
    return Math.max(prev, needs[index])
  })
  let total = widths.reduce((sum, value) => sum + value, 0)

  // 容器比现有总宽更宽：把多出来的空间按现有列宽比例分下去（首次布局即退化为按内容比例铺满）。
  if (total < target) {
    const extra = allocateInteger(target - total, widths)
    for (let i = 0; i < list.length; i += 1) widths[i] += extra[i]
    return Object.fromEntries(list.map((key, index) => [key, widths[index]]))
  }

  // 超出容器（或上一版本身来自超宽状态）时，从富余宽度里回收差额。
  let excess = total - target
  if (excess <= 0) {
    return Object.fromEntries(list.map((key, index) => [key, widths[index]]))
  }

  // 优先回收本次内容变短的列（前一版内容宽度 > 当前需求）的富余。
  const shrunkIndices = []
  for (let i = 0; i < list.length; i += 1) {
    const key = list[i]
    const raw = previousContent?.[key]
    const prevNeed = raw !== undefined && Number.isFinite(Number(raw)) ? Number(raw) : null
    if (prevNeed !== null && prevNeed > needs[i]) shrunkIndices.push(i)
  }
  if (shrunkIndices.length) {
    excess -= reduceBySlack(widths, needs, shrunkIndices, excess)
  }

  // 还不够则从其余列的富余中按比例回收；sum(needs) <= target 保证一定回收得完。
  if (excess > 0) {
    const all = list.map((_, index) => index)
    reduceBySlack(widths, needs, all, excess)
  }

  return Object.fromEntries(list.map((key, index) => [key, widths[index]]))
}
