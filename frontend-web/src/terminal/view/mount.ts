// 终端宿主：canvas + 引擎 + 渲染器的装配（专文 §5.3 / §5.5）。
//
// 这一层把「引擎（WASM）」与「渲染器（canvas）」接到一块，并给上层一个
// 极窄的接口：**写文本 / 写字节 / 重绘 / 改尺寸 / 释放**。
//
// 分层边界（专文 §5.8）：本模块属终端内核（src/terminal/），**不 import Vue**；
// Vue 组件只负责把「会话的行缓冲」喂进来、把尺寸变化告知进来。
//
// WASM 产物**不入库**（§4.6）：构建期按 scripts/ghostty-vt.lock.json 下载 +
// sha256 校验，再拷进 public/ 随 dist 一起走 → 运行时从 publicPath 取。

// ⚠️ 路径层级：src/terminal/view/ → src/terminal/ → src/ → 工程根 → scripts/
import lock from '../../../scripts/ghostty-vt.lock.json'
import { instantiateGhostty } from '../core/wasm.ts'
import { createGhosttyEngine } from '../core/engine.ts'
import { createSelectionController } from '../core/selection.ts'
import { createSelectionInteraction, type SelectionInteraction } from './selectionInteraction.ts'
import { createCanvas2DRenderer } from './canvas2d/renderer.ts'
import { canvasSizes } from './canvas2d/geometry.ts'
import { get2dContext } from './canvas2d/context.ts'
import { codepointWidth } from '../core/bindings/unicode.ts'
import { readHyperlinkUri } from '../core/bindings/hyperlink.ts'
import { getEnumValue } from '../core/abi.ts'
import {
  createTerminalFormatter,
  type FormatOptions,
  type TerminalFormatter,
} from '../core/formatter.ts'
import { DEFAULT_TERMINAL_THEME, type TerminalTheme } from './canvas2d/palette.ts'
import type { BlinkMode } from './canvas2d/blink.ts'
import type { BoldMode, ItalicMode } from './canvas2d/styleModes.ts'
import type { ViewportProjection } from './renderer.ts'
import { layoutOf, viewportLayoutChanged, type ViewportLayout } from './viewportLayout.ts'
import type { EngineRow, TerminalEngine } from '../core/engine.ts'
import type { EngineCursorState } from '../core/bindings/render.ts'
import type { RowMark } from './triggerMark.ts'

/** 运行时加载 WASM 的路径（构建期由 scripts/copy-wasm.mjs 拷进 public/）。 */
export const WASM_URL = `/${lock.wasm.publicPath}`

/** 活动区的坐标系（链接命中检测用）。 */
const POINT_TAG_VIEWPORT = getEnumValue('GhosttyPointTag', 'VIEWPORT')

/**
 * 标记计算器（M5 S5.4）—— 拿到**本帧的光标状态** → 返回要画的标记。
 *
 * ⚠️ **为什么是回调而不是直接给数组**：标记的定位要用「客户端最后一行内容在
 *   活动区里的行号」→ 那要靠**引擎光标行**推出 → 而光标状态是**读行时**顺带
 *   捕获的（引擎 ABI：一帧只能读一次行）→ 组件在**调用 render 之前**拿到的
 *   光标是**上一帧**的（新数据刚到时差一行）→ 标记会落在错的行上。
 *
 *   → 宿主在**读完行之后**才回调 → 组件拿到的光标与本帧的行是同一份快照 ✓。
 */
export type RowMarkProvider = (cursor: EngineCursorState | null) => RowMark[]

