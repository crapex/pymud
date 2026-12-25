// 「sized struct」的绑定助手。
//
// 官方约定（vendor/ghostty-vt-1.1.0/include/ghostty/vt/types.h 的 sized-structs）：
//   > This is a sized struct. Initialize it with GHOSTTY_INIT_SIZED() before
//   > querying …
//
// 也就是说：**调用方必须先把 `size` 字段写成 `sizeof(该结构体)`**，引擎才会
// 认这个结构体 —— 否则直接返回 `GHOSTTY_INVALID_VALUE`（-2）。
//
// ⚠️ **实测踩过**：读行内选区（`GhosttyRenderStateRowSelection`）忘了写 `size`
//   → 引擎返回 -2 → 渲染层整帧崩。
//
// ⚠️ wasm32 上 `size_t` 是 **4 字节** → 结构体大小取 ABI 清单的 `size`
//   （清单是权威，§4.3；不硬编码）。

import type { GhosttyExports } from '../wasm.ts'
import { alloc, memoryView } from '../wasm.ts'
import { getFieldLayout, getType } from '../abi.ts'

/**
 * 分配一块 sized struct，并写好它的 `size` 字段。
 *
 * @param exports 引擎导出
 * @param structName ABI 清单里的结构体名（如 `GhosttyRenderStateRowSelection`）
 * @returns 引擎内存里的指针（用完记得 `free`）
 */
export function allocSized(exports: GhosttyExports, structName: string): number {
  const type = getType(structName)
  const size = type.size
  if (typeof size !== 'number' || !Number.isInteger(size) || size <= 0) {
    throw new Error(`类型 ${structName} 在 ABI 清单里没有合法的 size`)
  }
  const layout = getFieldLayout(structName, 'size')
  if (layout.size !== 4) {
    throw new Error(`类型 ${structName} 的 size 字段宽度异常（${layout.size} 字节）`)
  }
  const ptr = alloc(exports, size)
  memoryView(exports).setUint32(ptr + layout.offset, size, true)
  return ptr
}

/** 读 sized struct 里的一个 u16 字段。 */
export function readSizedU16(
  exports: GhosttyExports,
  ptr: number,
  structName: string,
  fieldName: string,
): number {
  const layout = getFieldLayout(structName, fieldName)
  return memoryView(exports).getUint16(ptr + layout.offset, true)
}

/** 读 sized struct 里的一个 u32 字段。 */
export function readSizedU32(
  exports: GhosttyExports,
  ptr: number,
  structName: string,
  fieldName: string,
): number {
  const layout = getFieldLayout(structName, fieldName)
  return memoryView(exports).getUint32(ptr + layout.offset, true)
}

/** 写 sized struct 里的一个 u16 字段。 */
export function writeSizedU16(
  exports: GhosttyExports,
  ptr: number,
  structName: string,
  fieldName: string,
  value: number,
): void {
  const layout = getFieldLayout(structName, fieldName)
  memoryView(exports).setUint16(ptr + layout.offset, value, true)
}

/** 写 sized struct 里的一个 u32 字段。 */
export function writeSizedU32(
  exports: GhosttyExports,
  ptr: number,
  structName: string,
  fieldName: string,
  value: number,
): void {
  const layout = getFieldLayout(structName, fieldName)
  memoryView(exports).setUint32(ptr + layout.offset, value >>> 0, true)
}
