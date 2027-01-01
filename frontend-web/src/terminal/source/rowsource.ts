// 消息级行来源（RowSource）—— 专文 §5.4「行来源」+ §7.2.4「宽度裁决三层」。
//
// 行来源回答一个问题：**「这些行从哪来、长什么样」**。本模块固化三类内容来源：
//
//   ① **原始**（`session_text`）—— 服务端原文（可含 ANSI），直接成行；
//   ② **`session_view` 排版** —— 后端只推语义数据，**排版在前端**按本地列数做
//      （架构文档 §4.5.1 的分派链）；排版器由调用方注入 → 本模块不依赖任何
//      UI 侧代码，测试里可以塞进真实的 v1 排版器验证口径一致；
//   ③ **`session_data`** —— 状态点键摊成**点键行**。
//
// 「行」是怎么来的（布局内核 `layoutRows`）：
//   **ANSI 解析**（SGR → 样式分段）→ **宽度裁决**（码位占几格）→ **折行**
//   （按本地列数）—— 正是专文 §10.2「模式改造」里「消息级 RowSource
//   （sgr.h 解析 + unicode.h 宽度裁决 + 折行 + canvas 绘制）」的前三步。
//
// **宽度裁决的口径由调用方注入**（`widthOf`）：生产环境注入官方引擎的
// `unicode.h` 裁决（`ghostty_unicode_codepoint_width`）→ 与引擎逐字一致，
// 绝不另写一份宽度表。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

/** ESC。 */
const ESC = '\x1b'

/**
 * 终端样式状态（SGR 子集）。
 *
 * ⚠️ **颜色分三种形态**（与引擎侧口径一致，D-R9）：
 *   · **基础码**（30–37 / 90–97 / 40–47 / 100–107）→ 转换层算成**调色板索引**；
 *   · **256 色索引**（`38;5;n` / `48;5;n`）→ **索引原样保留**（不提前转 RGB）；
 *   · **真彩**（`38;2;r;g;b`）→ RGB 三分量。
 *
 *   引擎侧同样产出「调色板索引（tag=1）/ RGB（tag=2）」（真 WASM 实测：
 *   `38;5;4` → fg tag=1 value=4；`48;5;4` → bg tag=1 value=4；
 *   `42` → bg tag=1 value=2；`38;2;1;2;3` → fg tag=2 value=[1,2,3]）→
 *   消息侧必须**逐项对齐**，否则上半屏与下半屏颜色对不上。
 */
import { parseEscape } from './ansi.ts'
import type { EngineRowLink } from '../core/engine.ts'

export interface TermStyle {
  /** 前景色码（30–37 / 90–97），null = 终端默认色。 */
  fg: number | null
  /** 前景色内联 RGB（`38;2;r;g;b`），null = 没有内联色。 */
  fgRgb: number | null
  /** 前景色 256 色表索引（`38;5;n`），null = 没有。 */
  fgIndex: number | null
  /** 背景色码（40–47 / 100–107），null = 默认色。 */
  bg: number | null
  /** 背景色内联 RGB（`48;2;r;g;b`），null = 没有内联色。 */
  bgRgb: number | null
  /** 背景色 256 色表索引（`48;5;n`），null = 没有。 */
  bgIndex: number | null
  /** 下划线颜色的 256 色表索引（`58;5;n`），null = 没有。 */
  underlineColorIndex: number | null
  /** 下划线颜色的真彩（`58;2;r;g;b`），null = 没有。 */
  underlineColorRgb: number | null
  /** 粗体。 */
  bold: boolean
  /** 斜体。 */
  italic: boolean
  /** 微弱（faint）。 */
  faint: boolean
  /** 闪烁。 */
  blink: boolean
  /** 隐形（invisible：字不画，背景照铺）。 */
  invisible: boolean
  /** 删除线。 */
  strikethrough: boolean
  /** 上划线。 */
  overline: boolean
  /** 下划线。 */
  underline: boolean
  /** 反显。 */
  inverse: boolean
}

/** 一段连续同样式的文本。 */
export interface StyleSegment {
  text: string
  style: TermStyle
}

/**
 * 输入文本里的链接区间（字符下标，闭开）—— 排版前由调用方按 segments 算好。
 *
 * ⚠️ 下标必须落在**交给 `layoutRows` 的那份文本**上（宽度替换后的文本，
 *   替换可能改变 UTF-16 长度）→ 由调用方逐段替换后再累加。
 */
export interface LinkSpan {
  /** 起始下标（含）。 */
  start: number
  /** 结束下标（不含）。 */
  end: number
  /** 链接 URI（与引擎 OSC 8 同一套口径）。 */
  uri: string
}