/** 宿主装配参数。 */
export interface TerminalMountOptions {
  /** 列数。 */
  cols: number
  /** 行数。 */
  rows: number
  /** 格宽（像素）。 */
  cellWidth: number
  /** 格高（像素）。 */
  cellHeight: number
  /** 字体族（等宽栈）。 */
  fontFamily: string
  /** 字号（像素）。 */
  fontSize: number
  /** 设备像素比（M2 起用于高清绘制；缺省 1）。 */
  dpr?: number
  /** scrollback 行数上限（缺省见引擎的 DEFAULT_SCROLLBACK_LINES）。 */
  scrollbackLines?: number
  /** scrollback 字节上限（缺省不限）。 */
  scrollbackBytes?: number
  /** WASM 来源（URL 字符串 / 字节 / Response）。缺省走 publicPath。 */
  source?: string | ArrayBuffer | Uint8Array | Response
  /**
   * 主题（16 色板 + 前景 / 背景 / 光标 / 选区）。
   *
   * 形状与 xterm.js 的 `ITheme` 一致 → v1 的 `resolveTheme()` 产物直接可用。
   * 缺省用内核默认主题。
   */
  theme?: TerminalTheme
  /**
   * 「往宽回落」的目标字体（族名或字体栈）—— 框线 / 块元素原生 2 格。
   * 缺省用内核默认（**合并字体 PymudMono SC** 优先）。
   */
  defaultFont?: string
  /**
   * 「往窄回落」的目标字体（族名或字体栈）—— 1 格宽的窄体。
   * 缺省用内核默认（自带的窄体）。
   */
  fallbackFont?: string
  /**
   * 终端内是否画光标（`terminal.show_cursor`，默认 **false**）。
   *
   * ⚠️ 本项目的终端是**只读显示面** → **不画光标是设计决定**（D-R11 / §12.5）。
   *   缺省 false；「画光标」的绘制分支在渲染层里（TODO，S-B9）。
   */
  showCursor?: boolean
  /**
   * 闪烁（SGR 5/6）的**视觉形态**（M5 S5.1）。
   *
   * 缺省 `inverse`（前景/背景互换）—— 与后端配置项 `terminal.blink_mode` 的缺省一致。
   */
  blinkMode?: BlinkMode
  /** 粗体显示形态（terminal.bold_mode）。 */
  boldMode?: BoldMode
  /** 斜体显示形态（terminal.italic_mode）。 */
  italicMode?: ItalicMode
}

/** 宿主的几何度量（D-R1）。 */
export interface TerminalMountMetrics {
  /** 列数。 */
  cols: number
  /** 行数。 */
  rows: number
  /** 单格宽度（CSS 像素）。 */
  cellWidth: number
  /** 单格高度（CSS 像素）。 */
  cellHeight: number
}

