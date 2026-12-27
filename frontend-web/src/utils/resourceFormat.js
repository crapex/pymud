// 资源指标展示格式化：后端传进程口径 CPU%（100 = 1 逻辑核）与逻辑核数，
// 前端折算为整机口径并标明核数；内存统一按 MiB 一位小数展示。

export const MEMORY_TOOLTIP = '后端进程内存 RSS'

function validCores(cpuCount) {
  return typeof cpuCount === 'number' && Number.isFinite(cpuCount) && cpuCount >= 1
    ? Math.floor(cpuCount)
    : null
}

function validCpu(cpuPercent) {
  return typeof cpuPercent === 'number' && Number.isFinite(cpuPercent) && cpuPercent >= 0
    ? cpuPercent
    : null
}

/** 整机口径百分比（进程 CPU% / 逻辑核数）；数据不完整返回 null。 */
export function cpuDisplayPercent(cpuPercent, cpuCount) {
  const raw = validCpu(cpuPercent)
  const cores = validCores(cpuCount)
  if (raw === null || cores === null) return null
  return raw / cores
}

/** 状态栏 CPU 展示文本：`10.0% (16核)`；缺数据时为 `--`（核数已知仍标明）。 */
export function formatCpu(cpuPercent, cpuCount) {
  const cores = validCores(cpuCount)
  const normalized = cpuDisplayPercent(cpuPercent, cpuCount)
  if (normalized === null) {
    return cores === null ? '--' : `-- (${cores}核)`
  }
  return `${normalized.toFixed(1)}% (${cores}核)`
}

/** 状态栏内存展示文本：MiB 一位小数；缺失/非法为 `--`。 */
export function formatMemory(rssBytes) {
  if (
    typeof rssBytes !== 'number' ||
    !Number.isFinite(rssBytes) ||
    rssBytes < 0
  ) {
    return '--'
  }
  return `${(rssBytes / 1048576).toFixed(1)} MiB`
}

/** CPU tooltip：给出折算值与原始进程口径、逻辑核数。 */
export function cpuTooltip(cpuPercent, cpuCount) {
  const raw = validCpu(cpuPercent)
  const cores = validCores(cpuCount)
  if (raw !== null && cores !== null) {
    const normalized = raw / cores
    return (
      `后端 CPU 占用：${normalized.toFixed(1)}%` +
      `（进程 ${raw.toFixed(1)}% / ${cores} 逻辑核，100% = 1 核）`
    )
  }
  return '后端 CPU 占用（进程口径，100% = 1 逻辑核）'
}
