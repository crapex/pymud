// 消息级行来源的**缓存**（上半屏的数据通路）。
//
// 为什么需要它（2026-12-23 实测：「新行密集进来时渲染刷新非常缓慢」）：
//   上半屏的行来源是「按消息排版」的产物（ANSI 解析 → 宽度裁决 → 折行）。
//   分屏期间**主区冻结** → 行来源**不变** → 但每来一条新数据就重建一次行来源
//   = 每帧 O(缓存条数) 的排版（5000 条 × 每条几十微秒 ≈ 100ms/帧）→
//   「一行行跳出来」。
//
// 缓存键 = 影响结果的**全部**输入：
//   · 会话 id（不同会话的行缓冲不同）；
//   · 主区条数（分屏期间冻结；取消分屏后增量区并回主区 → 变）；
//   · 列数（改字号 / 改窗口宽度 → 折行位置变）；
//   · 制表位（`terminal.tabstop`）；
//   · 宽度替换口径（始终开启；保留内部调试开关时仍可能变化）；
//   · 已丢弃条数（缓存头部裁剪 → 下标整体平移）。
// 键不变 → 直接复用上次的行来源（零排版开销）。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

import { createMessageListSource, type MessageEntry, type MessageListSource } from './messageList.ts'
import type { LayoutOptions, LinkSpan } from './rowsource.ts'

/** 一次取行来源的请求。 */
export interface MessageSourceRequest {
  /** 会话的行缓冲（原文，未做宽度替换）。 */
  lines: string[]
  /** 主区条数（分屏时只取主区；其余在增量区）。 */
  count: number
  /** 宽度替换器（1:1 码位替换，见 width/replace.ts）。 */
  replace: (text: string) => string
  /**
   * 每条消息的链接区间（字符下标，闭开；数组下标与 `lines` 对齐，
   * 缺省 / `null` = 没有链接）。⚠️ 下标必须落在**宽度替换后的文本**上。
   */
  links?: Array<LinkSpan[] | null>
  /** 排版参数（列数 / 宽度裁决 / 制表位）。 */
  options: LayoutOptions
  /** 失效键（把「影响结果的一切」拼进去）。 */
  key: string
}

/** 消息级行来源的缓存。 */
export interface MessageSourceCache {
  /** 取行来源（键不变 → 复用；键变了 → 重建并缓存）。 */
  resolve(request: MessageSourceRequest): MessageListSource
  /** 清缓存（换会话 / 重建缓冲时用）。 */
  clear(): void
}

/**
 * 造一个消息级行来源的缓存。
 */
export function createMessageSourceCache(): MessageSourceCache {
  let cachedKey: string | null = null
  let cachedSource: MessageListSource | null = null

  return {
    resolve(request: MessageSourceRequest): MessageListSource {
      if (cachedSource && cachedKey === request.key) return cachedSource
      const replaced = request.lines.slice(0, request.count).map(request.replace)
      const links = request.links ?? null
      const entries: Array<string | MessageEntry> = links
        ? replaced.map((text, index) => {
            const spans = links[index]
            return spans && spans.length ? { text, links: spans } : text
          })
        : replaced
      const source = createMessageListSource(entries, request.options)
      cachedKey = request.key
      cachedSource = source
      return source
    },
    clear(): void {
      cachedKey = null
      cachedSource = null
    },
  }
}
