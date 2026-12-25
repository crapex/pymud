// 鼠标 / 触摸拖选的交互层（M5 S5.2-b）。
//
// **只管手势的时序**，不管「像素 → 格」的换算 —— 换算要靠画布与视口矩形
// 的位置，那是**调用方**才知道的事（内核层不碰 DOM）。
//
// ⚠️ **「变过了」信号的用途**：拖动时**每次**指针移动都可能有选区变化 →
//   组件据此决定要不要排一帧（没变就不排）。另外，宿主在读行前会**消费**
//   这个信号并强制整屏重画 —— 理由与代价见 `view/mount.ts` 的同名注释
//   （实测：引擎在装 / 清选区时会把全屏标脏；前端仍主动整屏重画是保险）。

import type { SelectionController, TerminalSelection } from '../core/selection.ts'

/** 网格里的一格。 */
export interface GridCell {
  /** 列号（0 起）。 */
  col: number
  /**
   * 行号（0 起）。
   *
   * ⚠️ 必须是**引擎的视口行号**（`GhosttyPointTag.VIEWPORT`，D19）——
   *   滚动后仍对应当前可见视口的那一行。
   */
  row: number
}

/** 指针按下的额外开关。 */
export interface PointerDownOptions {
  /**
   * **不要清掉已有的选区**。
   *
   * ⚠️ 用来实现「**点击链接不改变选区**」（M5 S5.5）：点链接时既不该把旧
   *   选区清掉，也不该新建选区 —— 但**锚点照样要建立**（长按选词 / 拖动
   *   选区都要用它）。
   */
  keepSelection?: boolean
}

/** 拖选交互。 */
export interface SelectionInteraction {
  /**
   * 指针按下。
   *
   * @param cell  按下的格；`null` = 没落在网格里（本次手势作废）
   * @param timeNs 单调时钟的纳秒时间戳（连击判定用）
   * @param options 额外开关
   */
  pointerDown(cell: GridCell | null, timeNs: number, options?: PointerDownOptions): void
  /**
   * 指针移动（**只在拖动中**才有效）。
   *
   * @param cell  指针所在格；`null` = 出了网格（忽略）
   */
  pointerMove(cell: GridCell | null): void
  /**
   * 指针松开。
   *
   * @param cell  松开处的格；`null` = 出了网格（只结束手势，不动选区）
   */
  pointerUp(cell: GridCell | null): void
  /**
   * 触摸**长按**（`DEEP_PRESS`）—— 选出锚点所在的**词**。
   *
   * ⚠️ 只能在上一次 `pointerDown` 之后、手势还没结束前调用（DEEP_PRESS 用
   *   手势的锚点）。
   */
  deepPress(): void
  /** 开始拖拽**把手**（选区两端的把手）。 */
  beginHandleDrag(which: 'start' | 'end'): void
  /**
   * 拖拽把手到某格。
   *
   * @param cell 把手落到的格
   */
  moveHandle(cell: GridCell | null): void
  /** 结束拖拽把手。 */
  endHandleDrag(): void
  /** 当前正在拖**哪个**把手（`null` = 没在拖）。 */
  draggingHandle(): 'start' | 'end' | null
  /** 选区自上次 {@link consumeChange} 以来是否变过。 */
  changed(): boolean
  /** 消费「变过了」的信号（宿主在重画**之前**调）。 */
  consumeChange(): void
  /**
   * 直接设置选区范围（跨屏选区拼装下屏部分用；从 start 格到 end 格）。
   * 不改变拖选手势状态。
   */
  setRange(start: GridCell, end: GridCell): void
  /** 当前选区（`null` = 没有）。 */
  current(): TerminalSelection | null
  /** 是否正在拖选。 */
  dragging(): boolean
  /** 清掉选区（并标记「变过了」）。 */
  clear(): void
  /** 释放资源。 */
  dispose(): void
}

/** 两个选区是否等价（用来判断「有没有变」）。 */
function sameSelection(a: TerminalSelection | null, b: TerminalSelection | null): boolean {
  if (a === null || b === null) return a === b
  return (
    a.start.x === b.start.x &&
    a.start.y === b.start.y &&
    a.end.x === b.end.x &&
    a.end.y === b.end.y &&
    a.rectangle === b.rectangle
  )
}

