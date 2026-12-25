// 引擎抽象层（§5.3）—— **对上层隐藏 WASM**。
//
// 视图层与特性层**不允许**出现任何 `ghostty_*` 符号（§5.8 的边界：
// 任何终端语义都不写在 Vue 组件里）。这一层就是那道边界：
//   绑定层（bindings/*）→ 引擎抽象（engine.ts）→ 行来源 / 视图 / 特性层
//
// 换引擎、换绑定实现时，视图层与特性层一行都不用改。

import type { GhosttyExports } from './wasm.ts'
import {
  createRenderState,
  createRowCells,
  createRowIterator,
  rowViewportYInto,
  setRenderStateOverscan,
  cellRaw,
  cellStyle,
  cleanRenderState as cleanRenderStateRaw,
  freeRenderState,
  freeRowCells,
  freeRowIterator,
  getRenderStateSize,
  readCursor,
  rowCellsNext,
  rowIteratorNext,
  rowIteratorNextDirty,
  rowSelection,
  updateRenderState,
  type EngineCursorState,
  type RenderStateHandle,
  type RowIteratorHandle,
} from './bindings/render.ts'
import {
  createTerminal,
  encodeUtf8,
  freeTerminal,
  readActiveCursorRow as readActiveCursorRowRaw,
  readScrollbar,
  resizeTerminal,
  scrollViewport,
  setScrollbackLimits,
  writeVt,
  type ScrollViewportBehavior,
  type TerminalHandle,
} from './bindings/terminal.ts'
import {
  cellCodepointInto,
  cellWideInto,
  parseStyle,
  type CellStyle,
  type CellWide,
} from './bindings/style.ts'
import { alloc, free, memoryView } from './wasm.ts'
import { getSizeMax } from './abi.ts'
import { normalizeLineEndingBytes, normalizeLineEndings } from './lineEndings.ts'

/**
 * 默认 scrollback 行数。
 *
 * 与 v1 同源：xterm 的 `scrollback: store.bufferLimit`（默认 5000，跟随后端
 * `terminal.buffer_lines`）。引擎**默认没有行数上限**，而字节上限默认只有
 * 10,000 字节（≈ 一页 ≈ 800 余行）—— 都不设的话会话历史存不住。
 */
export const DEFAULT_SCROLLBACK_LINES = 5000

/** 引擎创建参数。 */
export interface GhosttyEngineOptions {
  /**
   * scrollback 行数上限（0 = 禁用 scrollback 并清掉已有历史）。
   * 缺省 {@link DEFAULT_SCROLLBACK_LINES}。
   */
  scrollbackLines?: number
  /**
   * scrollback 字节上限。缺省**不限**（SIZE_MAX）—— 行数上限已经兜住了内存，
   * 字节上限交给引擎自己按页裁剪会很难预测。
   */
  scrollbackBytes?: number
  /**
   * 视口**上方**额外捕获的 overscan 行数（缺省 0）。
   *
   * 终端宿主设为 1：末尾仅光标行不显示时，从上方补一行历史内容
   * （行号 `-1`），以保持屏幕填满。
   */
  overscanAbove?: number
  /** 视口**下方**额外捕获的 overscan 行数（缺省 0）。 */
  overscanBelow?: number
}

/** 引擎产出的一格。 */
export interface EngineCell {
  /** 码位（0 表示空格 / 无内容）。 */
  codepoint: number
  /** 宽度标记。 */
  wide: CellWide
  /** 样式。 */
  style: CellStyle
}

/**
 * 行内链接列区间（列号，闭开）。
 *
 * 消息级行（`toEngineRows` 的产物）自带；引擎行不设（引擎的链接走
 * `hyperlinkUriAt` 逐格查）。上半屏的命中检测靠它（D35）。
 */
export interface EngineRowLink {
  /** 起始列（含）。 */
  start: number
  /** 结束列（不含）。 */
  end: number
  /** 链接 URI（与引擎 OSC 8 同一套口径）。 */
  uri: string
}

