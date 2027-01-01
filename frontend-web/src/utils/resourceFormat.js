// 资源指标展示格式化：后端传进程口径 CPU%（100 = 1 逻辑核）与逻辑核数，
// 前端折算为整机口径并标明核数；内存统一按 MiB 一位小数展示。

export const MEMORY_TOOLTIP = '后端进程内存 RSS'
export const WS_CLIENTS_TOOLTIP = '后端 WebSocket 客户端连接数'

const CONNECTION_SCOPE_LABELS = {
  loopback: '本机',
  private: '局域网',
  link_local: '链路本地',
  global: '外网',
  unknown: '未知',
}

/** 连接时长格式化：秒 → 秒 / 分秒 / 小时分。 */
export function formatConnectionDuration(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const secs = total % 60
  if (hours > 0) return `${hours}小时${String(minutes).padStart(2, '0')}分`
  if (minutes > 0) return `${minutes}分${String(secs).padStart(2, '0')}秒`
  return `${secs}秒`
}

/**
 * 状态栏连接数图标的 hover hint 文本。
 * @param {Array<object>|null} connections 后端 /connections 的 connections 数组
 */
export function formatConnectionsHint(connections) {
  if (!Array.isArray(connections)) return WS_CLIENTS_TOOLTIP
  if (connections.length === 0) return `${WS_CLIENTS_TOOLTIP}（当前无连接）`
  const lines = [`${WS_CLIENTS_TOOLTIP}（${connections.length}）`]
  connections.forEach((conn, index) => {
    const scope = CONNECTION_SCOPE_LABELS[conn?.scope] || '未知'
    const ip = conn?.ip || '未知地址'
    const parts = [`${index + 1}. ${scope} ${ip}`]
    if (conn?.user) parts.push(`用户 ${conn.user}`)
    if (Number.isFinite(conn?.connected_seconds)) {
      parts.push(`已连接 ${formatConnectionDuration(conn.connected_seconds)}`)
    }
    const sessions = Array.isArray(conn?.subscribed_sessions)
      ? conn.subscribed_sessions.filter(Boolean)
      : []
    parts.push(sessions.length ? `会话 ${sessions.join(', ')}` : '未订阅会话')
    lines.push(parts.join(' · '))
  })
  return lines.join('\n')
}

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

/** 状态栏 WebSocket 连接数展示文本：纯数字；缺失/非法为一个短横。 */
export function formatWsClients(wsClientCount) {
  if (
    typeof wsClientCount !== 'number' ||
    !Number.isInteger(wsClientCount) ||
    wsClientCount < 0
  ) {
    return '-'
  }
  return String(wsClientCount)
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
