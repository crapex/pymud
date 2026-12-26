// 概览表列宽算法（纯函数，可单测）。
//
// 口径（2026-12-26 用户裁定）：会话概览数据频繁更新时，列宽尽量不动；
// 某列内容超过当前列宽（不能一行显示）时才扩那一列 → 列宽只增不减，
// 数据变短不回收，避免整表列宽随每次数据推送来回跳动。

/**
 * 计算下一版列宽。
 *
 * @param prev     上一版列宽 `{ [key]: px }`
 * @param keys     当前列顺序
 * @param required 各列当前内容所需宽度 `{ [key]: px }`（含单元格内边距）
 * @returns 新列宽表（只包含 keys 中的列）
 */
export function nextColumnWidths(prev, keys, required) {
  const next = {}
  for (const key of keys || []) {
    const raw = Number(required?.[key])
    const need = Number.isFinite(raw) ? Math.ceil(Math.max(0, raw)) : 0
    const oldRaw = Number(prev?.[key])
    const old = Number.isFinite(oldRaw) ? Math.max(0, oldRaw) : 0
    next[key] = Math.max(old, need)
  }
  return next
}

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
 * 首次布局 / 容器宽度变化 / 列集合变化时：在保证各列不小于内容最小宽度的前提下，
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

  const spare = target - minSum
  const rawWidths = mins.map((min) => {
    const extra = minSum > 0 ? (spare * min) / minSum : spare / list.length
    return min + extra
  })
  const widths = rawWidths.map((value) => Math.floor(value))
  let remainder = target - widths.reduce((sum, value) => sum + value, 0)
  if (remainder > 0) {
    const order = rawWidths
      .map((value, index) => ({ index, frac: value - Math.floor(value) }))
      .sort((a, b) => b.frac - a.frac || a.index - b.index)
    for (let i = 0; i < remainder; i += 1) {
      widths[order[i % order.length].index] += 1
    }
  }
  return Object.fromEntries(list.map((key, index) => [key, widths[index]]))
}

/**
 * 数据更新时：仅把内容超出当前展示宽度的列扩到所需宽度，其余列保持原样（不回收）。
 *
 * @param displayWidths 上一版展示宽度
 * @param minWidths     最新内容最小宽度（只增不减）
 * @param keys          列顺序
 */
export function expandColumnWidths(displayWidths, minWidths, keys) {
  const next = {}
  for (const key of keys || []) {
    const shownRaw = Number(displayWidths?.[key])
    const shown = Number.isFinite(shownRaw) && shownRaw > 0 ? shownRaw : 0
    const need = widthValue(minWidths?.[key])
    next[key] = Math.max(shown, need)
  }
  return next
}
