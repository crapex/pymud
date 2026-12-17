// 终端链接渲染（OSC 8 + 常显下划线）。
//
// 为什么放在 utils 而不是留在 XtermView.vue：
// 这里是纯函数（文本 + 链接 → 终端转义串），抽出来后可直接单测，
// 不必挂载整个终端组件（XtermView 里的同名函数未导出，无法直接测）。
//
// D1：OSC 8 只在**前端渲染层**使用，不进协议（协议层只传结构化链接对象）。
// D9：下划线常显（SGR 4/24），pointer 光标是悬停时的第二层反馈。

const ALLOWED_LINK_SCHEMES = new Set(['http:', 'https:', 'pymud:'])

export function isAllowedLinkUri(uri) {
  try {
    const u = new URL(uri)
    return ALLOWED_LINK_SCHEMES.has(u.protocol)
  } catch {
    return false
  }
}

/**
 * 链接文本 → 终端转义串（OSC 8 + SGR 4）。
 *
 * 链接体内若含整体复位（ESC[0m），复位会清掉下划线属性 —— 复位后**补回**下划线，
 * 而不是把整段降级为不可点的普通文本（2026-12-15 修复的既有缺陷）。
 */
export function renderLinkedText(text, link) {
  const body = String(text ?? '')
  if (!link) return body
  let uri = null
  if (link.kind === 'url' && typeof link.url === 'string') uri = link.url
  if (link.kind === 'command' && typeof link.command === 'string') {
    // 命令型链接：用 pymud:// 自定义 scheme 供 linkHandler 识别（不进协议）。
    uri = `pymud://command/${encodeURIComponent(link.command)}`
  }
  if (!uri || !isAllowedLinkUri(uri)) {
    if (uri) console.warn('忽略不允许的链接 scheme：', uri)
    return body
  }
  // 复位后补回下划线：ESC[0m 会把 SGR 4 一并清掉。
  const underlined = body.split('\x1b[0m').join('\x1b[0m\x1b[4m')
  return `\x1b]8;;${uri}\x1b\\\x1b[4m${underlined}\x1b[24m\x1b]8;;\x1b\\`
}

/**
 * segments → 终端转义串。
 *
 * 返回 null 表示「没有链接」——调用方据此走纯文本路径（不额外包转义序列）。
 */
export function renderSegmentsToTerminal(segments) {
  if (!Array.isArray(segments) || segments.length === 0) return null
  let out = ''
  let hasLink = false
  for (const seg of segments) {
    const text = String(seg?.text ?? '')
    if (!text) continue
    const link = seg && typeof seg.link === 'object' ? seg.link : null
    if (link && (link.kind === 'command' || link.kind === 'url')) {
      hasLink = true
      out += renderLinkedText(text, link)
    } else {
      out += text
    }
  }
  return hasLink ? out : null
}
