// formatter 的 ABI 绑定（formatter.h / allocator.h）。
//
// 本模块只做「字节 ↔ 结构体」的搬运，**不含任何复制语义**（语义在
// `core/formatter.ts`）。
//
// ⚠️ **实测出来的四条事实**（真 WASM 探针，2026-12-24）：
//
//   ① **`ghostty_formatter_terminal_new` 的第三个参数是终端** —— 句柄写在
//      **第二个**参数（`GhosttyFormatter*`，wasm32 = 4 字节槽）里；
//   ② **`format_alloc` 返回的缓冲要用 `ghostty_free` 释放**（官方头文件：
//      「The returned buffer must be freed with ghostty_free()」）—— **不是**
//      `ghostty_wasm_free`（那是 `ghostty_wasm_alloc` 的配套）→ 本模块改用
//      **`format_buf`**：缓冲由我们自己 `ghostty_wasm_alloc` 分配 → 释放
//      口径与分配口径一致，不踩跨分配器的坑；
//   ③ **`format_buf` 的「问大小」调用返回 `GHOSTTY_OUT_OF_SPACE`（-3）**，
//      并把所需字节数写进 `out_written`；**空输出**是个例外：返回
//      `GHOSTTY_SUCCESS` 且长度为 0（两种都要处理）；
//   ④ **选区选项要的是 `GhosttySelection`（两端是 grid ref）**，不是坐标点
//      → 坐标要先经 `ghostty_terminal_grid_ref` 转成 ref 才能塞进去。

import type { GhosttyExports } from '../wasm.ts'
import { alloc, free, memoryView } from '../wasm.ts'
import { getEnumValue, getFieldLayout, getType } from '../abi.ts'
import type { TerminalHandle } from './terminal.ts'

/** 引擎结果码（头文件 `GHOSTTY_RESULT`）。 */
export const RESULT_SUCCESS = 0
/** `GHOSTTY_INVALID_VALUE` —— 参数非法。 */
export const RESULT_INVALID_VALUE = -2
/** `GHOSTTY_OUT_OF_SPACE` —— 缓冲不够大（同时给出所需大小）。 */
export const RESULT_OUT_OF_SPACE = -3

/** 结构体大小（wasm32；取自 ABI 清单 —— 清单是权威）。 */
function structSize(typeName: string): number {
  const size = getType(typeName).size
  if (size === undefined) throw new Error(`ABI 清单里没有类型 ${typeName} 的 size`)
  return size
}

/** 某个结构体里一个字段的偏移。 */
function fieldOffset(typeName: string, fieldName: string): number {
  return getFieldLayout(typeName, fieldName).offset
}

/**
 * 创建一个 formatter（终端的**活动屏**视图）。
 *
 * ⚠️ **终端必须活得比 formatter 长** —— formatter 只借一个终端引用。
 *
 * @returns formatter 句柄（wasm32 指针）
 */
export function newFormatter(exports: GhosttyExports, terminal: TerminalHandle): number {
  const slot = alloc(exports, 4)
  try {
    const status = (exports.ghostty_formatter_terminal_new as (
      a: number,
      f: number,
      t: number,
    ) => number)(0, slot, terminal)
    if (status !== RESULT_SUCCESS) {
      throw new Error(`创建 formatter 失败：GhosttyResult=${status}`)
    }
    return memoryView(exports).getUint32(slot, true)
  } finally {
    free(exports, slot)
  }
}

/** 释放 formatter。 */
export function freeFormatter(exports: GhosttyExports, formatter: number): void {
  ;(exports.ghostty_formatter_free as (f: number) => void)(formatter)
}

/**
 * 给 formatter 设一个选项。
 *
 * @param value 指向选项值的指针（`NULL` = 恢复缺省）
 * @returns 引擎结果码
 */
export function setFormatterOption(
  exports: GhosttyExports,
  formatter: number,
  option: number,
  value: number,
): number {
  return (exports.ghostty_formatter_set as (
    f: number,
    o: number,
    v: number,
  ) => number)(formatter, option, value)
}

/**
 * 跑一次格式化，把输出取回来（**已复制到 JS 侧**）。
 *
 * 用 `format_buf`（缓冲自己分配）而不是 `format_alloc` → 分配 / 释放口径
 * 一致（见本文件顶部事实 ②）。
 */
export function formatToBytes(exports: GhosttyExports, formatter: number): Uint8Array {
  const sizeSlot = alloc(exports, 4)
  try {
    // ① 问大小
    const query = (exports.ghostty_formatter_format_buf as (
      f: number,
      b: number,
      l: number,
      w: number,
    ) => number)(formatter, 0, 0, sizeSlot)
    const needed = memoryView(exports).getUint32(sizeSlot, true)
    // 空输出：SUCCESS + 长度 0（事实 ③）
    if (query === RESULT_SUCCESS) return new Uint8Array(0)
    if (query !== RESULT_OUT_OF_SPACE) {
      throw new Error(`格式化失败（问大小）：GhosttyResult=${query}`)
    }
    if (needed === 0) return new Uint8Array(0)
    // ② 真写
    const buf = alloc(exports, needed)
    try {
      const writtenSlot = alloc(exports, 4)
      try {
        const status = (exports.ghostty_formatter_format_buf as (
          f: number,
          b: number,
          l: number,
          w: number,
        ) => number)(formatter, buf, needed, writtenSlot)
        const written = memoryView(exports).getUint32(writtenSlot, true)
        if (status !== RESULT_SUCCESS) {
          throw new Error(`格式化失败：GhosttyResult=${status}`)
        }
        return new Uint8Array(exports.memory.buffer, buf, written).slice()
      } finally {
        free(exports, writtenSlot)
      }
    } finally {
      free(exports, buf)
    }
  } finally {
    free(exports, sizeSlot)
  }
}

/**
 * 把一个 grid ref（8 字节）拷进结构体的某个端点槽。
 *
 * @param base 结构体基址
 * @param slot 端点槽的偏移（`GhosttySelection.start` = 0 / `.end` = 8）
 */
export function writeGridRefSlot(
  exports: GhosttyExports,
  base: number,
  slot: number,
  refPtr: number,
): void {
  const view = memoryView(exports)
  const refBase = fieldOffset('GhosttyGridRef', 'node')
  const refX = fieldOffset('GhosttyGridRef', 'x')
  const refY = fieldOffset('GhosttyGridRef', 'y')
  view.setUint32(base + slot + refBase, view.getUint32(refPtr + refBase, true), true)
  view.setUint16(base + slot + refX, view.getUint16(refPtr + refX, true), true)
  view.setUint16(base + slot + refY, view.getUint16(refPtr + refY, true), true)
}

/** `GhosttySelection` 的大小（20 字节）。 */
export function selectionStructSize(): number {
  return structSize('GhosttySelection')
}

/** 常用枚举的快捷读取（省得到处写 `getEnumValue`）。 */
export const FormatterEnums = {
  /** 选项（EMIT / UNWRAP / TRIM / SELECTION / EXTRAS）。 */
  option: (suffix: string): number => getEnumValue('GhosttyFormatterOption', suffix),
  /** 输出格式（PLAIN / VT / HTML）。 */
  format: (suffix: string): number => getEnumValue('GhosttyFormatterFormat', suffix),
  /** 坐标系（ACTIVE / VIEWPORT / SCREEN / HISTORY）。 */
  pointTag: (suffix: string): number => getEnumValue('GhosttyPointTag', suffix),
} as const