/** 一行。 */
export interface Row {
  /** 行内可见文本（不含转义序列）。 */
  text: string
  /** 样式分段（相邻同样式的片段已合并）。 */
  segments: StyleSegment[]
  /** 行宽（格）—— 占用格数，不含右侧留白。 */
  width: number
  /** 行内链接列区间（闭开；没有链接时缺省）。 */
  links?: EngineRowLink[]
}

/** 行来源的种类。 */
export type RowSourceKind = 'raw' | 'view' | 'data'

/** 行来源。 */
export interface RowSource {
  readonly kind: RowSourceKind
  /** 行数。 */
  readonly rowCount: number
  /** 取全部行。 */
  rows(): Row[]
}

/** 缺省制表位（终端缺省 8，与 `terminal.tabstop` 的兜底一致）。 */
export const DEFAULT_TABSTOP = 8

/** 布局参数。 */
export interface LayoutOptions {
  /** 本地列数（折行依据）。 */
  cols: number
  /** 码位 → 占几格（生产环境注入官方引擎的 unicode.h 裁决）。 */
  widthOf: (codepoint: number) => number
  /**
   * 制表位（tabstop）：制表符推进到下一个 `tabstop` 的整数倍列。
   *
   * 缺省 {@link DEFAULT_TABSTOP}（8）。会话级配置 `terminal.tabstop` 覆盖。
   */
  tabstop?: number
  /** 输入文本里的链接区间（字符下标，闭开；缺省 = 没有链接）。 */
  links?: LinkSpan[]
}

/** 缺省样式。 */
function defaultStyle(): TermStyle {
  return {
    fg: null,
    fgRgb: null,
    fgIndex: null,
    bg: null,
    bgRgb: null,
    bgIndex: null,
    underlineColorIndex: null,
    underlineColorRgb: null,
    bold: false,
    italic: false,
    faint: false,
    blink: false,
    invisible: false,
    strikethrough: false,
    overline: false,
    underline: false,
    inverse: false,
  }
}

/** 两个样式是否相同。 */
function sameStyle(a: TermStyle, b: TermStyle): boolean {
  return (
    a.fg === b.fg &&
    a.fgRgb === b.fgRgb &&
    a.fgIndex === b.fgIndex &&
    a.bg === b.bg &&
    a.bgRgb === b.bgRgb &&
    a.bgIndex === b.bgIndex &&
    a.underlineColorIndex === b.underlineColorIndex &&
    a.underlineColorRgb === b.underlineColorRgb &&
    a.bold === b.bold &&
    a.italic === b.italic &&
    a.faint === b.faint &&
    a.blink === b.blink &&
    a.invisible === b.invisible &&
    a.strikethrough === b.strikethrough &&
    a.overline === b.overline &&
    a.underline === b.underline &&
    a.inverse === b.inverse
  )
}

/**
 * 应用一批 SGR 参数，返回新样式。
 *
 * 扩展色（38 / 48）会**吞掉后续参数**（`38;5;n` / `38;2;r;g;b`）——
 * 否则 `38;5;1` 里的 "1" 会被误读成粗体。
 */
