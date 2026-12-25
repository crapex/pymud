// 选区与手势状态机的 ABI 绑定（selection.h / grid_ref.h / point.h）。
//
// 本模块只做「字节 ↔ 结构体」的搬运，**不含任何选区语义**（语义在
// `core/selection.ts` 的控制器里）。
//
// ⚠️ **三条实测出来的 ABI 事实**（真 WASM 探针，2026-12-23）：
//
//   ① **`GhosttyGridRef.x / y` 不是屏幕坐标** —— 官方头文件写明：
//      > In particular, `x` and `y` are not screen coordinates. To get the
//      > cell's position on the screen, call
//      > ghostty_terminal_point_from_grid_ref().
//      → 要屏幕坐标必须**转**回来（{@link pointFromGridRef}）。
//
//   ② **`ghostty_terminal_point_from_grid_ref` 的参数顺序是
//      `(terminal, ref, tag, out)`** —— tag 在**第三个**参数（不是第二个）。
//
//   ③ **`GhosttySelection` 的两端都是「未跟踪」的快照** —— 只在下次
//      终端变更（写 / resize / reset）之前有效。
//
//   ④ **官方头文件说「传 NULL 可以清除选项」，但那只对**指针型**选项成立** ——
////      实测给 `TIME_NS` 传 NULL 会返回 `GHOSTTY_INVALID_VALUE`（-2）。
//      → 标量型选项（`TIME_NS` / `REPEAT_*`）要么每次重设，要么别设。

import type { GhosttyExports } from '../wasm.ts'
import { alloc, free, memoryView } from '../wasm.ts'
import { getEnumValue, getFieldLayout, getType } from '../abi.ts'
import { readScrollbar, type TerminalHandle } from './terminal.ts'

/** 引擎结果码（头文件 `GHOSTTY_RESULT`）。 */
export const RESULT_SUCCESS = 0
/** `GHOSTTY_INVALID_VALUE` —— 参数非法 / 结构体的 `size` 没写。 */
export const RESULT_INVALID_VALUE = -2
/** `GHOSTTY_NO_VALUE` —— 「当前没有值」（如该行不与选区相交）。 */
export const RESULT_NO_VALUE = -4

/** 网格坐标（列 / 行，0 起）。 */
export interface GridPoint {
  x: number
  y: number
}

/** 一个 grid ref 的**原始字段**（页内坐标，不是屏幕坐标）。 */
export interface RawGridRef {
  /** 内部存储页指针（0 = 无效）。 */
  node: number
  /** 页内列号。 */
  x: number
  /** 页内行号。 */
  y: number
}

/** 选区快照（两端**含**）。 */
export interface SelectionSnapshot {
  /** 起点（**页内**坐标 —— 要屏幕坐标得转）。 */
  start: RawGridRef
  /** 终点（**页内**坐标 —— 要屏幕坐标得转）。 */
  end: RawGridRef
  /** 是否矩形选区。 */
  rectangle: boolean
}

/** 手势需要的表面几何（头文件 `GhosttySelectionGestureGeometry`）。 */
export interface GestureGeometry {
  /** 网格列数（必须非零）。 */
  columns: number
  /** 单格宽（表面像素，必须非零）。 */
  cellWidth: number
  /** 网格左侧留白（表面像素）。 */
  paddingLeft: number
  /** 表面高（像素，必须非零）。 */
  screenHeight: number
}

/** 结构体大小（wasm32；取自 ABI 清单 —— 清单是权威，§4.3）。 */
function structSize(typeName: string): number {
  const size = getType(typeName).size
  if (size === undefined) throw new Error(`ABI 清单里没有类型 ${typeName} 的 size`)
  return size
}

/** 某结构体里一个字段的偏移。 */
function fieldOffset(typeName: string, fieldName: string): number {
  return getFieldLayout(typeName, fieldName).offset
}

/**
 * 写一个 `GhosttyPoint`。
 *
 * 布局（ABI 清单）：`tag@0(u32)` · `value@8`（联合体，各 arm 同偏移），
 * `value.coordinate` = `x@0(u16)` / `y@4(u32)`。
 */
export function writePoint(
  exports: GhosttyExports,
  ptr: number,
  tag: number,
  x: number,
  y: number,
): void {
  const view = memoryView(exports)
  view.setUint32(ptr + fieldOffset('GhosttyPoint', 'tag'), tag, true)
  const valueBase = ptr + fieldOffset('GhosttyPoint', 'value')
  const coord = getType('GhosttyPointCoordinate')
  const xOffset = coord.fields?.['x']?.offset
  const yOffset = coord.fields?.['y']?.offset
  if (xOffset === undefined || yOffset === undefined) {
    throw new Error('ABI 清单里 GhosttyPointCoordinate 缺 x / y 字段')
  }
  view.setUint16(valueBase + xOffset, x, true)
  view.setUint32(valueBase + yOffset, y, true)
}

