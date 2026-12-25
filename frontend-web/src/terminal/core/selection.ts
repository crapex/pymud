// 选区控制器（M5 S5.2）—— 把引擎的**手势状态机**包成前端能直接用的接口。
//
// **引擎的权威语义**（真 WASM 实测，2026-12-23；写在这里当依据）：
//
//   ① **PRESS（单击）不产生选区** → `GHOSTTY_NO_VALUE`（-4）
//      —— 但**它建立了锚点**（anchor），后续的 DRAG 靠它定起点；
//   ② **DRAG 必须接在 PRESS 之后** —— 没有 PRESS 直接 DRAG 也是
//      `GHOSTTY_NO_VALUE`（-4）；
//   ③ **DRAG 必须同时设 `REF` 与 `GEOMETRY`** —— 缺 `GEOMETRY` 返回
//      `GHOSTTY_INVALID_VALUE`（-2）—— 官方头文件写明「Required for DRAG」；
//   ④ **手势只返回选区「快照」**，**不会**自动装进终端 → 要让终端「有选区」，
//      必须自己 `ghostty_terminal_set(OPT_SELECTION, …)`；
//   ⑤ **grid ref 的 x/y 不是屏幕坐标**（是页内坐标）→ 要屏幕坐标得用
//      `ghostty_terminal_point_from_grid_ref()` 转回来；
//   ⑥ **拖动的终点格 = 指针格的左边一格**（y 不减）—— 实测：按 (2,1) 拖到
//      (10,3) → 引擎给的 `end` 是 **(9,3)**（同一条实测口径，见测试）。
//
// **坐标空间**：本控制器全程用**视口坐标**（`GhosttyPointTag.VIEWPORT`）——
// 当前可见视口（滚动后随视口变化）。
// 理由（真 WASM 实测，2026-12-24 / D19）：`ACTIVE` 坐标在视口滚动到历史后
// 无法表达可见的历史格（`point_from_grid_ref` 返回 NO_VALUE），而 `VIEWPORT`
// 坐标在滚动后仍能建立选区，且渲染态会在当前可见行上给出高亮范围；
// 视口贴底时「活动区 == 视口」，二者重合。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

import type { GhosttyExports } from './wasm.ts'
import { alloc, free, memoryView } from './wasm.ts'
import {
  applyGestureEvent,
  freeGesture,
  freeGestureEvent,
  getGestureU8,
  getTerminalSelection,
  gridRefAt,
  newGesture,
  newGestureEvent,
  readSelectionStruct,
  resetGesture,
  setGestureEventOption,
  setTerminalSelection,
  viewportPointFromGridRef,
  writeGeometry,
  type GestureGeometry,
  type GridPoint,
  type SelectionSnapshot,
  SelectionEnums,
  RESULT_NO_VALUE,
  RESULT_SUCCESS,
} from './bindings/selection.ts'
import { getFieldLayout, getType } from './abi.ts'

/** 选区（两端**含**；视口坐标）。 */
export interface TerminalSelection {
  /** 起点。 */
  start: GridPoint
  /** 终点。 */
  end: GridPoint
  /** 是否矩形选区。 */
  rectangle: boolean
}