/** 终端宿主。 */
export interface TerminalMount {
  readonly engine: TerminalEngine
  /**
   * 选区交互（鼠标 / 触摸拖选；M5 S5.2）。
   *
   * ⚠️ **坐标是「引擎的活动区格坐标」**（列 + 行）—— 像素 → 格的换算由
   *   调用方做（它才知道画布与视口矩形的位置）。
   */
  readonly selection: SelectionInteraction
  /** 写一段文本（内部编码成 UTF-8）。 */
  writeText(text: string): void
  /** 写一段字节。 */
  writeBytes(data: Uint8Array): void
  /**
   * 重绘一帧（读引擎状态 → 交给渲染器）。
   *
   * @param marks 标记计算器（M5 S5.4；宿主在读完行之后回调）
   */
  render(marks?: RowMarkProvider): void
  /** 改几何（列 / 行 / 格宽 / 格高）。 */
  resize(metrics: TerminalMountMetrics): void
  /** 换主题（只改颜色，不改布局）。 */
  setTheme(theme: TerminalTheme): void
  /** 换字体 / 换字号（基线与四象限角色随之重算）。 */
  setFont(fontFamily: string, fontSize: number): void
  /** 换闪烁（SGR 5/6）的**视觉形态**（M5 S5.1；配置项 `terminal.blink_mode`）。 */
  setBlinkMode(mode: BlinkMode): void
  /** 换粗体显示形态（配置项 `terminal.bold_mode`）。 */
  setBoldMode(mode: BoldMode): void
  /** 换斜体显示形态（配置项 `terminal.italic_mode`）。 */
  setItalicMode(mode: ItalicMode): void
  /**
   * **强制整屏重绘**（D-R10 的闸门）。
   *
   * 画布上已有的像素**不再可信**时调用 —— 换主题之外的触发条件：
   *   ⑤ **重建**（RIS，引擎复位 + 全部行重写）；
   *   ⑥ **视口矩形变化**（拖分隔线：行内容没变，**y 变了**）；
   *   ⑦ **视口行区间变化**（分屏锚点平移：上半屏整块换内容）。
   *
   * ⚠️ 只置**哨兵**，不立刻画 —— 下一帧按「整屏重画」处理。
   */
  invalidateAll(): void
  /**
   * 量一个码位占几格（**引擎口径**）。
   *
   * 上半屏（消息缓存）自己排版时要用**同一个**宽度裁决 ——
   * 另写一份宽度表就会与服务端口径漂移（专文 §7.2.4）。
   */
  widthOf(codepoint: number): number
  /**
   * 把终端内容格式化成**纯文本**或 **VT 序列**（复制用；M5 S5.3）。
   *
   * ⚠️ **为什么在宿主里做**：formatter 要用引擎的 WASM 实例（组件层拿不到）
   *   → 由宿主代劳。
   */
  format(options?: FormatOptions): string
  /**
   * 取某个格子上的**超链接 URI**（M5 S5.5；OSC 8 链接的命中检测）。
   *
   * @param x 列号（视口坐标）
   * @param y 行号（视口坐标）
   * @returns URI；**该格没有链接**时返回 `null`
   */
  hyperlinkUriAt(x: number, y: number): string | null
  /**
   * 按视口**分区绘制**一帧（M4：分屏的上下两块）。
   *
   * 没有自带行的视口（= 下半屏）用**引擎的行**当数据源，行号空间 = 整帧的
   * 行号空间 → 渲染器按该视口的 `rowRange` 切出要显示的那一段。
   *
   * ⚠️ 宿主**不改**调用方给的 `rowRange` —— 显示哪一段是调用方的口径
   *   （下半屏要显示引擎视口的最后 N 行 = 最新的那些）。
   *
   * ⚠️ **唯一的例外（D-R11 v1.1）**：引擎视口的**末尾只有光标**（那一行没有
   *   内容）时，末尾空行**不计入**下半屏 → 下半屏的行区间整体**上移一行**
   *   → 下半屏取的是「最后 N 行**内容**」→ 末行是内容行（底部无空白）。
   *   末尾**有内容**时（典型：MUD 的 `>` 提示行）**不调整** → 提示行必可见。
   */
  renderViewports(viewports: ViewportProjection[], marks?: RowMarkProvider): void
  /**
   * 最近一帧某个视口**实际渲染**的行区间（分屏下半屏的 D-R11 末尾空行调整之后）。
   *
   * 组件层的指针 → 引擎行号换算必须用**这份**区间（不能用「视口最后 N 行」
   * 的旧公式 —— 末尾空行被排除时画面整体上移一行 → 旧公式会差一行）。
   *
   * @returns 行区间；该视口尚未渲染 / 已回到单视口时为 `null`
   */
  viewportRowRange(id: string): { start: number; end: number } | null
  /**
   * 连续模式下「显示行号 → 引擎视口行号」的偏移。
   *
   * 正常为 `0`；当视口最后一行**只有光标**、不显示它并从上方 overscan 补一行
   * 内容时，顶部显示行对应引擎视口 `y = -1` → 返回 `-1`（引擎视口行号 =
   * 显示局部行号 + 本偏移）。
   */
  displayRowOffset(): number
  /** 释放资源。 */
  dispose(): void
}

/**
 * 在一块 canvas 上装配终端宿主。
 *
 * @param canvas 目标画布
 * @param options 尺寸与字体
 */