/** 读一个 `GhosttyGridRef` 的原始字段。 */
export function readGridRef(exports: GhosttyExports, ptr: number): RawGridRef {
  const view = memoryView(exports)
  return {
    node: view.getUint32(ptr + fieldOffset('GhosttyGridRef', 'node'), true),
    x: view.getUint16(ptr + fieldOffset('GhosttyGridRef', 'x'), true),
    y: view.getUint16(ptr + fieldOffset('GhosttyGridRef', 'y'), true),
  }
}

/** 读一个 `GhosttySelection`（**两端是页内坐标**）。 */
export function readSelectionStruct(exports: GhosttyExports, ptr: number): SelectionSnapshot {
  const view = memoryView(exports)
  const startBase = ptr + fieldOffset('GhosttySelection', 'start')
  const endBase = ptr + fieldOffset('GhosttySelection', 'end')
  return {
    start: readGridRef(exports, startBase),
    end: readGridRef(exports, endBase),
    rectangle: view.getUint8(ptr + fieldOffset('GhosttySelection', 'rectangle')) === 1,
  }
}

/** 写一个 `GhosttySelectionGestureGeometry`。 */
export function writeGeometry(
  exports: GhosttyExports,
  ptr: number,
  geometry: GestureGeometry,
): void {
  const view = memoryView(exports)
  view.setUint32(ptr + fieldOffset('GhosttySelectionGestureGeometry', 'columns'), geometry.columns, true)
  view.setUint32(
    ptr + fieldOffset('GhosttySelectionGestureGeometry', 'cell_width'),
    geometry.cellWidth,
    true,
  )
  view.setUint32(
    ptr + fieldOffset('GhosttySelectionGestureGeometry', 'padding_left'),
    geometry.paddingLeft,
    true,
  )
  view.setUint32(
    ptr + fieldOffset('GhosttySelectionGestureGeometry', 'screen_height'),
    geometry.screenHeight,
    true,
  )
}

/**
 * 取某个格子对应的 grid ref（**未跟踪**快照）。
 *
 * ⚠️ 坐标空间由 `tag` 决定：
 *   · `ACTIVE` —— **活动区**（光标能去的那块屏幕）；
 *   · `VIEWPORT` —— 当前可见视口（滚动后与活动区**不是**同一块）。
 *
 * @returns 引擎内存里的指针（调用方负责 `free`）
 */
export function gridRefAt(
  exports: GhosttyExports,
  terminal: TerminalHandle,
  x: number,
  y: number,
  tag: number,
): number {
  const point = alloc(exports, structSize('GhosttyPoint'))
  const ref = alloc(exports, structSize('GhosttyGridRef'))
  try {
    let actualTag = tag
    let actualY = y
    // 视口上方 overscan 行（y < 0）：VIEWPORT 坐标不接受负数（y 是 u32）→
    // 换算成 SCREEN 绝对行（offset + y，与滚动条同一空间）。
    if (y < 0 && tag === getEnumValue('GhosttyPointTag', 'VIEWPORT')) {
      const info = readScrollbar(exports, terminal)
      const row = info.offset + y
      if (row < 0) throw new Error(`取 grid ref 失败：视口上方没有第 ${y} 行`)
      actualTag = getEnumValue('GhosttyPointTag', 'SCREEN')
      actualY = row
    }
    writePoint(exports, point, actualTag, x, actualY)
    const status = (exports.ghostty_terminal_grid_ref as (
      t: number,
      p: number,
      out: number,
    ) => number)(terminal, point, ref)
    if (status !== RESULT_SUCCESS) {
      free(exports, ref)
      throw new Error(`取 grid ref 失败：GhosttyResult=${status}`)
    }
    return ref
  } finally {
    free(exports, point)
  }
}

/**
 * grid ref → 屏幕坐标。
 *
 * ⚠️ **grid ref 的 x/y 不是屏幕坐标**（见本文件顶部事实 ①）→ 必须转。
 *
 * @returns 坐标；ref 不在目标坐标系里时返回 `null`
 */
