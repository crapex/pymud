// 终端句柄的绑定（terminal.h）。
//
// ABI 事实全部来自清单（src/terminal/core/abi-manifest.json），**不硬编码**：
//   - GhosttyTerminal 是 opaque 句柄（wasm32 上 4 字节 = 一个指针）
//   - 句柄按**值**传递 → 在 JS 里就是那个 4 字节的整数
//   - ghostty_terminal_new(allocator, out, cols, rows) 把句柄写进 out
//
// 参数顺序与类型见 vendor/ghostty-vt-1.1.0/include/ghostty/vt/terminal.h。

import type { GhosttyExports } from '../wasm.ts'
import { alloc, free, memoryBytes, memoryView, readU32, writeBytes } from '../wasm.ts'
import { getEnumValue, getType, getUsizeSize } from '../abi.ts'

/** 终端句柄（opaque，wasm32 上就是一个整数）。 */
export type TerminalHandle = number

/** GhosttyTerminal 这个不透明结构在内存里占的字节数。 */
export function terminalStructSize(): number {
  const type = getType('GhosttyTerminal')
  return type.size ?? 4
}

/**
 * 创建一个终端。
 *
 * @param cols 列数
 * @param rows 行数
 */
export function createTerminal(
  exports: GhosttyExports,
  cols: number,
  rows: number,
): { handle: TerminalHandle; slot: number } {
  const slot = alloc(exports, terminalStructSize())
  const result = exports.ghostty_terminal_new as (
    allocator: number,
    out: number,
    cols: number,
    rows: number,
  ) => number
  const status = result(0, slot, cols, rows)
  if (status !== 0) {
    free(exports, slot)
    throw new Error(`ghostty_terminal_new 失败：GhosttyResult=${status}`)
  }
  return { handle: readU32(exports, slot), slot }
}

/** 释放终端（同时释放它占的那块内存）。 */
export function freeTerminal(
  exports: GhosttyExports,
  handle: TerminalHandle,
  slot: number,
): void {
  ;(exports.ghostty_terminal_free as (terminal: number) => void)(handle)
  free(exports, slot)
}

/** 写入 VT 字节流。 */
export function writeVt(
  exports: GhosttyExports,
  handle: TerminalHandle,
  data: Uint8Array,
): void {
  if (data.length === 0) return
  const buf = alloc(exports, data.length)
  try {
    writeBytes(exports, buf, data)
    ;(exports.ghostty_terminal_vt_write as (
      terminal: number,
      ptr: number,
      len: number,
    ) => void)(handle, buf, data.length)
  } finally {
    free(exports, buf)
  }
}

/** 调整终端尺寸（像素尺寸先给 0 —— 渲染层自己算）。 */
export function resizeTerminal(
  exports: GhosttyExports,
  handle: TerminalHandle,
  cols: number,
  rows: number,
): void {
  const status = (exports.ghostty_terminal_resize as (
    terminal: number,
    cols: number,
    rows: number,
    cellW: number,
    cellH: number,
  ) => number)(handle, cols, rows, 0, 0)
  if (status !== 0) {
    throw new Error(`ghostty_terminal_resize 失败：GhosttyResult=${status}`)
  }
}

/**
 * 滚动原生视口的行为（对应 `GhosttyTerminalScrollViewport` 的 tagged union）。
 *
 * - `TOP` —— 回到顶部；
 * - `BOTTOM` —— 回到底部；
 * - `DELTA` —— 相对移动（delta < 0 上翻，> 0 下翻）。
 */
export type ScrollViewportBehavior =
  | { tag: 'TOP' }
  | { tag: 'BOTTOM' }
  | { tag: 'DELTA'; delta: number }
  /**
   * 跳到可滚动区的**绝对行**（M5 S5.6 的搜索跳转用）。
   *
   * 官方语义（terminal.h）：「Scroll to an absolute row offset from the top
   * of the scrollable area. Row 0 is the top of the scrollback and the
   * requested row becomes the first visible row of the viewport.」——
   * 与 `GhosttyTerminalScrollbar` 的 `offset` 字段**同一行号空间** ✓
   * → 跳转不用像 delta 那样估算。
   */
  | { tag: 'ROW'; row: number }

