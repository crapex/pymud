// 消息级行来源（`MessageListSource`）—— 专文 §5.4 的**分屏上半屏**行来源。
//
// 为什么要有「消息级」这一层（专文 §5.4 / §6.2 / Q1h）：
//   > 分屏上半屏粒度 | 0.22.x | 现有前端 | **本方案**
//   > 一条消息 | 一条消息 | 一条消息 | **一条消息** ✓
//
//   消息级是 pymud 的业务语义的自然载体：触发器标记、命令型链接、
//   整条复制 ANSI 都在**消息**这一层；强行下沉到物理行要额外造一层
//   「消息 ↔ 行」映射 + tracked ref 薄桥（专文 Q1h）。
//
// 所以本来源同时给两样东西：
//   ① **物理行**（`rows()`）—— 用来画；
//   ② **消息单元**（`messages()`）—— 用来滚：上半屏的滚动单位是**一条消息**，
//      窗口边界必须落在消息边界上（不能停在一条消息中间）。
//
// 额外能力（专文 §5.4 原话）：行来源是消息级 → 天然持有「整条消息」这一上下文
// → §7.2.4 的「EAW=A 撑宽触发条件」（该消息是否含 F/W 宽字符）**直接判定**，
// 无需逐物理行分析。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

import {
  layoutRowsWithSpans,
  type LayoutOptions,
  type LinkSpan,
  type Row,
} from './rowsource.ts'

/** 物理行区间（闭开）。 */
export interface RowRange {
  start: number
  end: number
}

/**
 * 行锚点：上半屏窗口「结束行（seam，exclusive）」的位置。
 *
 * - ``index``  —— 锚点所在的消息下标（``-1`` = 行 0，没有上方历史）；
 * - ``offset`` —— 在该消息内**包含的行数**（1..该消息物理行数；``index=-1`` 时为 0）。
 *
 * 这样既能按**物理行**滚动（同一条消息可以切在任意行），又保留了
 * 「消息下标 + 消息内偏移」的身份，缓存裁剪/重建时不需要重新排版行数。
 */
export interface RowAnchor {
  index: number
  offset: number
}

/** 消息单元（一条消息 = 一个可滚动单元）。 */
export interface MessageUnit {
  /** 消息序号（0 起）。 */
  index: number
  /** 该消息占的物理行区间（闭开）。 */
  rowRange: RowRange
  /** 消息原文（可含 ANSI）。 */
  raw: string
  /** 该消息是否含宽字符（EAW=A 撑宽触发条件，专文 §7.2.4）。 */
  hasWide: boolean
}