/**
 * 造一个拖选交互。
 *
 * @param controller 选区控制器（引擎侧的封装）
 */
export function createSelectionInteraction(
  controller: SelectionController,
): SelectionInteraction {
  let dragging = false
  let dirty = false
  /** 上一帧的选区（用来判断「有没有变」）。 */
  let last: TerminalSelection | null = null
  /** 正在拖的把手（`null` = 没在拖）。 */
  let handle: 'start' | 'end' | null = null

  /**
   * 记下新的选区；变了才标脏（省掉无谓的重画）。
   *
   * ⚠️ `before` 必须是**变化前**的真实状态 —— 不能拿 `last` 顶替：
   *   `last` 初值是 `null`（= 没选区），而引擎里可能**本来就有**选区
   *   → 「从有选区清成没选区」会被判成「没变」→ 旧高亮留在画布上。
   */
  const markChanged = (
    before: TerminalSelection | null,
    next: TerminalSelection | null,
  ): void => {
    if (sameSelection(before, next)) return
    last = next
    dirty = true
  }

  return {
    pointerDown(cell: GridCell | null, timeNs: number, options?: PointerDownOptions): void {
      if (!cell) {
        dragging = false
        return
      }
      dragging = true
      // 先对齐「变化前」的状态（交互层可能被外部改过选区）。
      const before = controller.current()
      last = before
      const selection = controller.press(cell.col, cell.row, timeNs)
      if (selection) {
        // 双击 / 三击（引擎的连击行为）→ 直接用引擎给的选区。
        markChanged(before, selection)
        return
      }
      // ⚠️ **点了链接时不清旧选区**（`keepSelection`）—— 「点击不改变选区」。
      if (options?.keepSelection) return
      // ⚠️ **单击不产生选区**（引擎事实 ①）→ 旧的选区留着会让人以为
      //   「这里还选着」→ 按 xterm.js 的口径，单击（且不是连击）**清掉**它。
      //   连击（clickCount ≥ 2）时不清 —— 引擎会给出词 / 行选区。
      if ((controller.clickCount() ?? 0) <= 1 && before !== null) {
        controller.clear()
        markChanged(before, null)
      }
    },

    pointerMove(cell: GridCell | null): void {
      if (!dragging || !cell) return
      markChanged(last, controller.drag(cell.col, cell.row))
    },

    pointerUp(cell: GridCell | null): void {
      if (!dragging) return
      dragging = false
      if (!cell) return
      // RELEASE 不产生选区（引擎只更新手势状态）→ 选区保持拖动时的样子。
      controller.release(cell.col, cell.row)
    },

    changed(): boolean {
      return dirty
    },

    deepPress(): void {
      const before = controller.current()
      last = before
      const selection = controller.deepPress()
      if (!selection) return
      markChanged(before, selection)
    },

    beginHandleDrag(which: 'start' | 'end'): void {
      handle = which
      // 拖把手时**不**走指针手势（否则会跟引擎的锚点打架）。
      dragging = false
    },

    moveHandle(cell: GridCell | null): void {
      if (!handle || !cell) return
      const before = controller.current()
      const selection = controller.setEndpoint(handle, cell.col, cell.row)
      if (!selection) return
      markChanged(before, selection)
    },

    endHandleDrag(): void {
      handle = null
    },

    draggingHandle(): 'start' | 'end' | null {
      return handle
    },

    consumeChange(): void {
      dirty = false
    },

    setRange(start: GridCell, end: GridCell): void {
      if (!start || !end) return
      const before = controller.current()
      const selection = controller.setRange(start.col, start.row, end.col, end.row)
      if (!selection) return
      markChanged(before, selection)
    },

    current(): TerminalSelection | null {
      return controller.current()
    },

    dragging(): boolean {
      return dragging
    },

    clear(): void {
      const before = controller.current()
      controller.clear()
      markChanged(before, null)
    },

    dispose(): void {
      dragging = false
      dirty = false
      last = null
      controller.dispose()
    },
  }
}