/** 引擎产出的一行。 */
export interface EngineRow {
  /** 行号（从 0 起，渲染状态里的顺序）。 */
  index: number
  /** 单元格。 */
  cells: EngineCell[]
  /**
   * 该行的**选区范围**（行内列区间，含两端）。
   *
   * ⚠️ `undefined` = 该行**不与当前选区相交**（引擎对不相交的行返回
   *   `GHOSTTY_NO_VALUE`）—— 不是「选区为空」。
   */
  selection?: { startX: number; endX: number }
  /**
   * 该行的**链接列区间**（消息级行可选携带；引擎行缺省）。
   *
   * ⚠️ 与 `selection` 一样是行内列号空间（0 起）；列区间**闭开**。
   */
  links?: EngineRowLink[]
}

/**
 * 引擎的**视口位置**（官方 `GhosttyTerminalScrollbar`）。
 *
 * - `total`  —— 可滚动区域的总行数；
 * - `offset` —— 视口顶行在可滚动区域里的偏移；
 * - `len`    —— 视口行数。
 */
export interface EngineViewportInfo {
  total: number
  offset: number
  len: number
}

/** 终端引擎的抽象接口。 */
export interface TerminalEngine {
  /**
   * 终端句柄（opaque；wasm32 上就是一个整数）。
   *
   * ⚠️ **只给需要直接调 ABI 的上层用**（如 `core/selection.ts` 的选区控制器）
   * —— 常规操作走本接口的方法，不要拿它自己调 ABI。
   */
  readonly handle: number
  readonly cols: number
  readonly rows: number
  /** 写入 VT 字节流。 */
  write(data: Uint8Array): void
  /** 写入一段文本（内部编码成 UTF-8）。 */
  writeText(text: string): void
  /** 调整尺寸。 */
  resize(cols: number, rows: number): void
  /**
   * 滚动**原生视口**（专文 §5.4 / §5.5）。
   *
   * 客户端只在**用户主动滚动**时调它；写入时**不调** —— 贴底时新数据把视口
   * 顶下去是引擎自己的行为（旧补丁层在写完之后强制贴底，会把用户上翻的位置
   * 强行拽回底部）。
   */
  scrollViewport(behavior: ScrollViewportBehavior): void
  /** 读当前渲染状态的全部行。 */
  readRows(): EngineRow[]
  /**
   * 读当前渲染状态的**脏行**（需要重绘的行）—— S-A3 的增量重绘来源。
   *
   * **脏行来源 = 引擎 ABI 的 per-row DIRTY**（权威产物，不是启发式行指纹）。
   * 真 WASM 实测的语义：
   *   · **首帧全脏** —— 终端从未被渲染过 → 没有基线可比 → 整屏都要画；
   *   · DIRTY 是**消费型**标记 —— 不会自己清零 → 必须由消费方调
   *     {@link cleanRenderState} 才清；
   *   · 清零后写一行 → 只有「被写的那行 + 光标所在行」脏。
   *
   * ⚠️ 与 {@link readRows} **互斥**：两者各自做一次 `updateRenderState`
   *   （一次 update 只认「自上次 update 以来的变化」）→ **同一帧只能调一个**。
   */
  readDirtyRows(): EngineRow[]
  /**
   * 读回**光标状态**（视口坐标 / 可见性 / 闪烁 / 颜色）。
   *
   * ⚠️ **不额外刷新渲染状态** —— 读的是**上一次读行时**捕获的那一份
   *   （`updateRenderState` 一帧只能做一次：做了两次，第二次就看不到
   *   「自上次 update 以来的变化」→ 脏行会读空）。
   *   → 语义 = 「这一帧的光标位置」✓（读行与读光标同一份快照）。
   *
   * 从未读过行时返回 `null`。
   */
  readCursor(): EngineCursorState | null
  /**
   * 清掉所有脏标记（**一帧完整画成功后**调用）。
   *
   * 官方头文件：「Call this only after a complete frame has been rendered
   * successfully」—— 不清的话，下一帧会**重复**重绘同一批行。
   */
  cleanRenderState(): void
  /**
   * 读回**视口位置**（滚动条状态）。
   *
   * 客户端据此判断「用户现在在看哪一段」—— 分屏初始锚点要定位到用户实际在看的
   * 位置，而不是「假定用户在底部」（known-defects.md D2）。
   */
  viewportInfo(): EngineViewportInfo
  /**
   * 读回**活动区**光标行（0 起）—— 与视口无关。
   *
   * `readCursor().y` 是**视口坐标**：视口上滚后光标不在可见视口内 → 返回
   * `null`。需要把选区（视口行）换算回客户端行时，锚定要用活动区行
   * （`copyANSI`，D19）。
   */
  readActiveCursorRow(): number
  /** 释放资源。 */
  dispose(): void
}

