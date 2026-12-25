// 消息级链接 → 上半屏行来源的**链接区间**（D35）。
//
// 下半屏的链接信息由引擎承载（OSC 8 → 逐格 URI）；上半屏的行来自消息缓存，
// 不在引擎视口里 → 链接必须从**协议层的 segments** 自己算：
//
//   segments（每条消息一个数组，`{text, link?}`）
//     ↓ 逐段做宽度替换（与写入引擎/排版同一份 replace）
//     ↓ 累加字符下标 → LinkSpan（字符下标，闭开）
//   交给 `layoutRows` → 排版成 `Row.links`（列号空间，闭开）
//     ↓ `toEngineRows`
//   上半屏行带 `links` + 链接格下划线 → 悬停 / 点击命中检测用（`topLinkTargetAt`）
//
// ⚠️ **下标必须与排版输入同一坐标系**：宽度替换可能改变 UTF-16 长度
//   （替身码位是增补平面 → 两个码元），所以这里逐段替换后再累加，
//   不能拿原文长度当真。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

import { linkUriOf, type LinkObject } from './linkHit.ts'
import type { LinkSpan } from '../source/rowsource.ts'

/** 协议层的 segment（`link-protocol.md` §4.3）。 */
export interface MessageLinkSegment {
  /** 段文本（可含 ANSI）。 */
  text?: string
  /** 链接对象；缺省 = 普通文本。 */
  link?: LinkObject | null
}

/**
 * 每条消息的 segments → 每条消息的链接区间。
 *
 * @param segmentsByLine 会话的 `lineSegments`（与 `bufferLines` 同下标）
 * @param count          取前多少条（分屏时 = 主区条数）
 * @param replace        宽度替换器（**与排版 / 写入引擎同一口径**）
 * @returns 与 `count` 等长的数组；没有链接的消息是 `null`
 */
export function messageLinkSpans(
  segmentsByLine: Array<Array<MessageLinkSegment> | null | undefined> | null | undefined,
  count: number,
  replace: (text: string) => string,
): Array<LinkSpan[] | null> {
  const total = Math.max(0, Math.floor(Number(count) || 0))
  const out: Array<LinkSpan[] | null> = []
  for (let i = 0; i < total; i += 1) {
    const segments = segmentsByLine?.[i]
    if (!Array.isArray(segments) || segments.length === 0) {
      out.push(null)
      continue
    }
    const spans: LinkSpan[] = []
    let offset = 0
    for (const segment of segments) {
      // 逐段替换（与 `renderSegmentsToTerminal` 的逐段替换同口径）
      const text = replace(String(segment?.text ?? ''))
      const end = offset + text.length
      const uri = linkUriOf(segment?.link ?? null)
      if (uri && end > offset) spans.push({ start: offset, end, uri })
      offset = end
    }
    out.push(spans.length ? spans : null)
  }
  return out
}
