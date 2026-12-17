// 上半屏历史消息的 HTML 渲染：segments 优先，段内 ANSI 照常转义，链接段可点击。
//
// 为什么必须走 segments 而不是依赖文本里的 OSC 8：
// ansiToHtml 的 OSC 正则会把**所有** OSC 序列（含 OSC 8 超链接）整段剥掉；
// 后端 parse_link_segments 切出来的段文本仍带 ANSI（只切链接边界、不剥颜色），
// 所以「段内 ansiToHtml + 链接段包标记」是唯一能同时保住颜色与链接的路。
// 见 pymud/docs/design/terminal-split.md §6.5。
import { ansiToHtml, resetAnsiBlinkState } from './ansiToHtml.js'

/** HTML 属性值转义（引号必须转，否则命令里的 " 会截断属性）。 */
function escapeAttr(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

/** 单个段 → HTML 片段；非法段一律返回空串（静默跳过，不抛）。 */
function segmentHtml(seg) {
  if (!seg || typeof seg !== 'object') return ''
  const text = typeof seg.text === 'string' ? seg.text : ''
  if (!text) return ''
  // 段内文本仍含 ANSI：交给 ansi_up 转成带内联样式的 span，顺带做 HTML 转义
  const inner = ansiToHtml(text)
  const link = seg.link && typeof seg.link === 'object' ? seg.link : null
  if (!link) return inner
  if (link.kind === 'command' && typeof link.command === 'string' && link.command) {
    // 命令型链接是动作不是导航：用 <a> 但不带 href，点击由组件层委托处理
    return `<a class="history-pane__link" data-link-kind="command" data-link-command="${escapeAttr(link.command)}" role="link" tabindex="0">${inner}</a>`
  }
  if (link.kind === 'url' && typeof link.url === 'string' && link.url) {
    return `<a class="history-pane__link" data-link-kind="url" href="${escapeAttr(link.url)}" target="_blank" rel="noopener noreferrer">${inner}</a>`
  }
  // 未知 kind（email 等）：降级为普通文本，不造半套链接
  return inner
}

/** segments 数组 → HTML 片段（空数组 / 非数组 → 空串）。 */
export function segmentsToHtml(segments) {
  if (!Array.isArray(segments) || !segments.length) return ''
  resetAnsiBlinkState()
  return segments.map(segmentHtml).join('')
}

/**
 * 一条历史消息 → HTML 片段。
 *
 * 有 segments 时段感知渲染（保住链接）；否则整行过 ansiToHtml。
 * segments 全为非法段（拼出空串）时同样回落到整行渲染 —— 宁可丢链接也别丢内容。
 */
export function messageToHtml(text, segments) {
  if (Array.isArray(segments) && segments.length) {
    const html = segmentsToHtml(segments)
    if (html) return html
  }
  resetAnsiBlinkState()
  return ansiToHtml(text)
}