export async function mountTerminal(
  canvas: HTMLCanvasElement,
  options: TerminalMountOptions,
): Promise<TerminalMount> {
  const source = options.source ?? WASM_URL
  const bytes = typeof source === 'string' ? await fetch(source) : source
  const exports = await instantiateGhostty(bytes)

  const engine = createGhosttyEngine(exports, options.cols, options.rows, {
    ...(options.scrollbackLines === undefined
      ? {}
      : { scrollbackLines: options.scrollbackLines }),
    ...(options.scrollbackBytes === undefined
      ? {}
      : { scrollbackBytes: options.scrollbackBytes }),
    // 连续模式「末尾仅光标行不显示」时从上方补一行历史内容（行号 -1）
    overscanAbove: 1,
  })
  // ⚠️ 拿不到 2D 上下文 → 引擎的句柄也不能留着（泄漏）→ 先释放再抛。
  let ctx: CanvasRenderingContext2D
  try {
    ctx = get2dContext(canvas)
  } catch (error) {
    engine.dispose()
    throw error
  }

  const dpr = options.dpr ?? 1
  let cols = options.cols
  let rows = options.rows
  let cellWidth = options.cellWidth
  let cellHeight = options.cellHeight

  /**
   * 设定 canvas 的尺寸。
   *
   * D-R1：**CSS 尺寸固定为整格尺寸**（cols × cellWidth、rows × cellHeight），
   * **内部分辨率 = CSS 尺寸 × dpr** → 两边严格成比例 → 浏览器不会再整体拉伸。
   * 不足一格的余量留在容器里（露容器底色），不拉伸去凑满。
   */
  const applyCanvasSize = (): void => {
    const sizes = canvasSizes(cols, rows, cellWidth, cellHeight, dpr)
    canvas.style.width = `${sizes.cssWidth}px`
    canvas.style.height = `${sizes.cssHeight}px`
    canvas.width = sizes.internalWidth
    canvas.height = sizes.internalHeight
  }
  applyCanvasSize()

  // ⚠️ **首帧之前先铺一遍主题背景**（2026-12-23 人工验收）：
  //   可见画布的 2D 上下文用 `alpha: false`（S-A4）→ 画布**不透明** →
  //   刚建好时是**纯黑**。首帧还要等引擎 / 字体就绪 → 这段时间会露一段黑。
  //   → 建好画布就先铺上主题底色 → 终端区从第一刻起就是主题背景色。
  //
  //   （**逐帧**的铺底归渲染器管：整屏重画时铺整块、增量时只铺脏行。）
  {
    const background = options.theme?.background ?? DEFAULT_TERMINAL_THEME.background
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.fillStyle = background
    ctx.fillRect(0, 0, canvas.width / dpr, canvas.height / dpr)
  }

  const renderer = createCanvas2DRenderer(ctx, {
    cols,
    rows,
    cellWidth,
    cellHeight,
    fontFamily: options.fontFamily,
    fontSize: options.fontSize,
    dpr,
    ...(options.theme === undefined ? {} : { theme: options.theme }),
    ...(options.defaultFont === undefined ? {} : { defaultFont: options.defaultFont }),
    ...(options.fallbackFont === undefined ? {} : { fallbackFont: options.fallbackFont }),
    ...(options.showCursor === undefined ? {} : { showCursor: options.showCursor }),
    ...(options.blinkMode === undefined ? {} : { blinkMode: options.blinkMode }),
    ...(options.boldMode === undefined ? {} : { boldMode: options.boldMode }),
    ...(options.italicMode === undefined ? {} : { italicMode: options.italicMode }),
  })

  let disposed = false

  /**
   * 选区控制器 + 拖选交互（M5 S5.2）。
   *
   * 几何里的 `screenHeight` 是**表面高**（像素）—— 引擎用它判断拖到边缘时
   * 要不要自动滚动；`paddingLeft` = 0（网格从画布左边缘起）。
   */
  const selectionController = createSelectionController(exports, engine.handle, {
    geometry: {
      columns: cols,
      cellWidth,
      paddingLeft: 0,
      screenHeight: rows * cellHeight,
    },
  })
  const selection = createSelectionInteraction(selectionController)

  /**
   * 终端的**格式化器**（复制用；M5 S5.3）—— 懒建，用到才建。
   *
   * ⚠️ formatter 只借终端的引用 → **终端必须活得比它长** → 宿主释放时一并
   *   释放 formatter ✓。
   */
  let formatter: TerminalFormatter | null = null

  /**
   * 上一帧的绘制模式（`null` = 还没画过）。
   *
   * ⚠️ **模式切换（连续 ⇄ 分屏）必须整屏重画**（D-R10 ⑥「视口矩形变化」）：
   * 画布上原来画的是**另一种布局**的像素 —— 只重绘脏行的话，没被脏行覆盖的
   * 区域会留着上一种布局的残迹。
   */
  let lastMode: 'single' | 'split' | null = null

  /**
   * 上一帧的**视口布局**（D-R10 ⑥⑦ 的变更判定用）。
   *
   * ⚠️ 只留**布局**（矩形 / 行区间）—— 行内容变了是**脏行**的活，
   *   不该在这里触发整屏重画。
   */
  let lastViewportLayout: ViewportLayout[] | null = null

  /**
   * 最近一帧**实际渲染**的、各视口的行区间（id → rowRange）。
   *
   * ⚠️ 必须取**调整后**的 `adjusted`（D-R11 会把下半屏行区间上移一行）——
   *   组件层据此换算指针行号；单视口渲染时清空（避免读到上一帧分屏的布局）。
   */
  let renderedViewportRanges: Record<string, { start: number; end: number }> | null = null

  /**
   * 连续模式当前「显示行 → 引擎视口行」偏移（`0` 或 `-1`）。
   *
   * `-1` = 顶部显示的是上方 overscan 行（末尾仅光标行不显示时）。
   */
  let singleRowOffset = 0

  /**
   * 连续模式的**行缓存**（视口行号 → 最新读到的行）。
   *
   * 用来在「末尾空行 ⇄ 提示行」切换导致显示窗口上移 / 下移时，从缓存拼出
   * 整屏行（增量脏行路径只拿到变化的那几行，拼不齐全屏）。
   */
  const rowCache = new Map<number, EngineRow>()

  /**
   * 读这一帧要画的行（S-A3）。
   *
   * · **整屏重绘**（D-R10 的触发条件命中）→ 读**全部**行；
   * · 否则 → 只读**脏行**（引擎 ABI 的 per-row DIRTY，真 WASM 实测）。
   *
   * ⚠️ 两个读法**互斥**：各自做一次 `updateRenderState`，一次 update 只认
   *   「自上次 update 以来的变化」→ 同一帧只能调一个。
   */
  const readRowsForFrame = (
    mode: 'single' | 'split',
  ): { rows: EngineRow[]; full: boolean } => {
    const modeChanged = lastMode !== null && lastMode !== mode
    lastMode = mode
    // ⚠️ **选区变了要主动整屏重画**。
    //
    //   **实测事实**（真 WASM 探针，2026-12-23）：`ghostty_terminal_set(
    //   OPT_SELECTION, …)`（装选区**和**清选区）都会让引擎把**全屏**标脏
    //   → 增量路径本身就能拿到全部行 → 这里其实**不强制**也画得出来。
    //
    //   **为什么还要强制**：① 增量重绘的正确性依赖引擎的脏标记语义，而
    //   「选区变化 → 全屏标脏」是引擎的**实现细节**，不是它的契约 —— 万一
    //   哪天只标脏**相交**的行，旧选区那一行就不会被重画 → **残留旧高亮**
    //   （这种 bug 在脏行机制下极难肉眼发现）；② 与渲染层既有的口径一致
    //   （「宁可多画，不可漏画」）。
    if (selection.changed()) {
      renderer.invalidateAll()
      selection.consumeChange()
    }
    // 分屏：两个视口的数据源不同（引擎 / 消息缓存）→ 保持整屏重绘
    const full = mode === 'split' || modeChanged || renderer.needsFullRedraw()
    return {
      rows: full ? engine.readRows() : engine.readDirtyRows(),
      full,
    }
  }

  /**
   * 视口的**末行是不是只有光标**（D-R11 v1.1 的判据）。
   *
   * **判据 = 该行有没有内容**，不是「它是不是最后一行」：
   *   · 末尾只有光标（光标在行首、后面无内容）→ 那一行是**末尾空行**；
   *   · 末尾有内容且没有换行符（MUD 的 `>` 提示行）→ **内容必须显示**。
   *
   * **行内容的判据（真 WASM 实测）**：空格格子 = **码位 0**；空格**字符** =
   * 码位 32（那是内容）→ 「有没有内容」= 有没有码位 ≠ 0 的格子。
   *
   * ⚠️ **一帧只能读一次行**（`updateRenderState` 互斥）→ 这个判据只能从
   *   **本帧已经读到的行**里推 → 由 {@link renderViewports} 在读完行之后调用。
   */
  const rowIsBlank = (row: EngineRow): boolean =>
    !row.cells.some((cell) => cell.codepoint !== 0)

  const lastRowIsBlank = (rows: EngineRow[]): boolean => {
    if (rows.length === 0) return false
    const last = rows[rows.length - 1] as EngineRow
    return rowIsBlank(last)
  }

  return {
    engine,
    selection,

    writeText(text: string): void {
      if (disposed) return
      engine.writeText(text)
    },

    writeBytes(data: Uint8Array): void {
      if (disposed) return
      engine.write(data)
    },

    render(marks?: RowMarkProvider): void {
      if (disposed) return
      // 单视口（连续模式）：上一帧分屏视口的行区间读数失效。
      renderedViewportRanges = null
      const { rows: rawRows, full } = readRowsForFrame('single')
      if (full) rowCache.clear()
      for (const row of rawRows) rowCache.set(row.index, row)

      // 末尾仅光标行不显示：若上方有 overscan 历史行，显示窗口整体上移一行
      // （显示 y=-1..rows-2），底部就是内容行；末尾有内容（> 提示）则保持原样。
      const lastRow = rowCache.get(rows - 1)
      const lastBlank = lastRow ? rowIsBlank(lastRow) : false
      const shifted = lastBlank && rowCache.has(-1) && rows > 1
      const nextOffset = shifted ? -1 : 0
      const offsetChanged = nextOffset !== singleRowOffset
      if (offsetChanged) {
        singleRowOffset = nextOffset
        renderer.invalidateAll()
      }

      let drawRows: EngineRow[]
      if (full || offsetChanged) {
        drawRows = []
        const from = shifted ? -1 : 0
        const to = shifted ? rows - 2 : rows - 1
        for (let index = from; index <= to; index += 1) {
          const row = rowCache.get(index)
          if (row) drawRows.push(row)
        }
      } else {
        const from = shifted ? -1 : 0
        const to = shifted ? rows - 2 : rows - 1
        drawRows = rawRows.filter((row) => row.index >= from && row.index <= to)
      }

      // 光标状态与行来自**同一份**渲染状态快照（D-R11 的「画光标」分支的输入）
      const cursor = engine.readCursor()
      renderer.render([], {
        rows: drawRows,
        // 显示窗口从 y=-1 开始时整体下移一格：rowTop = 格高 + y×格高
        originY: shifted ? cellHeight : 0,
        cursor,
        marks: marks ? marks(cursor) : undefined,
      })
      // 一帧画完 → 消费掉引擎的脏标记。
      // ⚠️ 不清的话，下一帧会**重复**重绘同一批行（DIRTY 是消费型标记）。
      engine.cleanRenderState()
    },

    resize(metrics: TerminalMountMetrics): void {
      if (disposed) return
      cols = metrics.cols
      rows = metrics.rows
      cellWidth = metrics.cellWidth
      cellHeight = metrics.cellHeight
      engine.resize(cols, rows)
      // ⚠️ **先改画布尺寸、再通知渲染器**（2026-12-23 人工验收）：
      //   `canvas.width = …` 会**清空**画布 → 不透明画布清空后是**纯黑** →
      //   渲染器在 `resize()` 里立刻铺一遍主题背景 → 下一帧重画之前不露黑。
      //
      //   ⚠️ **顺序不可颠倒**（D13，2026-12-23 人工验收）：改画布尺寸会**复位
      //   2D 上下文的绘制状态**（font → 浏览器缺省 `10px sans-serif`…）→
      //   渲染器必须**在改尺寸之后**被通知，才能失效它的字体串缓存
      //   （`renderer.resize()` 里的 `lastFont = null`）→ 否则之后每帧都用
      //   缺省字体画字 → 字符的尺寸与位置全歪。
      applyCanvasSize()
      renderer.resize({ cols, rows, cellWidth, cellHeight, dpr })
      // ⚠️ 格子尺寸变了 → 拖选的落点换算也要跟着变（引擎用它做边缘自动滚动）。
      selectionController.setGeometry({
        columns: cols,
        cellWidth,
        paddingLeft: 0,
        screenHeight: rows * cellHeight,
      })
    },

    setTheme(theme: TerminalTheme): void {
      if (disposed) return
      renderer.setTheme(theme)
    },

    setFont(fontFamily: string, fontSize: number): void {
      if (disposed) return
      renderer.setFont(fontFamily, fontSize)
    },

    setBlinkMode(mode: BlinkMode): void {
      if (disposed) return
      renderer.setBlinkMode(mode)
    },

    setBoldMode(mode: BoldMode): void {
      if (disposed) return
      renderer.setBoldMode(mode)
    },

    setItalicMode(mode: ItalicMode): void {
      if (disposed) return
      renderer.setItalicMode(mode)
    },

    invalidateAll(): void {
      if (disposed) return
      renderer.invalidateAll()
    },

    widthOf(codepoint: number): number {
      return codepointWidth(exports, codepoint)
    },

    format(options?: FormatOptions): string {
      if (disposed) return ''
      if (!formatter) formatter = createTerminalFormatter(exports, engine.handle)
      return formatter.format(options)
    },

    hyperlinkUriAt(x: number, y: number): string | null {
      if (disposed) return null
      return readHyperlinkUri(exports, engine.handle, x, y, POINT_TAG_VIEWPORT)
    },

    renderViewports(viewports: ViewportProjection[], marks?: RowMarkProvider): void {
      if (disposed) return
      // 整帧的行 = 引擎的行（引擎的行只有宿主拿得到）。
      // ⚠️ **先读行**：D-R11 的「末尾空行不计入」要靠本帧读到的行判定，
      //   而一帧只能读一次（`updateRenderState` 互斥）。
      singleRowOffset = 0
      const { rows } = readRowsForFrame('split')
      // ⚠️ **D-R11（v1.1）：末尾只有光标的空行不计入下半屏** ——
      //   分屏下半屏取「引擎视口的**最后 N 行内容**」→ 末尾那一行（只有光标、
      //   没有内容）**不计入** → 下半屏整体上移一行 → **末行是内容行**
      //   （底部不再有空白行；末尾有内容时（如 MUD 的 `>` 提示行）**照常计入**，
      //   提示行必可见）。
      //
      //   ⚠️ 调整**只能发生在这里**：判据要用本帧读到的行，而一帧只能读一次行。
      const adjusted = lastRowIsBlank(rows)
        ? viewports.map((vp) => {
            // 自带行的视口（= 上半屏的消息缓存）不参与（它跟引擎的行无关）
            if (vp.rows) return vp
            const start = Math.max(0, vp.rowRange.start - 1)
            return {
              ...vp,
              rowRange: { start, end: Math.max(start, vp.rowRange.end - 1) },
            }
          })
        : viewports
      // **视口布局变了**（矩形 / 行区间）→ 旧像素的位置全错 → 整屏重画
      // （D-R10 ⑥⑦：拖分隔线只改 rect、行内容没变但 y 变了；锚点平移换内容）。
      //
      // ⚠️ 这是**兜底**：组件层另有显式接线（拖分隔线 / 锚点平移 / 重建），
      //   这里是接住「改了布局却没有专门 watcher」的路径（配置改比例、容器变尺寸……）。
      const layout = layoutOf(adjusted)
      if (viewportLayoutChanged(lastViewportLayout, layout)) {
        renderer.invalidateAll()
      }
      lastViewportLayout = layout
      // 记录**实际渲染**的行区间（组件层指针换算用）。
      renderedViewportRanges = {}
      for (const vp of adjusted) {
        renderedViewportRanges[vp.id] = {
          start: vp.rowRange.start,
          end: vp.rowRange.end,
        }
      }
      // 自带行的视口（= 上半屏的消息缓存）用自己的行号空间，渲染器按它自己的
      // rowRange 切；没自带行的视口（= 下半屏）从整帧里按 rowRange 切。
      // 光标状态与行来自**同一份**渲染状态快照（D-R11 的「画光标」分支的输入）
      const cursor = engine.readCursor()
      renderer.render(adjusted, {
        rows,
        originY: 0,
        cursor,
        marks: marks ? marks(cursor) : undefined,
      })
      engine.cleanRenderState()
    },

    viewportRowRange(id: string): { start: number; end: number } | null {
      if (disposed) return null
      const range = renderedViewportRanges?.[id]
      return range ? { start: range.start, end: range.end } : null
    },

    displayRowOffset(): number {
      return singleRowOffset
    },

    dispose(): void {
      if (disposed) return
      disposed = true
      formatter?.dispose()
      formatter = null
      selection.dispose()
      renderer.dispose()
      engine.dispose()
    },
  }
}
