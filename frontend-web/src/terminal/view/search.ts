// 搜索（M5 S5.6）—— 跨会话搜**前端消息缓存**，命中位置落在**原文**上。
//
// **为什么走前端缓存而不是引擎的 `search.h`**（M5 口径裁定）：
//   · 引擎的搜索只覆盖**那一个终端**的屏幕 + scrollback（且 scrollback 会被裁）；
//   · 前端缓存里是**每个会话的全部消息** → 能**跨会话**搜。
//
// **命中位置必须落在原文上** —— 这是本模块存在的理由：
//
//   ① **ANSI** —— 消息里常带颜色码，用户搜的是**看得见的字**；命中位置却要
//      落在**原文**的下标上（否则「跳到命中」会跳错位置）。
//      → 先把 ANSI 剥掉得到「可见文本」，在**可见文本**里找，再把位置
//        **映射回原文**（`starts` / `ends` 两张表）。
//   ② **替身码位** —— 宽度裁决会把框线等码位换成引擎判 2 格的替身（1:1 码点
//      替换，**写入引擎前**才做，见 `width/replace.ts`）→ **缓存里永远是原文**
//      → 搜出来的命中必然落在原文上 ✓。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

import { parseEscape } from '../source/ansi.ts'

/** 一条待搜索的消息。 */
export interface SearchMessage {
  /** 消息下标（会话内）。 */
  index: number
  /** 消息原文（可含 ANSI）。 */
  text: string
}

/** 一个待搜索的会话。 */
export interface SearchSession {
  /** 会话 id。 */
  id: string
  /** 会话显示名（可选）。 */
  label?: string
  /** 该会话的消息。 */
  messages: readonly SearchMessage[]
}

/** 一个命中。 */
export interface SearchHit {
  /** 会话 id。 */
  sessionId: string
  /** 消息下标（会话内）。 */
  messageIndex: number
  /** 命中在**原文**里的起始下标（UTF-16 码元）。 */
  start: number
  /** 命中在**原文**里的结束下标（不含；UTF-16 码元）。 */
  end: number
  /** 命中的原文片段。 */
  text: string
}

/** 搜索选项。 */
export interface SearchOptions {
  /** 大小写不敏感（缺省 true）。 */
  ignoreCase?: boolean
  /** 整词匹配（缺省 false）。 */
  wholeWord?: boolean
  /** 命中数上限（缺省 200）。 */
  limit?: number
}

/** 缺省命中数上限。 */
export const DEFAULT_SEARCH_LIMIT = 200

/** 可见文本 + 「可见下标 → 原文下标」的映射。 */
interface VisibleText {
  /** 剥掉 ANSI 后的文本。 */
  text: string
  /** 每个可见字符在**原文**里的起始下标（UTF-16 码元）。 */
  starts: number[]
  /** 每个可见字符在**原文**里的结束下标（不含；UTF-16 码元）。 */
  ends: number[]
}

/**
 * 文本 → 可见文本 + 下标映射。
 *
 * ⚠️ **只剥 ANSI**（转义序列），**控制符原样保留**（`\r\n` 是消息的行尾，
 *   保留它才不会把两行拼成一次命中）。
 */
function visibleTextOf(text: string): VisibleText {
  let out = ''
  const starts: number[] = []
  const ends: number[] = []
  let index = 0
  while (index < text.length) {
    if (text[index] === '\u001b') {
      index = parseEscape(text, index).end
      continue
    }
    const codepoint = text.codePointAt(index)!
    const ch = String.fromCodePoint(codepoint)
    starts.push(index)
    index += ch.length
    ends.push(index)
    out += ch
  }
  return { text: out, starts, ends }
}

/**
 * 逐字符小写化 —— **长度不变**。
 *
 * ⚠️ 为什么不用 `String.toLowerCase()`：个别字符小写化后**长度会变**
 *   （如 `İ` → `i̇` 是 2 个码元）→ 下标对不上 → 命中位置错。
 *   → 逐字符处理，长度变了就**保留原字符** ✓。
 */
function lowerPreservingLength(text: string): string {
  let out = ''
  for (const ch of text) {
    const lower = ch.toLowerCase()
    out += lower.length === ch.length ? lower : ch
  }
  return out
}

/** 词字符（Unicode 字母 / 数字 / 下划线）。 */
const WORD_CHAR = /[\p{L}\p{N}_]/u

/** 命中是否落在词的边界上（整词匹配用）。 */
function isWholeWordAt(text: string, start: number, end: number): boolean {
  const before = start > 0 ? text[start - 1] : ''
  const after = end < text.length ? text[end] : ''
  if (before && WORD_CHAR.test(before)) return false
  if (after && WORD_CHAR.test(after)) return false
  return true
}

/**
 * 跨会话搜索。
 *
 * @param sessions 待搜索的会话（每个会话带自己的消息）
 * @param query    查询串（用户输入的可见文本）
 * @param options  选项（大小写 / 整词 / 上限）
 *
 * @returns 命中列表（按会话顺序、消息顺序、命中位置递增）
 */
export function searchSessions(
  sessions: readonly SearchSession[],
  query: string,
  options?: SearchOptions,
): SearchHit[] {
  const raw = String(query ?? '')
  if (!raw.trim()) return []
  const ignoreCase = options?.ignoreCase !== false
  const wholeWord = options?.wholeWord === true
  const limit = Math.max(1, Math.floor(options?.limit ?? DEFAULT_SEARCH_LIMIT))
  const needle = ignoreCase ? lowerPreservingLength(raw) : raw
  if (!needle) return []
  const hits: SearchHit[] = []
  for (const session of Array.isArray(sessions) ? sessions : []) {
    if (!session) continue
    for (const message of session.messages ?? []) {
      if (!message) continue
      const text = String(message.text ?? '')
      if (!text) continue
      const visible = visibleTextOf(text)
      const haystack = ignoreCase ? lowerPreservingLength(visible.text) : visible.text
      let from = 0
      while (hits.length < limit) {
        const at = haystack.indexOf(needle, from)
        if (at < 0) break
        const end = at + needle.length
        if (!wholeWord || isWholeWordAt(haystack, at, end)) {
          const start = visible.starts[at] ?? 0
          const stop = visible.ends[end - 1] ?? text.length
          hits.push({
            sessionId: session.id,
            messageIndex: message.index,
            start,
            end: stop,
            text: text.slice(start, stop),
          })
        }
        // 非重叠命中（与常见搜索 UI 一致）。
        from = end
      }
      if (hits.length >= limit) break
    }
    if (hits.length >= limit) break
  }
  return hits
}
