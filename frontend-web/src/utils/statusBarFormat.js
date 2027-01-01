// 底部状态栏内容的分档格式化（纯函数，便于单测与跨端复用）。
//
// 窄屏不再折行，而是按可用宽度从 full → compact → minimal 降级：
// - full：完整文案与资源单位
// - compact：省略标签 / 核数 / 日期秒数，保留全部操作
// - minimal：极简符号（VEB / IG / 状态点），隐藏活动会话与退出按钮
import {
  cpuDisplayPercent,
  formatCpu,
  formatMemory,
} from './resourceFormat.js'

export const STATUS_BAR_TIERS = Object.freeze(['full', 'compact', 'minimal'])

function normalizeTier(tier) {
  return STATUS_BAR_TIERS.includes(tier) ? tier : 'full'
}

/** 降一档（full → compact → minimal）；已是 minimal 保持不变。 */
export function nextLowerStatusBarTier(tier) {
  const index = STATUS_BAR_TIERS.indexOf(normalizeTier(tier))
  return STATUS_BAR_TIERS[Math.min(STATUS_BAR_TIERS.length - 1, index + 1)]
}

/** 升一档（minimal → compact → full）；已是 full 保持不变。 */
export function nextHigherStatusBarTier(tier) {
  const index = STATUS_BAR_TIERS.indexOf(normalizeTier(tier))
  return STATUS_BAR_TIERS[Math.max(0, index - 1)]
}

/**
 * WS 传输状态 → 指示灯色档（状态栏统一显示 ○，不再分档输出文字）：
 * - ``open`` → ``ok``（绿）
 * - ``connecting`` → ``warn``（黄）
 * - ``closed`` → ``danger``（红）
 * - 其它（含 ``error`` / 缺失 / 未知值）→ ``unknown``（空心，未着色）
 */
export function wsIndicatorTone(status) {
  if (status === 'open') return 'ok'
  if (status === 'connecting') return 'warn'
  if (status === 'closed') return 'danger'
  return 'unknown'
}

/**
 * 色档 → 指示灯颜色类（与 ``wsIndicatorTone`` 同源，组件只做取用）。
 * 用 WS 专用 token（不是通用 ui-success/warning/danger）：深色底取亮色、
 * 浅色底取普通色，两档都由 ``uiTheme.js`` 维护；未知档走中性灰。
 */
const WS_INDICATOR_CLASS = {
  ok: 'text-[var(--pymud-ui-ws-open)]',
  warn: 'text-[var(--pymud-ui-ws-connecting)]',
  danger: 'text-[var(--pymud-ui-ws-closed)]',
  unknown: 'text-[var(--pymud-ui-dim)]',
}

/** WS 传输状态 → 指示灯颜色类（unknown 档为空心 / 未点亮）。 */
export function wsIndicatorClass(status) {
  return WS_INDICATOR_CLASS[wsIndicatorTone(status)]
}

/** WS 指示灯字形：已知三态（open / connecting / closed）为实心 ●，其余为空心 ○。 */
export function wsIndicatorGlyph(status) {
  return wsIndicatorTone(status) === 'unknown' ? '○' : '●'
}

/** WS 指示灯前缀：完整档带 ``WS: `` 标签，紧凑 / 极简只显示指示灯本身。 */
export function formatStatusWsPrefix(tier) {
  return normalizeTier(tier) === 'full' ? 'WS: ' : ''
}

/** 原样发送开关：完整中文，紧凑/极简 `VEB`（配状态色与完整 title）。 */
export function formatStatusVerbatim(on, tier) {
  if (normalizeTier(tier) === 'full') return `原样发送: ${on ? '开' : '关'}`
  return 'VEB'
}

/** 全局触发禁用开关：完整中文，紧凑/极简 `IG`（配状态色与完整 title）。 */
export function formatStatusIgnore(ignoreText, tier) {
  if (normalizeTier(tier) === 'full') return `全局触发禁用: ${ignoreText}`
  return 'IG'
}

/** 活动会话：完整 `会话: id`，紧凑仅 id，极简隐藏（返回 null）。 */
export function formatStatusSession(sessionId, tier) {
  const t = normalizeTier(tier)
  if (t === 'minimal') return null
  const id = sessionId || '—'
  return t === 'full' ? `会话: ${id}` : id
}

/**
 * 登录态：完整带后端地址；紧凑/极简缩短（极简未登录为「登录」按钮）。
 *
 * @param {{ isLoggedIn?: boolean, backend?: string, tier?: string }} [options]
 */
export function formatStatusAuth({ isLoggedIn, backend = '', tier } = {}) {
  const t = normalizeTier(tier)
  if (isLoggedIn) {
    if (t === 'full') return `已登录 · ${backend}`
    return '已登录'
  }
  if (t === 'full') return '未登录 · 点击登录'
  if (t === 'compact') return '未登录'
  return '登录'
}

/** CPU：完整带核数与一位小数；紧凑去核数；极简整数百分比。 */
export function formatStatusCpu(cpuPercent, cpuCount, tier) {
  const t = normalizeTier(tier)
  if (t === 'full') return formatCpu(cpuPercent, cpuCount)
  const normalized = cpuDisplayPercent(cpuPercent, cpuCount)
  if (normalized === null) return '--'
  if (t === 'compact') return `${normalized.toFixed(1)}%`
  return `${Math.round(normalized)}%`
}

/** 内存：完整 `256.0 MiB`；紧凑/极简压缩为 `256M`（≥1024MiB 用 `1.5G`）。 */
export function formatStatusMemory(rssBytes, tier) {
  if (normalizeTier(tier) === 'full') return formatMemory(rssBytes)
  if (
    typeof rssBytes !== 'number' ||
    !Number.isFinite(rssBytes) ||
    rssBytes < 0
  ) {
    return '--'
  }
  const mib = rssBytes / 1048576
  if (mib >= 1024) {
    const gib = Number((mib / 1024).toFixed(1))
    return `${gib}G`
  }
  return `${Math.round(mib)}M`
}

/** 时间：完整日期+时间；紧凑/极简只保留 `HH:MM`。 */
export function formatStatusTime(date, tier) {
  if (!(date instanceof Date) || Number.isNaN(date.getTime())) return '--:--'
  if (normalizeTier(tier) === 'full') {
    return date.toLocaleString('zh-CN', { hour12: false })
  }
  const hh = String(date.getHours()).padStart(2, '0')
  const mm = String(date.getMinutes()).padStart(2, '0')
  return `${hh}:${mm}`
}