/**
 * 滚动原生视口。
 *
 * 官方语义（terminal.h）：「Scrolls the terminal viewport according to the given
 * behavior … The viewport does not move on failure.」
 *
 * 结构体布局全部取自 ABI 清单（tag 在 offset 0，value 联合体在 offset 8），
 * **不硬编码**。
 */
export function scrollViewport(
  exports: GhosttyExports,
  handle: TerminalHandle,
  behavior: ScrollViewportBehavior,
): void {
  const type = getType('GhosttyTerminalScrollViewport')
  const slot = alloc(exports, type.size ?? 24)
  try {
    const view = memoryView(exports)
    view.setUint32(slot, getEnumValue('GhosttyTerminalScrollViewportTag', behavior.tag), true)
    if (behavior.tag === 'DELTA') {
      // value 联合体在结构体里的偏移（清单字段表）
      const unionOffset = type.fields?.value?.offset ?? 8
      view.setInt32(slot + unionOffset, behavior.delta, true)
    }
    if (behavior.tag === 'ROW') {
      // value 联合体在结构体里的偏移（清单字段表）
      const unionOffset = type.fields?.value?.offset ?? 8
      // ⚠️ 绝对行是 `size_t`（wasm32 = 4 字节）→ 写 uint32。
      view.setUint32(slot + unionOffset, Math.max(0, Math.floor(behavior.row)), true)
    }
    const status = (exports.ghostty_terminal_scroll_viewport as (
      terminal: number,
      behavior: number,
    ) => number)(handle, slot)
    if (status !== 0) {
      throw new Error(`ghostty_terminal_scroll_viewport 失败：GhosttyResult=${status}`)
    }
  } finally {
    free(exports, slot)
  }
}

/**
 * 设置终端选项（`ghostty_terminal_set`）。
 *
 * 官方语义（terminal.h）：value 是**指向值的指针**（各选项的 Input type 各不相同，
 * 这里只处理 `size_t*` 的 scrollback 上限），传 NULL 表示「恢复默认」。
 *
 * `size_t` 的宽度取自 ABI 清单的 `abi.usize_size`（wasm32 = 4 字节），
 * **不硬编码** —— 猜错就是静默的内存错乱。
 */
export function setTerminalSizeOption(
  exports: GhosttyExports,
  handle: TerminalHandle,
  option: number,
  value: number,
): void {
  const size = getUsizeSize()
  const slot = alloc(exports, size)
  try {
    const view = memoryView(exports)
    if (size === 4) {
      view.setUint32(slot, value >>> 0, true)
    } else if (size === 8) {
      view.setBigUint64(slot, BigInt(value), true)
    } else {
      throw new Error(`不支持的 size_t 宽度：${size}`)
    }
    const status = (exports.ghostty_terminal_set as (
      terminal: number,
      option: number,
      value: number,
    ) => number)(handle, option, slot)
    if (status !== 0) {
      throw new Error(`ghostty_terminal_set 失败：GhosttyResult=${status}`)
    }
  } finally {
    free(exports, slot)
  }
}

/**
 * 设置 scrollback 上限（行数 + 字节数）。
 *
 * 官方语义（terminal.h）：
 *   · `SCROLLBACK_MAX_LINES` —— 保留的**物理行**上限，「There is no line limit by
 *     default. Pass SIZE_MAX or NULL to remove a line limit you set earlier.」；
 *     传 0 = 禁用 scrollback 并清掉已有历史；
 *   · `SCROLLBACK_MAX_BYTES` —— 字节上限，「The default is 10,000 bytes」，
 *     传 SIZE_MAX = 不限字节。
 *
 * 两个上限**先到先用**（行数上限常常先到）。
 */