/**
 * 用 libghostty-vt 的 WASM 产物实现引擎抽象。
 *
 * @param exports 已实例化的引擎导出
 * @param cols 列数
 * @param rows 行数
 * @param options scrollback 上限等创建参数
 */
export function createGhosttyEngine(
  exports: GhosttyExports,
  cols: number,
  rows: number,
  options: GhosttyEngineOptions = {},
): TerminalEngine {
  const terminal = createTerminal(exports, cols, rows)
  try {
    setScrollbackLimits(exports, terminal.handle, {
      lines: options.scrollbackLines ?? DEFAULT_SCROLLBACK_LINES,
      bytes: options.scrollbackBytes ?? getSizeMax(),
    })
  } catch (error) {
    // 设置失败 → 句柄不能泄漏（失败即抛，不降级）
    freeTerminal(exports, terminal.handle, terminal.slot)
    throw error
  }
  const renderState = createRenderState(exports)
  if ((options.overscanAbove ?? 0) > 0 || (options.overscanBelow ?? 0) > 0) {
    setRenderStateOverscan(
      exports,
      renderState.handle,
      options.overscanAbove ?? 0,
      options.overscanBelow ?? 0,
    )
  }
  /**
   * 最近一次读行时捕获的光标状态（与那一帧的行来自**同一份**渲染状态快照）。
   *
   * ⚠️ 只有读行（`updateRenderState`）之后才有值 → 单独调用 {@link readCursor}
   *   不会额外刷新（见接口注释）。
   */
  let cursorState: EngineCursorState | null = null
  let currentCols = cols
  let currentRows = rows
  let disposed = false

  const assertAlive = (): void => {
    if (disposed) throw new Error('引擎已释放')
  }

  /**
   * 读一批行。
   *
   * @param iterator 行迭代器（**一次性** —— 读之前必须先推进到那一行）
   * @param next     取下一行的行号（返回 null = 结束）
   */
  const collectRows = (
    iterator: RowIteratorHandle,
    next: () => number | null,
  ): EngineRow[] => {
    const rows: EngineRow[] = []
    const cellSlot = alloc(exports, 8)
    const styleSlot = alloc(exports, 16)
    try {
      for (;;) {
        const index = next()
        if (index === null) break
        const cells = createRowCells(exports, iterator)
        try {
          const out: EngineCell[] = []
          while (rowCellsNext(exports, cells.handle)) {
            cellRaw(exports, cells.handle, cellSlot)
            cellStyle(exports, cells.handle, styleSlot)
            // ⚠️ D25：复用 cellSlot 作为码位 / 宽度的 out 槽位（cellRaw 的原始值
            //   已经读进 raw，之后不再需要）→ 每格 0 次 WASM 分配。
            const raw = memoryView(exports).getBigUint64(cellSlot, true)
            const codepoint = cellCodepointInto(exports, raw, cellSlot)
            const wide = cellWideInto(exports, raw, cellSlot)
            out.push({
              codepoint,
              wide,
              style: parseStyle(exports, styleSlot),
            })
          }
          // ⚠️ 行内选区（M5 S5.2）：与当前选区相交的行才有 → 不相交是 `undefined`
          const selection = rowSelection(exports, iterator)
          rows.push(selection ? { index, cells: out, selection } : { index, cells: out })
        } finally {
          freeRowCells(exports, cells.handle, cells.slot)
        }
      }
    } finally {
      free(exports, cellSlot)
      free(exports, styleSlot)
    }
    return rows
  }

  return {
    get handle(): number {
      return terminal.handle
    },

    get cols(): number {
      return currentCols
    },
    get rows(): number {
      return currentRows
    },

    write(data: Uint8Array): void {
      assertAlive()
      // 行结束符规范化（D-R3）：裸 \n → \r\n —— 引擎按标准 VT 语义只换行不回车，
      // 而 v1 的 xterm.js 开了 convertEol:true（换行时列归零）。引擎不支持 LNM，
      // 只能在客户端补。详见 src/terminal/core/lineEndings.ts。
      writeVt(exports, terminal.handle, normalizeLineEndingBytes(data))
    },

    writeText(text: string): void {
      assertAlive()
      writeVt(exports, terminal.handle, encodeUtf8(normalizeLineEndings(text)))
    },

    resize(nextCols: number, nextRows: number): void {
      assertAlive()
      resizeTerminal(exports, terminal.handle, nextCols, nextRows)
      currentCols = nextCols
      currentRows = nextRows
    },

    scrollViewport(behavior: ScrollViewportBehavior): void {
      assertAlive()
      scrollViewport(exports, terminal.handle, behavior)
    },

    viewportInfo(): EngineViewportInfo {
      assertAlive()
      return readScrollbar(exports, terminal.handle)
    },

    readActiveCursorRow(): number {
      assertAlive()
      return readActiveCursorRowRaw(exports, terminal.handle)
    },

    readRows(): EngineRow[] {
      assertAlive()
      updateRenderState(exports, renderState.handle, terminal.handle)
      // 光标状态与行来自**同一份**快照（D-R11 的「画光标」分支的输入）
      cursorState = readCursor(exports, renderState.handle)

      const iterator = createRowIterator(exports, renderState.handle)
      // 行号取**视口行号**（overscan 行会是负数；无 overscan 时与位置相同）
      const viewportYSlot = alloc(exports, 4)
      try {
        return collectRows(iterator.handle, () => {
          if (!rowIteratorNext(exports, iterator.handle)) return null
          return rowViewportYInto(exports, iterator.handle, viewportYSlot)
        })
      } finally {
        free(exports, viewportYSlot)
        freeRowIterator(exports, iterator.handle, iterator.slot)
      }
    },

    readDirtyRows(): EngineRow[] {
      assertAlive()
      updateRenderState(exports, renderState.handle, terminal.handle)
      // 光标状态与行来自**同一份**快照（D-R11 的「画光标」分支的输入）
      cursorState = readCursor(exports, renderState.handle)

      const iterator = createRowIterator(exports, renderState.handle)
      // `next_dirty` 的 out_y 是 uint16_t → 2 字节；真实行号另取 VIEWPORT_Y
      const ySlot = alloc(exports, 2)
      const viewportYSlot = alloc(exports, 4)
      try {
        return collectRows(iterator.handle, () => {
          if (!rowIteratorNextDirty(exports, iterator.handle, ySlot)) return null
          return rowViewportYInto(exports, iterator.handle, viewportYSlot)
        })
      } finally {
        free(exports, ySlot)
        free(exports, viewportYSlot)
        freeRowIterator(exports, iterator.handle, iterator.slot)
      }
    },

    readCursor(): EngineCursorState | null {
      assertAlive()
      return cursorState
    },

    cleanRenderState(): void {
      assertAlive()
      cleanRenderStateRaw(exports, renderState.handle)
    },

    dispose(): void {
      if (disposed) return
      disposed = true
      freeRenderState(exports, renderState.handle, renderState.slot)
      freeTerminal(exports, terminal.handle, terminal.slot)
    },
  }
}

export type { RenderStateHandle, TerminalHandle }
export { getRenderStateSize }