function applySgr(params: number[], style: TermStyle): TermStyle {
  const next = { ...style }
  for (let i = 0; i < params.length; i += 1) {
    const value = params[i]
    if (value === 0) {
      Object.assign(next, defaultStyle())
    } else if (value === 1) {
      next.bold = true
    } else if (value === 2) {
      next.faint = true
    } else if (value === 3) {
      next.italic = true
    } else if (value === 4) {
      next.underline = true
    } else if (value === 5) {
      next.blink = true
    } else if (value === 7) {
      next.inverse = true
    } else if (value === 8) {
      next.invisible = true
    } else if (value === 9) {
      next.strikethrough = true
    } else if (value === 21) {
      // 双下划线：引擎的标志位只有 underline → 按下划线处理
      next.underline = true
    } else if (value === 22) {
      next.bold = false
      next.faint = false
    } else if (value === 23) {
      next.italic = false
    } else if (value === 24) {
      next.underline = false
    } else if (value === 25) {
      next.blink = false
    } else if (value === 27) {
      next.inverse = false
    } else if (value === 28) {
      next.invisible = false
    } else if (value === 29) {
      next.strikethrough = false
    } else if (value === 53) {
      next.overline = true
    } else if (value === 55) {
      next.overline = false
    } else if ((value >= 30 && value <= 37) || (value >= 90 && value <= 97)) {
      next.fg = value
      next.fgRgb = null
      next.fgIndex = null
    } else if (value === 39) {
      next.fg = null
      next.fgRgb = null
      next.fgIndex = null
    } else if ((value >= 40 && value <= 47) || (value >= 100 && value <= 107)) {
      next.bg = value
      next.bgRgb = null
      next.bgIndex = null
    } else if (value === 49) {
      next.bg = null
      next.bgRgb = null
      next.bgIndex = null
    } else if (value === 38 || value === 48 || value === 58) {
      const mode = params[i + 1]
      const isForeground = value === 38
      const isBackground = value === 48
      if (mode === 5) {
        // ⚠️ **256 色索引原样保留**（D-R9）：不提前转成固定 Tango 的 RGB →
        //   转换层产出**调色板索引**（tag=1）→ 与引擎侧逐项对齐
        //   （0–15 走主题槽位、16–231 立方体、232–255 灰阶）。
        const index = params[i + 2] ?? 0
        i += 2
        if (isForeground) {
          next.fg = null
          next.fgRgb = null
          next.fgIndex = index
        } else if (isBackground) {
          next.bg = null
          next.bgRgb = null
          next.bgIndex = index
        } else {
          next.underlineColorIndex = index
          next.underlineColorRgb = null
        }
      } else if (mode === 2) {
        const rgb =
          (((params[i + 2] ?? 0) & 0xff) << 16) |
          (((params[i + 3] ?? 0) & 0xff) << 8) |
          ((params[i + 4] ?? 0) & 0xff)
        i += 4
        if (isForeground) {
          next.fg = null
          next.fgRgb = rgb
          next.fgIndex = null
        } else if (isBackground) {
          next.bg = null
          next.bgRgb = rgb
          next.bgIndex = null
        } else {
          next.underlineColorIndex = null
          next.underlineColorRgb = rgb
        }
      } else {
        i += 1
      }
    } else if (value === 59) {
      // 默认下划线颜色
      next.underlineColorIndex = null
      next.underlineColorRgb = null
    }
  }
  return next
}

/**
 * 布局内核：文本 → 行。
 *
 * 流程：**ANSI 解析**（SGR → 样式分段）→ **宽度裁决**（`widthOf`）→ **折行**。
 *
 * - CR / LF 都按**行分隔**处理（MUD 文本是 CRLF；单独 CR 少见）；
 *   **CRLF 只算一次分隔**（与引擎同口径）；
 * - 控制符（宽度 ≤ 0）**不占列、也不进可见文本**；
 * - 折行点：当前列放不下下一个码位时，先断行再放（宽字符占 2 格时同理）。
 */
export interface LayoutSpanRows {
  /** 该 span 覆盖的物理行区间（闭开）。 */
  rowRange: { start: number; end: number }
  /** 该 span 内是否含宽字符（占 2 格的码位）。 */
  hasWide: boolean
}

export interface LayoutRowsWithSpansResult {
  rows: Row[]
  /** 与输入 cuts 等长：每个切分区间覆盖的物理行范围 + 宽字符标记。 */
  spans: LayoutSpanRows[]
}

interface SpanAccumulator {
  minRow: number | null
  maxRow: number | null
  /**
   * 该 span 没有任何可见字符时，流经它结束位置时的零长度行号。
   *
   * ⚠️ 不能回填到整段文本末尾的 `rows.length`（会让 rowRange.start 失去单调
   *   递增，破坏二分换算，分屏锚点出现「行空洞」）。
   */
  boundaryRow: number | null
  hasWide: boolean
}