/** 消息级行来源。 */
export interface MessageListSource {
  readonly kind: 'messageList'
  /** 物理行数。 */
  readonly rowCount: number
  /** 物理行（按行号升序）。 */
  rows(): Row[]
  /** 消息单元（按消息序号升序）。 */
  messages(): MessageUnit[]
  /** 某条物理行归属第几条消息（-1 = 不归属任何消息）。 */
  messageOfRow(row: number): number
  /**
   * 以锚点消息结尾、向前取 `count` 条消息的**物理行窗口**。
   *
   * 窗口边界必然落在消息边界上 → 上半屏滚动不会把一条消息切成两半。
   */
  windowByMessages(anchorIndex: number, count: number): RowRange
  /**
   * 以锚点消息结尾、向前**填满 `capacityRows` 行**的物理行窗口。
   *
   * 与 {@link windowByMessages} 的区别：这里按**行数**算容量（视口能显示
   * 多少行），而不是按消息条数 —— 消息高度不等，按条数会溢出视口。
   * 边界仍然落在消息边界上（宁可少显示一条，也不把一条消息切成两半）。
   */
  windowByRows(anchorIndex: number, capacityRows: number): RowRange
  /**
   * 分裂瞬间的**初始锚点**：上半屏窗口应当结束的**那条消息**。
   *
   * 口径（known-defects.md D2 的修法方向 (i)）：**按用户实际在看的位置定位**，
   * 不再「假定用户在底部」。
   *
   * 推导（行模型）：
   *   · 下半屏显示的是「引擎视口的最后 `bottomRows` 行**内容**」
   *     （D-R11 v1.1：末尾只有光标的空行**不计入** → 底部无空白、提示行必可见）；
   *   · 进分屏那一刻视口被拉回底部 → 下半屏首行 = 客户端总行数 − `bottomRows`；
   *   · 上半屏必须**紧挨着**下半屏（**无断层**）→ 上半屏窗口的末行 =
   *     下半屏首行 − 1 = 客户端总行数 − `bottomRows` − 1；
   *   · 用户在连续模式里**上滚了 `scrollDepth` 行** → 他当时视口顶行下移了那么多
   *     → 上半屏末行再上移 `scrollDepth` 行：
   *     **末行 = 客户端总行数 − `bottomRows` − 1 − `scrollDepth`**；
   *   · 锚点 = 「末行 ≤ 上述行号」的**最后一条消息**（窗口边界落在消息边界上）。
   *
   * @param bottomRows 下半屏能显示的行数
   * @param scrollDepth 用户上滚了多少行（0 = 贴底）
   * @returns 锚点消息下标；上方没有历史时返回 -1（不该分裂）
   */
  initialAnchorForViewport(bottomRows: number, scrollDepth?: number): number
  /**
   * 上滚下限锚点（A 方案）：窗口顶部回到客户端第 1 行、且尽量填满容量的
   * **最大锚点下标**（保持整消息边界；内容不足一屏时可能仍留少量空白）。
   *
   * 锚点继续减小（继续上滚）只会让上半屏越来越空，所以组件层把上滚
   * 夹在这个下限上。
   */
  minAnchorForRows(capacityRows: number): number
  /**
   * 翻页锚点：从当前锚点按上半屏一页容量（`capacityRows` 行）向前/向后跳，
   * 返回新的锚点消息下标。
   *
   * @param anchorIndex 当前锚点消息下标
   * @param capacityRows 上半屏可见行数
   * @param direction < 0 向上翻页（更早），> 0 向下翻页（更晚）
   */
  pageAnchor(anchorIndex: number, capacityRows: number, direction: number): number

  // ── 行级窗口（方案 A：上半屏按物理行滚动）────────────────────────────

  /** 行锚点 → 物理行号（seam：上半屏窗口的 exclusive end）。 */
  rowOfAnchor(anchor: RowAnchor): number
  /** 物理行号（seam）→ 行锚点。 */
  anchorAtRow(row: number): RowAnchor
  /** 以锚点行为窗口结尾、向前最多取 ``capacityRows`` 行的物理行窗口。 */
  windowByAnchor(anchor: RowAnchor, capacityRows: number): RowRange
  /**
   * 分裂瞬间的初始 seam 行：``总行数 − 下半屏容量 − 上滚深度``。
   * ``<= 0`` 表示上方没有历史 → 返回 ``-1``（不该分裂）。
   */
  initialRowForViewport(bottomRows: number, scrollDepth?: number): number
  /** 上滚下限 seam 行：窗口仍从第 0 行填满容量时的最小结束行。 */
  minRowForCapacity(capacityRows: number): number
  /** 翻页：从 ``anchorRow`` 按一页容量向前/向后跳（direction < 0 向上）。 */
  pageRow(anchorRow: number, capacityRows: number, direction: number): number
}

/**
 * 去掉消息**末尾**的一个行终止符（CRLF / CR / LF）。
 *
 * 消息末尾的行终止符是**这条消息与下一条之间的分隔符**，不是它的内容 ——
 * 排版时留着它，这条消息就会多出一行空行（引擎里没有这行：引擎收到的是
 * 几条消息**连成的一条字节流**，分隔符只断行一次）。
 * 不去掉的话，上半屏的行数与引擎对不上 → 上下两块的内容错位（专文 §6.4）。
 *
 * 只去**末尾一个**：消息中间的空行（`a\r\n\r\nb`）是真实内容，必须保留。
 */