/** 选区控制器。 */
export interface SelectionController {
  /**
   * 按下（单击）—— **不产生选区**（返回 `null`），但建立锚点。
   *
   * @param timeNs 单调时钟的纳秒时间戳（**必填**）—— 引擎靠它做**连击**判定
   *   （双击选词 / 三击选行 —— 官方头文件：「If unset, press treats the event
   *   as untimed and only single-click behavior is available」）。
   *   ⚠️ 必填还有一个实现上的理由：手势事件对象是**可复用**的 → 不每次重设
   *   `TIME_NS` 就会沿用上一次的旧值（且引擎不接受传 NULL 来清除它）。
   */
  press(x: number, y: number, timeNs: number): TerminalSelection | null
  /** 拖动 —— 产生选区并**装进终端**。 */
  drag(x: number, y: number): TerminalSelection | null
  /** 松开 —— 不产生选区（引擎只更新手势状态）。 */
  release(x: number, y: number): TerminalSelection | null
  /**
   * 触摸**长按**（`DEEP_PRESS`）—— 选出锚点所在的**词**。
   *
   * ⚠️ **`REF` 根本设不上去**（官方头文件：「only `WORD_BOUNDARY_CODEPOINTS`
   *   is valid」）—— 实测：`set_option(REF)` 这**一步**就返回
   *   `GHOSTTY_INVALID_VALUE`（-2）→ 事件上不会有 `REF`；`DEEP_PRESS` 只能
   *   **按手势的锚点**（上一次 PRESS 建立的）选词 ✓。
   *
   * ⚠️ **`WORD_BOUNDARY_CODEPOINTS` 也不能设**（虽然它被允许）—— 实测：
   *   一设上，词边界就把**分隔符包进来**（`hello world` 会整段被选中，
   *   0–6 各种取值结果都一样）→ 长按选词只要**词**，不要**词组** → 不设。
   *
   * @returns 词选区；没有锚点 / 锚点处没有词时返回 `null`
   */
  deepPress(): TerminalSelection | null
  /**
   * 把选区的**某个端点**挪到指定的格（拖拽把手用）。
   *
   * 引擎只有**方向性**的调整（`ghostty_terminal_selection_adjust`：左 / 右 /
   * 上 / 下 / 行首 / 行尾 …），**没有**「把端点设到任意格」的接口 → 这里
   * 自己重建一个 `GhosttySelection`：读出当前选区的两个 grid ref，把要挪的
   * 那一个换成新格子的 ref，再装回终端。
   *
   * @param which 挪哪个端点（`start` / `end`）
   * @returns 新的选区；当前没有选区 / 重建失败时返回 `null`
   */
  setEndpoint(which: 'start' | 'end', x: number, y: number): TerminalSelection | null
  /**
   * 直接把选区设为 `(startX,startY)`（start 端点）到 `(endX,endY)`（end 端点）
   * （跨屏选区拼装下屏部分用；坐标为视口坐标）。
   */
  setRange(startX: number, startY: number, endX: number, endY: number): TerminalSelection | null
  /** 终端**当前**的选区（`null` = 没有）。 */
  current(): TerminalSelection | null
  /** 当前连击次数（1 = 单击；没按过 = 0）。 */
  clickCount(): number
  /** 清掉选区。 */
  clear(): void
  /** 更新表面几何（换字号 / 改布局后必须调，否则 DRAG 的落点会偏）。 */
  setGeometry(geometry: GestureGeometry): void
  /** 释放资源。 */
  dispose(): void
}

/** 结构体大小（wasm32；取自 ABI 清单 —— 清单是权威，§4.3）。 */
function structSize(typeName: string): number {
  const size = getType(typeName).size
  if (size === undefined) throw new Error(`ABI 清单里没有类型 ${typeName} 的 size`)
  return size
}

/**
 * 连击的最大间隔（纳秒）—— 双击 / 三击的判定阈值。
 *
 * 缺省 **500ms**：浏览器（Chrome / Firefox）与桌面终端的通用双击阈值。
 *
 * ⚠️ **这是连击的必需项**（真 WASM 实测）：不设 `REPEAT_INTERVAL_NS` 时，
 *   引擎把每次按下都当**独立**的单击 → `clickCount` 恒为 1 → 双击永远
 *   不触发（实测：只设 `TIME_NS` 时连按三次，`clickCount` 一直是 1）。
 */
export const DEFAULT_REPEAT_INTERVAL_NS = 500_000_000

/** 选区控制器的创建参数。 */
export interface SelectionControllerOptions {
  /** 手势需要的表面几何。 */
  geometry: GestureGeometry
  /**
   * 连击的最大间隔（纳秒）—— 双击选词 / 三击选行的判定阈值。
   * 缺省 {@link DEFAULT_REPEAT_INTERVAL_NS}（500ms）。
   */
  repeatIntervalNs?: number
}

/**
 * 造一个选区控制器。
 *
 * @param exports  引擎导出
 * @param terminal 终端句柄
 * @param options  几何 + 连击阈值
 */