function layoutCore(
  text: string,
  options: LayoutOptions,
  cuts: number[] | null,
): LayoutRowsWithSpansResult {
  const src = String(text ?? '')
  const spanAcc = cuts
    ? cuts.map<SpanAccumulator>(() => ({
        minRow: null,
        maxRow: null,
        boundaryRow: null,
        hasWide: false,
      }))
    : []
  if (!src) {
    return {
      rows: [],
      spans: spanAcc.map(() => ({ rowRange: { start: 0, end: 0 }, hasWide: false })),
    }
  }
  const cols = Math.max(1, Math.floor(options.cols))
  const tabstop = Math.max(1, Math.floor(options.tabstop ?? DEFAULT_TABSTOP))

  const rows: Row[] = []
  let segments: StyleSegment[] = []
  let segmentText = ''
  let style = defaultStyle()
  let rowText = ''
  let column = 0
  /** 当前行已累计的链接列区间（闭开）。 */
  let rowLinks: EngineRowLink[] = []
  const linkSpans = Array.isArray(options.links) ? options.links : []

  // ── 消息切分区间（可选）：记录每个 span 触碰的物理行 / 宽字符 ──
  let spanCursor = 0
  /**
   * 越过 `offset` 所在 span 的切分边界时，给此前**没有任何可见字符**的 span
   * 记下当前位置的零长度行号（`[row, row)`）。
   *
   * 这样空消息 / 纯 ANSI / 零宽字符消息的 rowRange.start 仍按流顺序单调不减，
   * `anchorAtRow` 的二分与行号换算不会出现空洞。
   */
  const settleSpansBefore = (offset: number): void => {
    if (!cuts || cuts.length === 0) return
    while (spanCursor < cuts.length - 1 && offset >= cuts[spanCursor]) {
      const span = spanAcc[spanCursor]
      if (span && span.minRow === null && span.boundaryRow === null) {
        span.boundaryRow = rows.length
      }
      spanCursor += 1
    }
  }
  const spanOf = (offset: number): number => {
    if (!cuts || cuts.length === 0) return -1
    settleSpansBefore(offset)
    return spanCursor
  }
  const touch = (offset: number, row: number, wide = false): void => {
    if (!spanAcc.length) return
    const span = spanAcc[spanOf(offset)]
    if (!span) return
    if (span.minRow === null || row < span.minRow) span.minRow = row
    if (span.maxRow === null || row > span.maxRow) span.maxRow = row
    if (wide) span.hasWide = true
  }

  /** 某个**输入字符下标**是否落在链接区间里（命中就返回 URI）。 */
  const uriAt = (position: number): string | null => {
    for (const span of linkSpans) {
      if (position >= span.start && position < span.end) return span.uri
    }
    return null
  }

  /** 记一段落在链接里的列区间（相邻同 URI 合并）。 */
  const addLink = (start: number, cols: number, uri: string): void => {
    if (cols <= 0) return
    const last = rowLinks[rowLinks.length - 1]
    if (last && last.uri === uri && last.end === start) last.end = start + cols
    else rowLinks.push({ start, end: start + cols, uri })
  }

  const flushSegment = (): void => {
    if (!segmentText) return
    const last = segments[segments.length - 1]
    if (last && sameStyle(last.style, style)) last.text += segmentText
    else segments.push({ text: segmentText, style: { ...style } })
    segmentText = ''
  }

  const flushRow = (): void => {
    flushSegment()
    const row: Row = { text: rowText, segments, width: column }
    if (rowLinks.length) row.links = rowLinks
    rows.push(row)
    segments = []
    rowLinks = []
    rowText = ''
    column = 0
  }

  let index = 0
  while (index < src.length) {
    // 即使当前 token 最终没有任何可见字符（ESC / 零宽字符），也要结算已经越过的
    // 切分边界（否则空消息会留到整段文本末尾才回填行号）。
    settleSpansBefore(index)
    const ch = src[index]
    if (ch === ESC) {
      const escape = parseEscape(src, index)
      if (escape.sgr) {
        flushSegment()
        style = applySgr(escape.sgr, style)
      }
      index = escape.end
      continue
    }
    if (ch === '\t') {
      // 制表符：推进到下一个制表位（tabstop 的整数倍列），中间是**空格**。
      //
      // ⚠️ **必须显式展开**：引擎口径的宽度裁决对 C0 控制符返回 0
      // （`ghostty_unicode_codepoint_width(0x09) === 0`）→ 走下面的「控制符」
      // 分支就把它**整个丢掉** → 制表符后面的内容整体左移 → 与空格对齐的
      // 内容互相错开（2026-12-23 实测：分屏上半屏的制表符全部渲染不正确）。
      //
      // 引擎（libghostty-vt）把制表位之间的格子也填成空格 → 展开成空格
      // 与引擎**逐格一致**。
      let spaces = tabstop - (column % tabstop)
      if (column + spaces > cols) {
        // 这一行放不下整个制表位 → 先折行，再在新行上展开（引擎同口径）
        flushRow()
        spaces = Math.min(tabstop, cols)
      }
      touch(index, rows.length, false)
      const tabUri = uriAt(index)
      if (tabUri) addLink(column, spaces, tabUri)
      const blank = ' '.repeat(spaces)
      segmentText += blank
      rowText += blank
      column += spaces
      index += 1
      continue
    }
    if (ch === '\n' || ch === '\r') {
      // CRLF = **一次**换行（不是两次）—— 引擎就是这么处理的，MUD 文本又是
      // CRLF 行尾：不合并的话每条消息都会多出一行空行 → 上半屏的行数与
      // 引擎对不上（上下两块的内容错位，专文 §6.4）。
      touch(index, rows.length, false)
      if (ch === '\r' && src[index + 1] === '\n') index += 1
      flushRow()
      index += 1
      continue
    }
    // 普通文本：按**码点**走（代理对不能拆开）
    const charStart = index
    const charUri = uriAt(index)
    const codepoint = src.codePointAt(index)!
    const char = String.fromCodePoint(codepoint)
    const width = options.widthOf(codepoint)
    index += char.length
    if (width <= 0) continue
    if (column + width > cols) flushRow()
    touch(charStart, rows.length, width >= 2)
    if (charUri) addLink(column, width, charUri)
    segmentText += char
    rowText += char
    column += width
  }
  flushRow()

  if (spanAcc.length && rows.length) {
    // 末尾保留的换行符会让最后的 flushRow 再推一行空行（例如文本以两个换行
    // 结尾）—— 这一行没有字符触碰它，归到最后一条触碰过行的消息上。
    const lastRow = rows.length - 1
    const touchedLast = spanAcc.some((span) => span.maxRow === lastRow)
    if (!touchedLast) {
      let lastTouched = -1
      for (let i = spanAcc.length - 1; i >= 0; i -= 1) {
        if (spanAcc[i].maxRow !== null) {
          lastTouched = i
          break
        }
      }
      if (lastTouched >= 0) {
        spanAcc[lastTouched].maxRow = lastRow
      } else {
        const last = spanAcc.length - 1
        spanAcc[last].minRow = lastRow
        spanAcc[last].maxRow = lastRow
      }
    }
  }

  return {
    rows,
    spans: spanAcc.map((span) => {
      if (span.minRow === null || span.maxRow === null) {
        // 无可见字符消息：零长度区间，落在它流经的边界行（尾部消息用末尾行数）。
        const row = span.boundaryRow ?? rows.length
        return { rowRange: { start: row, end: row }, hasWide: false }
      }
      return {
        rowRange: { start: span.minRow, end: span.maxRow + 1 },
        hasWide: span.hasWide,
      }
    }),
  }
}

