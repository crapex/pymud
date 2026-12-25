// 终端链接渲染（OSC 8 + 常显下划线）。
//
// 为什么放在 utils 而不是留在组件里：
// 这里是纯函数（文本 + 链接 → 终端转义串），抽出来后可直接单测，
// 不必挂载整个终端组件。
//
// D1：OSC 8 只在**前端渲染层**使用，不进协议（协议层只传结构化链接对象）。
// D9：下划线常显（SGR 4/24），pointer 光标是悬停时的第二层反馈。
//
// ⚠️ **v2 的改动**：链接的**语义**（URI ↔ 链接对象、scheme 白名单）搬到了
//   `terminal/view/linkHit.ts`（终端内核，TS）→ 这里只管「怎么写成转义串」。
//   另加一个**逐段变换**的入参：宽度替换（码位替换层）必须**逐段**做，
//   否则替换后的文本与 segment 的边界对不上。

import { commandLinkUri, linkFromUri, linkUri, linkUriOf } from '../terminal/view/linkHit.ts'

/**
 * 这个 URI 允许被渲染成链接吗？
 *
 * ⚠️ 判据统一走 `linkFromUri`（终端内核那一份）→ 命中检测与渲染用的是
 *   **同一套**白名单，不会出现「渲染成链接但点不动」或反之。
 */
export function isAllowedLinkUri(uri) {
  return linkFromUri(uri) !== null
}

/**
 * 链接文本 → 终端转义串（OSC 8 + SGR 4）。
 *
 * 链接体内若含整体复位（ESC[0m），复位会清掉下划线属性 —— 复位后**补回**下划线，
 * 而不是把整段降级为不可点的普通文本（2026-12-15 修复的既有缺陷）。
 *
 * @param text  链接文本（**已做宽度替换**）
 * @param link  链接对象（协议层形状）
 */
export function renderLinkedText(text, link) {
  const body = String(text ?? '')
  if (!link) return body
  // 链接对象 → URI 的转换与白名单**统一走 linkUriOf**（与上半屏的链接区间同源）。
  const uri = linkUriOf(link)
  if (!uri) {
    let candidate = null
    if (link.kind === 'url' && typeof link.url === 'string') candidate = link.url
    if (link.kind === 'command' && typeof link.command === 'string') {
      // 命令型链接：用 pymud:// 自定义 scheme 供命中检测识别（不进协议）。
      candidate = commandLinkUri(link.command)
    }
    if (candidate) console.warn('忽略不允许的链接 scheme：', candidate)
    return body
  }
  // 复位后补回下划线：ESC[0m 会把 SGR 4 一并清掉。
  const underlined = body.split('\x1b[0m').join('\x1b[0m\x1b[4m')
  return linkUri(underlined, uri)
}

/**
 * segments → 终端转义串。
 *
 * @param {Array<{text: string, link?: {kind: string, command?: string, url?: string} | null}> | null | undefined} segments 分段列表（协议层形状：`{text, link?}`）
 * @param {(text: string) => string} [transform] 逐段文本变换（如宽度替换）；缺省 = 原样
 * @returns {string | null} 有链接时是转义串；**没有链接时返回 null** —— 调用方据此走纯文本路径（不额外包转义序列）。
 */
export function renderSegmentsToTerminal(segments, transform) {
  if (!Array.isArray(segments) || segments.length === 0) return null
  const apply = typeof transform === 'function' ? transform : (text) => text
  let out = ''
  let hasLink = false
  for (const seg of segments) {
    const raw = String(seg?.text ?? '')
    if (!raw) continue
    const text = apply(raw)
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