export function createSelectionController(
  exports: GhosttyExports,
  terminal: number,
  options: SelectionControllerOptions,
): SelectionController {
  const { geometry } = options
  const repeatIntervalNs = options.repeatIntervalNs ?? DEFAULT_REPEAT_INTERVAL_NS
  const selectionSize = structSize('GhosttySelection')
  const geometrySize = structSize('GhosttySelectionGestureGeometry')

  const gesture = newGesture(exports)

  /** 可复用的事件句柄（按类型各一个 —— 事件类型是**创建时**定死的）。 */
  const events = new Map<number, number>()
  const eventOf = (type: number): number => {
    const existing = events.get(type)
    if (existing !== undefined) return existing
    const handle = newGestureEvent(exports, type)
    events.set(type, handle)
    return handle
  }

  /** 几何（DRAG 必填）。 */
  const geometryPtr = alloc(exports, geometrySize)
  writeGeometry(exports, geometryPtr, geometry)

  /** grid ref → 视口坐标（含视口上方 overscan 行的负行号）。 */
  const pointOfRef = (refPtr: number): GridPoint | null =>
    viewportPointFromGridRef(exports, terminal, refPtr)

  /** 读一个 `GhosttySelection` → 视口坐标。 */
  const toTerminalSelection = (ptr: number): TerminalSelection | null => {
    const raw: SelectionSnapshot = readSelectionStruct(exports, ptr)
    const start = pointOfRef(ptr + getFieldLayout('GhosttySelection', 'start').offset)
    const end = pointOfRef(ptr + getFieldLayout('GhosttySelection', 'end').offset)
    if (!start || !end) return null
    return { start, end, rectangle: raw.rectangle }
  }

  /** 把选区**装进终端**（手势只给快照 —— 引擎不会自动装）。 */
  const install = (selectionPtr: number): void => {
    setTerminalSelection(exports, terminal, selectionPtr)
  }

  /**
   * 触发一次手势事件。
   *
   * @param withRef 是否带上 `REF` 选项 —— 只有 `DEEP_PRESS` 不能带（实测：
   *   `set_option(REF)` 直接返回 -2）。
   *
   * @returns 选区（`null` = 这次事件不产生选区，如 PRESS / RELEASE）
   */
  const fire = (
    type: number,
    x: number,
    y: number,
    withGeometry: boolean,
    timeNs?: number,
    withRef = true,
  ): TerminalSelection | null => {
    const event = eventOf(type)
    const ref = withRef
      ? gridRefAt(exports, terminal, x, y, SelectionEnums.pointTag('VIEWPORT'))
      : 0
    const selectionPtr = alloc(exports, selectionSize)
    try {
      if (withRef) {
        setGestureEventOption(
          exports,
          event,
          SelectionEnums.eventOption('REF'),
          ref,
        )
      }
      if (withGeometry) {
        setGestureEventOption(
          exports,
          event,
          SelectionEnums.eventOption('GEOMETRY'),
          geometryPtr,
        )
      }
      // ⚠️ `TIME_NS` 只在 **PRESS** 事件上设，且**每次都设**（事件对象是可复用的
      //   → 不设就会沿用上一次的值）。`press()` 的时间戳是**必填**的 → 不会出现
      //   「沿用旧值」的情况。
      //   ⚠️ 官方头文件说「Passing NULL … clears the corresponding option」——
      //     但实测传 NULL 清 `TIME_NS` 会返回 `GHOSTTY_INVALID_VALUE`（-2）
      //     （那句只对**指针型**选项成立）。
      if (timeNs !== undefined) {
        const timeSlot = alloc(exports, 8)
        try {
          memoryView(exports).setBigUint64(timeSlot, BigInt(timeNs), true)
          setGestureEventOption(
            exports,
            event,
            SelectionEnums.eventOption('TIME_NS'),
            timeSlot,
          )
          // ⚠️ **连击的必需项**（实测）：不设它 → 引擎把每次按下都当独立单击
          //   → `clickCount` 恒为 1 → 双击选词 / 三击选行永远不触发。
          //
          //   ⚠️ **不设 `POSITION` / `REPEAT_DISTANCE`** —— 实测：设了位置之后，
          //   只要两次按下的位置不同（哪怕只差 1px），连击判定就**永远不成立**
          //   （距离阈值调到 1e9 也一样）→ 双击直接失效。引擎不靠位置判定：
          //   它选的是**当前按下那个格所在的词**（按在空白格上 → 没有词可选
          //   → NO_VALUE）。
          const intervalSlot = alloc(exports, 8)
          try {
            memoryView(exports).setBigUint64(intervalSlot, BigInt(repeatIntervalNs), true)
            setGestureEventOption(
              exports,
              event,
              SelectionEnums.eventOption('REPEAT_INTERVAL_NS'),
              intervalSlot,
            )
          } finally {
            free(exports, intervalSlot)
          }
        } finally {
          free(exports, timeSlot)
        }
      }
      const status = applyGestureEvent(exports, gesture, terminal, event, selectionPtr)
      if (status === RESULT_NO_VALUE) return null
      if (status !== RESULT_SUCCESS) {
        throw new Error(`手势事件失败：GhosttyResult=${status}`)
      }
      // ⚠️ **必须自己装进终端**（引擎只给快照 —— 事实 ④）
      install(selectionPtr)
      return toTerminalSelection(selectionPtr)
    } finally {
      free(exports, ref)
      free(exports, selectionPtr)
    }
  }

  return {
    press(x: number, y: number, timeNs: number): TerminalSelection | null {
      return fire(SelectionEnums.eventType('PRESS'), x, y, false, timeNs)
    },

    drag(x: number, y: number): TerminalSelection | null {
      return fire(SelectionEnums.eventType('DRAG'), x, y, true)
    },

    release(x: number, y: number): TerminalSelection | null {
      return fire(SelectionEnums.eventType('RELEASE'), x, y, false)
    },

    deepPress(): TerminalSelection | null {
      // ⚠️ **不带 REF**（实测：`set_option(REF)` 本身就返回 -2 —— 事件对象
      //   只接受 `WORD_BOUNDARY_CODEPOINTS`）→ `DEEP_PRESS` 按手势的**锚点**
      //   选词。
      // ⚠️ **不设 `WORD_BOUNDARY_CODEPOINTS`**（实测：设了会把分隔符包进来
      //   → "hello world" 整段被选中）。
      return fire(SelectionEnums.eventType('DEEP_PRESS'), 0, 0, false, undefined, false)
    },

    setEndpoint(which: 'start' | 'end', x: number, y: number): TerminalSelection | null {
      const ptr = alloc(exports, selectionSize)
      try {
        const status = getTerminalSelection(exports, terminal, ptr)
        if (status === RESULT_NO_VALUE) return null
        if (status !== RESULT_SUCCESS) {
          throw new Error(`读取选区失败：GhosttyResult=${status}`)
        }
        // ⚠️ 端点偏移取自 ABI 清单（不硬编码）。
        const offset = getFieldLayout('GhosttySelection', which).offset
        const newRef = gridRefAt(exports, terminal, x, y, SelectionEnums.pointTag('VIEWPORT'))
        try {
          const view = memoryView(exports)
          view.setUint32(ptr + offset, view.getUint32(newRef, true), true)
          view.setUint16(
            ptr + offset + getFieldLayout('GhosttyGridRef', 'x').offset,
            view.getUint16(newRef + getFieldLayout('GhosttyGridRef', 'x').offset, true),
            true,
          )
          view.setUint16(
            ptr + offset + getFieldLayout('GhosttyGridRef', 'y').offset,
            view.getUint16(newRef + getFieldLayout('GhosttyGridRef', 'y').offset, true),
            true,
          )
        } finally {
          free(exports, newRef)
        }
        install(ptr)
        return toTerminalSelection(ptr)
      } finally {
        free(exports, ptr)
      }
    },

    setRange(startX: number, startY: number, endX: number, endY: number): TerminalSelection | null {
      const ptr = alloc(exports, selectionSize)
      let startRef = 0
      let endRef = 0
      try {
        startRef = gridRefAt(exports, terminal, startX, startY, SelectionEnums.pointTag('VIEWPORT'))
        endRef = gridRefAt(exports, terminal, endX, endY, SelectionEnums.pointTag('VIEWPORT'))
        const view = memoryView(exports)
        const startOffset = getFieldLayout('GhosttySelection', 'start').offset
        const endOffset = getFieldLayout('GhosttySelection', 'end').offset
        const refX = getFieldLayout('GhosttyGridRef', 'x').offset
        const refY = getFieldLayout('GhosttyGridRef', 'y').offset
        const copyRef = (src: number, dstBase: number): void => {
          view.setUint32(ptr + dstBase, view.getUint32(src, true), true)
          view.setUint16(ptr + dstBase + refX, view.getUint16(src + refX, true), true)
          view.setUint16(ptr + dstBase + refY, view.getUint16(src + refY, true), true)
        }
        copyRef(startRef, startOffset)
        copyRef(endRef, endOffset)
        view.setUint8(
          ptr + getFieldLayout('GhosttySelection', 'rectangle').offset,
          0,
        )
        install(ptr)
        return toTerminalSelection(ptr)
      } finally {
        if (startRef) free(exports, startRef)
        if (endRef) free(exports, endRef)
        free(exports, ptr)
      }
    },

    current(): TerminalSelection | null {
      const ptr = alloc(exports, selectionSize)
      try {
        const status = getTerminalSelection(exports, terminal, ptr)
        if (status === RESULT_NO_VALUE) return null
        if (status !== RESULT_SUCCESS) {
          throw new Error(`读取选区失败：GhosttyResult=${status}`)
        }
        return toTerminalSelection(ptr)
      } finally {
        free(exports, ptr)
      }
    },

    clickCount(): number {
      return (
        getGestureU8(
          exports,
          gesture,
          terminal,
          SelectionEnums.gestureData('CLICK_COUNT'),
        ) ?? 0
      )
    },

    clear(): void {
      // ⚠️ 传 NULL = 清除选区（官方头文件：「Passing NULL clears the active
      //   screen selection」）—— 比塞一个「空选区」可靠。
      setTerminalSelection(exports, terminal, 0)
      resetGesture(exports, gesture, terminal)
    },

    setGeometry(next: GestureGeometry): void {
      writeGeometry(exports, geometryPtr, next)
    },

    dispose(): void {
      for (const handle of events.values()) {
        freeGestureEvent(exports, handle)
      }
      events.clear()
      freeGesture(exports, gesture, terminal)
      free(exports, geometryPtr)
    },
  }
}