export function pointFromGridRef(
  exports: GhosttyExports,
  terminal: TerminalHandle,
  refPtr: number,
  tag: number,
): GridPoint | null {
  const out = alloc(exports, structSize('GhosttyPointCoordinate'))
  try {
    const status = (exports.ghostty_terminal_point_from_grid_ref as (
      t: number,
      r: number,
      tg: number,
      o: number,
    ) => number)(terminal, refPtr, tag, out)
    if (status !== RESULT_NO_VALUE) {
      if (status !== RESULT_SUCCESS) {
        throw new Error(`grid ref 转坐标失败：GhosttyResult=${status}`)
      }
    } else {
      return null
    }
    const view = memoryView(exports)
    const coord = getType('GhosttyPointCoordinate')
    const xOffset = coord.fields?.['x']?.offset
    const yOffset = coord.fields?.['y']?.offset
    if (xOffset === undefined || yOffset === undefined) {
      throw new Error('ABI 清单里 GhosttyPointCoordinate 缺 x / y 字段')
    }
    return {
      x: view.getUint16(out + xOffset, true),
      y: view.getUint32(out + yOffset, true),
    }
  } finally {
    free(exports, out)
  }
}

/**
 * grid ref → **视口坐标**（支持视口上方的 overscan 行 → y 为负）。
 *
 * 先按 VIEWPORT 转；视口外的行返回 `null`，再按 SCREEN 转并减去滚动条
 * 偏移换算回视口相对行号（如 overscan 行得到 `y = -1`）。
 */
export function viewportPointFromGridRef(
  exports: GhosttyExports,
  terminal: TerminalHandle,
  refPtr: number,
): GridPoint | null {
  const viewportTag = getEnumValue('GhosttyPointTag', 'VIEWPORT')
  const point = pointFromGridRef(exports, terminal, refPtr, viewportTag)
  if (point) return point
  const screen = pointFromGridRef(
    exports,
    terminal,
    refPtr,
    getEnumValue('GhosttyPointTag', 'SCREEN'),
  )
  if (!screen) return null
  const info = readScrollbar(exports, terminal)
  return { x: screen.x, y: screen.y - info.offset }
}

/** 创建一个选区手势。 */
export function newGesture(exports: GhosttyExports): number {
  const slot = alloc(exports, 4)
  try {
    const status = (exports.ghostty_selection_gesture_new as (
      a: number,
      out: number,
    ) => number)(0, slot)
    if (status !== RESULT_SUCCESS) {
      throw new Error(`创建选区手势失败：GhosttyResult=${status}`)
    }
    return memoryView(exports).getUint32(slot, true)
  } finally {
    free(exports, slot)
  }
}

/** 释放选区手势（连同它持有的跟踪引用）。 */
export function freeGesture(
  exports: GhosttyExports,
  gesture: number,
  terminal: TerminalHandle,
): void {
  ;(exports.ghostty_selection_gesture_free as (g: number, t: number) => void)(gesture, terminal)
}

/** 重置手势状态（取消当前点击序列）。 */
export function resetGesture(
  exports: GhosttyExports,
  gesture: number,
  terminal: TerminalHandle,
): void {
  ;(exports.ghostty_selection_gesture_reset as (g: number, t: number) => void)(gesture, terminal)
}

/** 创建一个**可复用**的手势事件（类型固定）。 */
export function newGestureEvent(exports: GhosttyExports, type: number): number {
  const slot = alloc(exports, 4)
  try {
    const status = (exports.ghostty_selection_gesture_event_new as (
      a: number,
      out: number,
      t: number,
    ) => number)(0, slot, type)
    if (status !== RESULT_SUCCESS) {
      throw new Error(`创建手势事件失败：GhosttyResult=${status}`)
    }
    return memoryView(exports).getUint32(slot, true)
  } finally {
    free(exports, slot)
  }
}

/** 释放手势事件。 */
export function freeGestureEvent(exports: GhosttyExports, event: number): void {
  ;(exports.ghostty_selection_gesture_event_free as (e: number) => void)(event)
}

/**
 * 给手势事件设一个选项。
 *
 * @param value 指向选项值的指针（`NULL` = 清除该选项）
 */
export function setGestureEventOption(
  exports: GhosttyExports,
  event: number,
  option: number,
  value: number,
): void {
  const status = (exports.ghostty_selection_gesture_event_set as (
    e: number,
    o: number,
    v: number,
  ) => number)(event, option, value)
  if (status !== RESULT_SUCCESS) {
    throw new Error(`设置手势事件选项失败：GhosttyResult=${status}`)
  }
}

