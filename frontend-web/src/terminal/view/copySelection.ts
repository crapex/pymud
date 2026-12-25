// 选区 → **消息**的映射（复制 ANSI 用）。
//
// **为什么要有这一层**：引擎的选区是**屏幕格坐标**（哪一行、哪一列），
// 而「复制 ANSI」要的是**服务端原文的字节** → 必须把「屏幕上的行」翻译成
// 「缓存里的哪几条消息」。
//
// **坐标三件套**
//
//   · **活动区行** —— 引擎活动区（光标那块屏）里的行号，0 起；
//   · **视口行** —— 当前可见视口的行号，0 起（D19 起选区用视口坐标；
//     上滚深度 depth 时：活动区行 = 视口行 − depth）；
//   · **客户端行** —— 消息级行来源（`messageList.ts`）里的物理行号，0 起；
//   · **消息** —— 客户端行来源里的一个单元（一条消息 = 一个单元）。
//
// **锚定公式**（真 WASM 探针，2026-12-24 实测推导）：
//
//   ```
//   offset = clientRows - 1 - contentLastActiveRow
//   客户端行 = offset + 活动区行
//   ```
//
//   其中 `contentLastActiveRow` = **客户端最后一行内容**在活动区里的行号。
//   它由**引擎的光标行**推出：内容以换行结尾时光标停在末尾那个**空行**上
//   → `contentLastActiveRow = cursorRow - 1`；否则光标就停在最后一行内容上
//   → `contentLastActiveRow = cursorRow`。
//
//   ⚠️ **为什么不用「客户端总行数 − 屏幕行数」**：那样算出来的偏移会**差一行**
//   （实测：32 行内容、24 行屏幕 → 那是 8，真正的偏移是 **9**）—— 因为光标
//   停在末尾那个**空行**上，屏幕的最后一行并没有内容。锚在「最后一行内容」
//   上则两边的行号严格对齐 ✓。
//
//   ⚠️ **偏移可以是负数**：缓存头部裁剪过、而引擎的滚动缓冲还没裁到那么多行
//   时，选区的前几行**已经不在缓存里** → 负偏移如实表达这件事（夹到 0 会
//   把「不在缓存里」说成「在第一行」）。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

/** 一条消息（复制口径的最小单位）。 */
export interface CopyMessage {
  /** 消息下标（缓存里的下标）。 */
  index: number
  /** 该消息占的物理行区间（闭开）—— **客户端行号**。 */
  rowRange: { start: number; end: number }
  /**
   * 消息的**源 raw**（服务端原文，含 ANSI）。
   *
   * `null` = 这条消息没有原文（如 `session_view` 排版出来的行）→ 复制时
   * 回落成显示文本。
   */
  raw: string | null
}

/** 活动区行 → 客户端行 的偏移量。 */
export interface ActiveAreaOffsetParams {
  /** 客户端（消息级行来源）的总行数。 */
  clientRows: number
  /** 引擎光标所在的活动区行号。 */
  cursorRow: number
  /** 内容是否以换行结尾（光标停在末尾那个空行上）。 */
  endsWithBreak: boolean
}

/**
 * 活动区第 0 行对应的客户端行号。
 *
 * @returns 偏移量；**可以是负数**（选区的前几行已不在缓存里）
 */
export function activeAreaOffset(params: ActiveAreaOffsetParams): number {
  const { clientRows, cursorRow, endsWithBreak } = params
  if (!Number.isFinite(clientRows) || clientRows <= 0) return 0
  if (!Number.isFinite(cursorRow)) return 0
  // 光标所在行 = 内容末行（无末尾空行）或 末尾空行（有）。
  const contentLastActiveRow = endsWithBreak ? cursorRow - 1 : cursorRow
  // 客户端最后一行内容 ↔ 活动区的 contentLastActiveRow 行 → 两者相减即偏移。
  return clientRows - 1 - contentLastActiveRow
}

/** 选区（活动区坐标）→ 客户端行区间。 */
export interface SelectedClientRowsParams {
  /** 选区（行坐标；`start` / `end` 可能反序 —— 反向拖选）。 */
  selection: { start: { y: number }; end: { y: number } }
  /** 活动区行 → 客户端行 的偏移量。 */
  offset: number
  /** 客户端总行数（用来夹取）。 */
  clientRows: number
}

/**
 * 选区覆盖的**客户端行区间**（闭开）。
 *
 * @returns 行区间；选区越界（完全在内容之外）时返回 `null`
 */
export function selectedClientRows(
  params: SelectedClientRowsParams,
): { start: number; end: number } | null {
  const { selection, offset, clientRows } = params
  const a = selection.start?.y
  const b = selection.end?.y
  if (!Number.isFinite(a) || !Number.isFinite(b)) return null
  const first = Math.min(a, b)
  const last = Math.max(a, b)
  const start = offset + first
  const end = offset + last + 1
  if (!Number.isFinite(start) || !Number.isFinite(end)) return null
  // 完全在内容之外 → 没有可复制的
  if (end <= 0 || start >= clientRows) return null
  return {
    start: Math.max(0, start),
    end: Math.min(clientRows, end),
  }
}

/**
 * 客户端行区间 → 覆盖的**消息**。
 *
 * ⚠️ **一条消息只要被碰到一点就算覆盖**（复制 ANSI 是**整条消息**粒度，
 *   与 v1 的既有行为一致 —— v1 也是「选区覆盖的整行，按每条取回原文」）。
 */
export function messagesInRows(
  messages: readonly CopyMessage[],
  start: number,
  end: number,
): CopyMessage[] {
  if (!Array.isArray(messages) || messages.length === 0) return []
  if (end <= start) return []
  const out: CopyMessage[] = []
  for (const message of messages) {
    const from = message.rowRange?.start
    const to = message.rowRange?.end
    if (!Number.isFinite(from) || !Number.isFinite(to)) continue
    if (to <= start) continue
    if (from >= end) break
    out.push(message)
  }
  return out
}

/**
 * 多段已覆盖消息合并（跨屏选区：上屏一段 + 下屏一段）。
 *
 * 按 `index` 去重并按缓存下标升序返回——**不把两段之间的消息夹带进来**
 * （分屏滚动后上下两段之间可能有断层）。
 */
export function mergeCoveredMessages(
  groups: readonly (readonly CopyMessage[])[],
): CopyMessage[] {
  const byIndex = new Map<number, CopyMessage>()
  for (const group of groups ?? []) {
    for (const message of group ?? []) {
      if (!message || typeof message.index !== 'number') continue
      if (!byIndex.has(message.index)) byIndex.set(message.index, message)
    }
  }
  return [...byIndex.values()].sort((a, b) => a.index - b.index)
}

/**
 * 覆盖的消息 → **源 raw** 的字节（逐字节原样拼接）。
 *
 * ⚠️ **一条 raw 都没有**（全是 `null`）→ 返回 `null`（调用方据此提示
 *   「所选内容没有可复制的原始数据」）。
 */
export function rawBytesOf(messages: readonly CopyMessage[]): string | null {
  const parts: string[] = []
  let any = false
  for (const message of messages) {
    const raw = message.raw
    if (typeof raw === 'string' && raw.length > 0) {
      parts.push(raw)
      any = true
    }
  }
  return any ? parts.join('') : null
}