export function setScrollbackLimits(
  exports: GhosttyExports,
  handle: TerminalHandle,
  limits: { lines: number; bytes: number },
): void {
  setTerminalSizeOption(
    exports,
    handle,
    getEnumValue('GhosttyTerminalOption', 'SCROLLBACK_MAX_LINES'),
    limits.lines,
  )
  setTerminalSizeOption(
    exports,
    handle,
    getEnumValue('GhosttyTerminalOption', 'SCROLLBACK_MAX_BYTES'),
    limits.bytes,
  )
}

/**
 * 读引擎的**滚动条状态**（= 视口位置）。
 *
 * 官方语义（terminal.h）：`GHOSTTY_TERMINAL_DATA_SCROLLBAR` → `GhosttyTerminalScrollbar*`
 *   · `total`  —— 可滚动区域的总行数；
 *   · `offset` —— 视口顶行在可滚动区域里的偏移（**与视口同一行号空间**）；
 *   · `len`    —— 可见区域的行数。
 *
 * 结构体布局取自 ABI 清单（`GhosttyTerminalScrollbar`：3 × u64 = 24 字节），
 * **不硬编码**。
 *
 * 用途：客户端要知道「用户现在在看哪一段」→ 才能把分屏上半屏的锚点定位到
 * 用户实际在看的位置（known-defects.md D2）。
 */
export function readScrollbar(
  exports: GhosttyExports,
  handle: TerminalHandle,
): { total: number; offset: number; len: number } {
  const type = getType('GhosttyTerminalScrollbar')
  const slot = alloc(exports, type.size ?? 24)
  try {
    const status = (exports.ghostty_terminal_get as (
      terminal: number,
      data: number,
      out: number,
    ) => number)(handle, getEnumValue('GhosttyTerminalData', 'SCROLLBAR'), slot)
    if (status !== 0) {
      throw new Error(`ghostty_terminal_get 失败：GhosttyResult=${status}`)
    }
    const view = memoryView(exports)
    const field = (name: string, fallbackOffset: number): number =>
      Number(view.getBigUint64(slot + (type.fields?.[name]?.offset ?? fallbackOffset), true))
    return {
      total: field('total', 0),
      offset: field('offset', 8),
      len: field('len', 16),
    }
  } finally {
    free(exports, slot)
  }
}

/**
 * 读引擎**活动区**的光标行（`GHOSTTY_TERMINAL_DATA_CURSOR_Y`，0 起）。
 *
 * ⚠️ 与渲染态的 `CURSOR_VIEWPORT_Y` 不同：后者在**视口上滚**时返回
 *   `NO_VALUE`（光标不在可见视口内），本读数始终是活动区坐标
 *   → 滚动后做「选区的视口行 → 客户端行」换算时要用它来锚定（D19）。
 */
export function readActiveCursorRow(
  exports: GhosttyExports,
  handle: TerminalHandle,
): number {
  const slot = alloc(exports, 2)
  try {
    const status = (exports.ghostty_terminal_get as (
      terminal: number,
      data: number,
      out: number,
    ) => number)(handle, getEnumValue('GhosttyTerminalData', 'CURSOR_Y'), slot)
    if (status !== 0) {
      throw new Error(`ghostty_terminal_get 失败：GhosttyResult=${status}`)
    }
    return memoryView(exports).getUint16(slot, true)
  } finally {
    free(exports, slot)
  }
}

/** 便捷：把一段文本编码成 UTF-8 字节。 */
export function encodeUtf8(text: string): Uint8Array {
  return new TextEncoder().encode(text)
}

/** 便捷：从引擎内存里读一段 UTF-8 文本。 */
export function decodeUtf8(bytes: Uint8Array): string {
  return new TextDecoder().decode(bytes)
}

/** 便捷：引擎内存的字节视图（测试与调试用）。 */
export function peekBytes(exports: GhosttyExports, ptr: number, length: number): Uint8Array {
  return memoryBytes(exports).slice(ptr, ptr + length)
}
