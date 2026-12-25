// 配置页数值字段的**范围 / 步进归一化**（纯函数）。
//
// 后端的 schema 可给数值字段附带 `min` / `max` / `step` 元数据（如
// `terminal.split_ratio` = 0.2–0.8、步进 0.05）。控件侧在提交前统一走这里：
//   · 非法值回落 fallback（通常是字段默认值）；
//   · 越界值夹到 [min, max]；
//   · 有 step 时按 min（无 min 则 0）为基准取最近的阶梯值，并消除浮点毛刺。

/** 数字的小数位数（取 6 位以内，避免浮点误差）。 */
function roundClean(value) {
  return Number(Math.round(value * 1e6) / 1e6)
}

/**
 * 按字段的 min / max / step / fallback 归一化一个数值。
 *
 * @param {unknown} value 原始输入
 * @param {{ min?: number, max?: number, step?: number, fallback?: number }} hints
 * @returns {number}
 */
export function normalizeNumericValue(value, hints = {}) {
  const min = Number.isFinite(Number(hints.min)) ? Number(hints.min) : null
  const max = Number.isFinite(Number(hints.max)) ? Number(hints.max) : null
  const step = Number.isFinite(Number(hints.step)) && Number(hints.step) > 0 ? Number(hints.step) : null
  const fallback = Number.isFinite(Number(hints.fallback)) ? Number(hints.fallback) : (min ?? 0)

  let n = typeof value === 'number' ? value : Number(value)
  if (!Number.isFinite(n)) n = fallback
  if (min !== null) n = Math.max(min, n)
  if (max !== null) n = Math.min(max, n)
  if (step !== null) {
    const base = min ?? 0
    n = base + Math.round((n - base) / step) * step
    n = roundClean(n)
    if (min !== null) n = Math.max(min, n)
    if (max !== null) n = Math.min(max, n)
  }
  return roundClean(n)
}

/** 由 step 推出 el-input-number 需要的 precision（无 step 返回 undefined）。 */
export function precisionOfStep(step) {
  const n = Number(step)
  if (!Number.isFinite(n) || n <= 0) return undefined
  const text = String(n)
  if (!text.includes('.')) return 0
  return text.split('.')[1].length
}