export function layoutRows(text: string, options: LayoutOptions): Row[] {
  return layoutCore(text, options, null).rows
}

/**
 * 连续文本排版 + 按字符切分区间（消息边界）记录各自覆盖的物理行范围。
 *
 * `cuts` 为每个区间的**独占结束字符下标**（升序；最后一项通常 = 文本长度）。
 * 行号空间与 `layoutRows` 完全一致（同一套解析/折行实现）。
 */
export function layoutRowsWithSpans(
  text: string,
  options: LayoutOptions,
  cuts: number[],
): LayoutRowsWithSpansResult {
  return layoutCore(text, options, Array.isArray(cuts) ? cuts : null)
}

/** 造一个行来源。 */
function makeSource(kind: RowSourceKind, text: string, options: LayoutOptions): RowSource {
  const rows = layoutRows(text, options)
  return {
    kind,
    get rowCount(): number {
      return rows.length
    },
    rows: (): Row[] => rows,
  }
}

/**
 * 原始来源：`session_text` 的服务端原文。
 *
 * @param text 原文（可含 ANSI）
 */
export function createRawRowSource(text: string, options: LayoutOptions): RowSource {
  return makeSource('raw', text, options)
}

/**
 * `session_view` 排版来源：语义数据 → 前端排版 → 行。
 *
 * @param render 排版器（注入，避免本模块依赖 UI 侧代码）；返回 null = 畸形载荷
 * @param view   语义载荷
 */
export function createViewRowSource(
  render: (view: unknown, opts: { cols: number }) => { text: string } | null,
  view: unknown,
  options: LayoutOptions,
): RowSource {
  const rendered = render(view, { cols: options.cols })
  if (!rendered) return makeSource('view', '', options)
  return makeSource('view', rendered.text, options)
}

/** 点键值的文本表示。 */
function formatValue(value: unknown): string {
  if (typeof value === 'string') return value
  try {
    return JSON.stringify(value) ?? String(value)
  } catch {
    return String(value)
  }
}

/**
 * `session_data` 来源：状态点键 → **点键行**。
 *
 * 通用表示（`键: 值`），**不绑定 UI** —— 终端主线仍按 v1 行为把 `session_data`
 * 拦在终端外（「控制事件不是终端文本」）；本层只固化「点键 → 行」的数据通路。
 *
 * @param payload 点键 JSON（如 `{"session.connected": true}`）
 */
export function createDataRowSource(payload: unknown, options: LayoutOptions): RowSource {
  const lines: string[] = []
  if (payload && typeof payload === 'object' && !Array.isArray(payload)) {
    for (const [key, value] of Object.entries(payload as Record<string, unknown>)) {
      lines.push(`${key}: ${formatValue(value)}`)
    }
  }
  return makeSource('data', lines.join('\n'), options)
}
