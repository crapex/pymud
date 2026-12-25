// 链接命中：**URI → 链接对象**的分派（协议层 `link-protocol.md` §4.1）。
//
// ⚠️ **协议层只放结构化链接**（D1）—— OSC 8 是**前端渲染层**的实现细节。
//   前端把「这段是链接」翻译成 OSC 8 写进引擎，引擎再把 URI 还回来 →
//   这一层负责把 URI 还原成协议里的链接对象。
//
// **两种链接**
//   · **命令型**（`kind=command`）→ 点击后发 `mud.session.link.click` 上行帧；
//   · **URL 型**（`kind=url`）→ 点击后本地开新标签（**不发任何上行帧**）。
//
// **URL 的 scheme 白名单**（D10）：只接受 `http` / `https` —— 校验在**后端
// 与前端各做一次**（URL 来自 MUD 服务器原文 = 不可信输入）→ 非法 scheme
// 一律忽略，不打开任何页面。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

/** 命令型链接在渲染层用的内部 scheme（**不进协议**，D1）。 */
export const COMMAND_LINK_SCHEME = 'pymud://command/'

/** 允许打开的 URL scheme（白名单）。 */
const ALLOWED_URL_SCHEMES = new Set(['http:', 'https:'])

/** 命中的链接。 */
export interface LinkTarget {
  kind: 'command' | 'url'
  /** `kind=command` 时：交给后端执行的命令原文。 */
  command?: string
  /** `kind=url` 时：要打开的 URL。 */
  url?: string
}

/**
 * 把链接段渲染成引擎里的 **OSC 8** 序列。
 *
 * ⚠️ **命令型链接用 `pymud://command/<encoded>`** 承载命令原文 —— 这是前端
 *   内部约定（不进协议），命中时再还原（{@link linkFromUri}）。
 *
 * @param text  链接文本（可含 ANSI）
 * @param uri   链接 URI
 */
export function linkUri(text: string, uri: string): string {
  return `\x1b]8;;${uri}\x1b\\\x1b[4m${text}\x1b[24m\x1b]8;;\x1b\\`
}

/**
 * 命令型链接 → 内部 URI。
 *
 * @param command 命令原文
 */
export function commandLinkUri(command: string): string {
  return `${COMMAND_LINK_SCHEME}${encodeURIComponent(command)}`
}

/** 协议层的链接对象（`link-protocol.md` §4.1）。 */
export interface LinkObject {
  /** 点击语义（开放枚举：不认识的 kind 一律忽略）。 */
  kind?: string
  /** `kind=command` 时：命令原文。 */
  command?: string
  /** `kind=url` 时：URL。 */
  url?: string
}

/**
 * 链接对象 → **引擎/行来源可用的 URI**（协议 → 渲染层的唯一入口）。
 *
 * URL 型 → 原 URL；命令型 → `pymud://command/<encoded>`；
 * 不认识 / scheme 不在白名单 → `null`（忽略，不报错）。
 *
 * ⚠️ 下半屏（`renderLinkedText` → OSC 8）与上半屏（消息级链接区间，D35）
 *   **共用这一个入口** → 两边「什么算可点链接」的口径不会分叉。
 */
export function linkUriOf(link: LinkObject | null | undefined): string | null {
  if (!link || typeof link !== 'object') return null
  let uri: string | null = null
  if (link.kind === 'url' && typeof link.url === 'string') uri = link.url
  if (link.kind === 'command' && typeof link.command === 'string') uri = commandLinkUri(link.command)
  if (!uri) return null
  return linkFromUri(uri) ? uri : null
}

/**
 * URI → 链接对象。
 *
 * @returns 命中的链接；**不认识 / 不允许**的 URI 返回 `null`（忽略，不报错）
 */
export function linkFromUri(uri: string | null | undefined): LinkTarget | null {
  if (typeof uri !== 'string' || !uri) return null
  // 命令型（前端内部 scheme）
  if (uri.startsWith(COMMAND_LINK_SCHEME)) {
    const encoded = uri.slice(COMMAND_LINK_SCHEME.length)
    if (!encoded) return null
    let command = ''
    try {
      command = decodeURIComponent(encoded)
    } catch {
      // 编码坏了 → 忽略（不抛错：链接来自不可信输入）
      return null
    }
    if (!command) return null
    return { kind: 'command', command }
  }
  // URL 型（scheme 白名单）
  let parsed: URL
  try {
    parsed = new URL(uri)
  } catch {
    return null
  }
  if (!ALLOWED_URL_SCHEMES.has(parsed.protocol)) return null
  return { kind: 'url', url: uri }
}