/**
 * 触发一次手势事件。
 *
 * @param out 选区输出缓冲（`GhosttySelection`，20 字节）；不需要结果时可传 0
 * @returns `GHOSTTY_SUCCESS` / `GHOSTTY_NO_VALUE`（这次事件不产生选区）
 */
export function applyGestureEvent(
  exports: GhosttyExports,
  gesture: number,
  terminal: TerminalHandle,
  event: number,
  out: number,
): number {
  return (exports.ghostty_selection_gesture_event as (
    g: number,
    t: number,
    e: number,
    o: number,
  ) => number)(gesture, terminal, event, out)
}

/** 读手势的 u8 数据（`CLICK_COUNT` / `DRAGGED`）。 */
export function getGestureU8(
  exports: GhosttyExports,
  gesture: number,
  terminal: TerminalHandle,
  data: number,
): number | null {
  const slot = alloc(exports, 1)
  try {
    const status = (exports.ghostty_selection_gesture_get as (
      g: number,
      t: number,
      d: number,
      v: number,
    ) => number)(gesture, terminal, data, slot)
    if (status === RESULT_NO_VALUE) return null
    if (status !== RESULT_SUCCESS) {
      throw new Error(`读手势数据失败：GhosttyResult=${status}`)
    }
    return memoryView(exports).getUint8(slot)
  } finally {
    free(exports, slot)
  }
}

/** 读手势的 u32 数据（`AUTOSCROLL` / `BEHAVIOR`）。 */
export function getGestureU32(
  exports: GhosttyExports,
  gesture: number,
  terminal: TerminalHandle,
  data: number,
): number | null {
  const slot = alloc(exports, 4)
  try {
    const status = (exports.ghostty_selection_gesture_get as (
      g: number,
      t: number,
      d: number,
      v: number,
    ) => number)(gesture, terminal, data, slot)
    if (status === RESULT_NO_VALUE) return null
    if (status !== RESULT_SUCCESS) {
      throw new Error(`读手势数据失败：GhosttyResult=${status}`)
    }
    return memoryView(exports).getUint32(slot, true)
  } finally {
    free(exports, slot)
  }
}

/**
 * 把选区**装进终端**（让它成为终端当前的活动选区）。
 *
 * @param selection 指向 `GhosttySelection` 的指针；**传 0 = 清除选区**
 *   （官方头文件：「Passing NULL clears the active screen selection」）
 */
export function setTerminalSelection(
  exports: GhosttyExports,
  terminal: TerminalHandle,
  selection: number,
): void {
  const status = (exports.ghostty_terminal_set as (
    t: number,
    o: number,
    v: number,
  ) => number)(terminal, getEnumValue('GhosttyTerminalOption', 'SELECTION'), selection)
  if (status !== RESULT_SUCCESS) {
    throw new Error(`装载选区失败：GhosttyResult=${status}`)
  }
}

/**
 * 读终端当前的选区。
 *
 * @param out 选区输出缓冲（`GhosttySelection`，20 字节）
 * @returns `GHOSTTY_NO_VALUE` = 当前没有选区
 */
export function getTerminalSelection(
  exports: GhosttyExports,
  terminal: TerminalHandle,
  out: number,
): number {
  return (exports.ghostty_terminal_get as (
    t: number,
    d: number,
    o: number,
  ) => number)(terminal, getEnumValue('GhosttyTerminalData', 'SELECTION'), out)
}

/** 常用枚举的快捷读取（省得到处写 `getEnumValue`）。 */
export const SelectionEnums = {
  /** 事件类型（PRESS / RELEASE / DRAG / AUTOSCROLL_TICK / DEEP_PRESS）。 */
  eventType: (suffix: string): number =>
    getEnumValue('GhosttySelectionGestureEventType', suffix),
  /** 事件选项（REF / GEOMETRY / TIME_NS / …）。 */
  eventOption: (suffix: string): number =>
    getEnumValue('GhosttySelectionGestureEventOption', suffix),
  /** 手势数据（CLICK_COUNT / DRAGGED / ANCHOR / …）。 */
  gestureData: (suffix: string): number =>
    getEnumValue('GhosttySelectionGestureData', suffix),
  /** 手势行为（CELL / WORD / LINE / OUTPUT）。 */
  behavior: (suffix: string): number =>
    getEnumValue('GhosttySelectionGestureBehavior', suffix),
  /** 坐标系（ACTIVE / VIEWPORT / SCREEN / HISTORY）。 */
  pointTag: (suffix: string): number => getEnumValue('GhosttyPointTag', suffix),
} as const