export function stripTrailingBreak(text: string): string {
  if (text.endsWith('\r\n')) return text.slice(0, -2)
  if (text.endsWith('\n') || text.endsWith('\r')) return text.slice(0, -1)
  return text
}

/**
 * 一条消息（文本 + 可选的链接区间）—— `createMessageListSource` 的输入。
 *
 * ⚠️ 链接区间是**字符下标**（闭开），必须与 `text` 同一坐标系。
 */
export interface MessageEntry {
  text: string
  links?: LinkSpan[]
}

/**
 * 造一个消息级行来源。
 *
 * @param messages 消息列表（**一条消息一个元素**；元素内部可含换行；
 *   也接受带链接区间的 {@link MessageEntry}）
 * @param options 布局参数（列数 + 宽度裁决；宽度裁决由调用方注入官方引擎口径）
 */
export function createMessageListSource(
  messages: Array<string | MessageEntry>,
  options: LayoutOptions,
): MessageListSource {
  const list = Array.isArray(messages) ? messages : []
  const raws: string[] = []
  const cuts: number[] = []
  const links: LinkSpan[] = []
  let combined = ''

  // 消息内容按原始字节流连续拼接（与写入引擎的 chunk 完全一致）：
  // 上一条不带换行符（典型：MUD 的 `>` 提示行）→ 下一条继续拼在同一物理行。
  list.forEach((item) => {
    const entry: MessageEntry = typeof item === 'string' ? { text: item } : (item ?? { text: '' })
    const text = String(entry.text ?? '')
    const offset = combined.length
    raws.push(text)
    combined += text
    if (Array.isArray(entry.links)) {
      for (const span of entry.links) {
        if (!span || typeof span !== 'object') continue
        const start = Number(span.start)
        const end = Number(span.end)
        if (!Number.isFinite(start) || !Number.isFinite(end)) continue
        links.push({ start: offset + start, end: offset + end, uri: span.uri })
      }
    }
    cuts.push(combined.length)
  })

  // 引擎里末尾换行只把光标移到下一行；上半屏的内容行不包含末尾只有光标的那一行
  // → 只剥掉**整段流末尾**一个行终止符（不能逐条剥，否则 `>` 与后续消息被拆行）。
  const layoutText = stripTrailingBreak(combined)
  const clippedCuts = cuts.map((cut) => Math.min(cut, layoutText.length))
  const layoutOptions =
    links.length > 0 ? { ...options, links } : options
  const result = layoutRowsWithSpans(layoutText, layoutOptions, clippedCuts)
  const rows = result.rows
  const units: MessageUnit[] = result.spans.map((span, index) => ({
    index,
    rowRange: span.rowRange,
    raw: raws[index] ?? '',
    hasWide: span.hasWide,
  }))
  // 实际占用物理行的消息（跳过无可见字符的零长度消息）。
  // 行号 ↔ 锚点的换算只在它们之间二分：零长度消息的 start === end，
  // 若参与候选会把 anchorAtRow(row) 映射回更早的行，造成「行空洞」。
  const coveringUnits = units.filter((unit) => unit.rowRange.end > unit.rowRange.start)

  /** 找第 row 条物理行归属的消息序号（二分；-1 = 不归属）。 */
  const messageOfRow = (row: number): number => {
    if (!Number.isFinite(row) || row < 0 || row >= rows.length) return -1
    // 共享物理行（无换行消息与后续消息拼在同一行）时多个 unit 的 rowRange 重叠
    // → 取「包含该行的最后一条消息」（与 anchorAtRow 取最后起点的口径一致）。
    let lo = 0
    let hi = coveringUnits.length - 1
    let best = -1
    while (lo <= hi) {
      const mid = (lo + hi) >> 1
      if (coveringUnits[mid].rowRange.start <= row) {
        best = mid
        lo = mid + 1
      } else {
        hi = mid - 1
      }
    }
    for (let i = best; i >= 0; i -= 1) {
      if (coveringUnits[i].rowRange.end > row) return coveringUnits[i].index
    }
    return -1
  }

  const windowByMessages = (anchorIndex: number, count: number): RowRange => {
    if (!units.length) return { start: 0, end: 0 }
    const anchor = Math.max(0, Math.min(units.length - 1, Math.floor(anchorIndex)))
    const span = Math.max(1, Math.floor(count))
    const first = Math.max(0, anchor - span + 1)
    return { start: units[first].rowRange.start, end: units[anchor].rowRange.end }
  }

  /** 以锚点消息结尾、向前填满容量行的物理行窗口。 */
  const windowByRows = (anchorIndex: number, capacityRows: number): RowRange => {
    if (!units.length) return { start: 0, end: 0 }
    const anchor = Math.max(0, Math.min(units.length - 1, Math.floor(anchorIndex)))
    const capacity = Math.max(1, Math.floor(capacityRows))
    const end = units[anchor].rowRange.end
    let index = anchor
    // 往更早的消息扩：覆盖的行数按区间跨度算（共享物理行不重复计数）。
    while (index > 0) {
      const start = units[index - 1].rowRange.start
      if (end - start > capacity) break
      index -= 1
    }
    return { start: units[index].rowRange.start, end }
  }

  /**
   * 分裂瞬间的初始锚点：上半屏窗口应当结束的那条消息。
   *
   * 上半屏窗口的**末行** = 客户端总行数 − 下半屏容量 − 上滚深度；
   * 锚点 = 「末行 ≤ 该行号」的最后一条消息（窗口边界落在消息边界上）。
   */
  const initialAnchorForViewport = (bottomRows: number, scrollDepth = 0): number => {
    if (!units.length) return -1
    const bottom = Math.max(0, Math.floor(bottomRows))
    const depth = Number.isFinite(scrollDepth) ? Math.max(0, Math.floor(scrollDepth)) : 0
    // 上半屏窗口的末行（客户端行号）
    // ⚠️ 那个 −1 = **接缝**：上半屏末行 = 下半屏首行 − 1（两块紧挨着、无断层）。
    //   下半屏取「最后 N 行**内容**」→ 它的首行 = 客户端总行数 − 下半屏容量
    //   （D-R11 v1.1：末尾只有光标的空行不计入）。
    const target = rows.length - bottom - 1 - depth
    // 上方没有历史 → 不该分裂
    if (target < 0) return -1
    // 找到「末行 ≤ target」的最后一条消息（边界落在消息边界上）
    let anchor = -1
    for (let i = 0; i < units.length; i += 1) {
      if (units[i].rowRange.end - 1 > target) break
      anchor = i
    }
    // 锚点是第 0 条 → 它上方没有历史 → 分裂没有意义（专文 §4.6）
    if (anchor <= 0) return -1
    return anchor
  }

  const pageAnchor = (
    anchorIndex: number,
    capacityRows: number,
    direction: number,
  ): number => {
    if (!units.length) return -1
    const anchor = Math.max(0, Math.min(units.length - 1, Math.floor(Number(anchorIndex) || 0)))
    const capacity = Math.max(1, Math.floor(Number(capacityRows) || 0))
    const window = windowByRows(anchor, capacity)
    const down = Number(direction) > 0
    const targetRow = down
      ? window.end + capacity - 1
      : window.start - 1
    if (targetRow < 0) return 0
    if (targetRow >= rows.length) return units.length - 1
    const target = messageOfRow(targetRow)
    return target >= 0 ? target : down ? units.length - 1 : 0
  }

  const minAnchorForRows = (capacityRows: number): number => {
    if (!units.length) return -1
    const capacity = Math.max(1, Math.floor(Number(capacityRows) || 0))
    // 整消息窗口从第 0 条开始：只要前 i+1 条消息的总行数（= units[i].rowRange.end）
    // 不超过容量，窗口起点就是客户端第 0 行；取满足条件的最大下标。
    let last = 0
    for (let i = 0; i < units.length; i += 1) {
      if (units[i].rowRange.end <= capacity) last = i
      else break
    }
    return last
  }

  // ── 行级窗口（方案 A）──────────────────────────────────────────────

  /** 行锚点 → seam 行（exclusive end）。非法锚点/缺省 offset 按整条消息末尾兜底。 */
  const rowOfAnchor = (anchor: RowAnchor): number => {
    if (!units.length) return 0
    const rawIndex = Number(anchor?.index)
    if (!Number.isFinite(rawIndex) || rawIndex < 0) return 0
    const index = Math.min(units.length - 1, Math.floor(rawIndex))
    const unit = units[index]
    const length = unit.rowRange.end - unit.rowRange.start
    const rawOffset = Number(anchor?.offset)
    const offset = Number.isFinite(rawOffset) ? rawOffset : length
    const clamped = Math.max(0, Math.min(length, Math.floor(offset)))
    return unit.rowRange.start + clamped
  }

  /** seam 行 → 行锚点（行边界归前一条非空消息的末尾，行 0 用哨兵 -1）。 */
  const anchorAtRow = (row: number): RowAnchor => {
    if (!coveringUnits.length) return { index: -1, offset: 0 }
    const raw = Number(row)
    if (!Number.isFinite(raw) || raw <= 0) return { index: -1, offset: 0 }
    const target = Math.min(rows.length, Math.floor(raw))
    if (target <= 0) return { index: -1, offset: 0 }
    // 只在占用行区间的消息里找「start < target」的最后一条：
    // 零长度消息（空/纯 ANSI/零宽字符）不能作为 seam 落点，否则 offset 夹到 0
    // 后 rowOfAnchor(anchorAtRow(target)) 会小于 target（行空洞）。
    let lo = 0
    let hi = coveringUnits.length - 1
    let best = -1
    while (lo <= hi) {
      const mid = (lo + hi) >> 1
      if (coveringUnits[mid].rowRange.start < target) {
        best = mid
        lo = mid + 1
      } else {
        hi = mid - 1
      }
    }
    if (best < 0) return { index: -1, offset: 0 }
    const unit = coveringUnits[best]
    const length = unit.rowRange.end - unit.rowRange.start
    const offset = Math.max(1, Math.min(length, target - unit.rowRange.start))
    return { index: unit.index, offset }
  }

  const windowByAnchor = (anchor: RowAnchor, capacityRows: number): RowRange => {
    const seam = Math.min(rows.length, Math.max(0, rowOfAnchor(anchor)))
    const capacity = Math.max(1, Math.floor(Number(capacityRows) || 0))
    return { start: Math.max(0, seam - capacity), end: seam }
  }

  const initialRowForViewport = (bottomRows: number, scrollDepth = 0): number => {
    if (!rows.length) return -1
    const bottom = Math.max(0, Math.floor(Number(bottomRows) || 0))
    const depth = Number.isFinite(scrollDepth) ? Math.max(0, Math.floor(scrollDepth)) : 0
    const seam = rows.length - bottom - depth
    if (seam <= 0) return -1
    return Math.min(rows.length, seam)
  }

  const minRowForCapacity = (capacityRows: number): number => {
    if (!rows.length) return 0
    const capacity = Math.max(1, Math.floor(Number(capacityRows) || 0))
    return Math.min(rows.length, capacity)
  }

  const pageRow = (anchorRow: number, capacityRows: number, direction: number): number => {
    if (!rows.length) return -1
    const raw = Number(anchorRow)
    const cur = Math.min(rows.length, Math.max(0, Math.floor(Number.isFinite(raw) ? raw : 0)))
    const capacity = Math.max(1, Math.floor(Number(capacityRows) || 0))
    const down = Number(direction) > 0
    const target = down ? cur + capacity : cur - capacity
    return Math.max(0, Math.min(rows.length, target))
  }

  return {
    kind: 'messageList',
    get rowCount(): number {
      return rows.length
    },
    rows: (): Row[] => rows,
    messages: (): MessageUnit[] => units,
    messageOfRow,
    windowByMessages,
    windowByRows,
    initialAnchorForViewport,
    minAnchorForRows,
    pageAnchor,
    rowOfAnchor,
    anchorAtRow,
    windowByAnchor,
    initialRowForViewport,
    minRowForCapacity,
    pageRow,
  }
}
