// 终端内容的格式化（复制 / 导出用）—— 引擎 `formatter.h` 的封装。
//
// **为什么用引擎的 formatter**：它读的是**引擎自己的屏幕状态**（每个格子的
// 码位与样式）→ 输出与「屏幕上看到的」严格一致；前端自己回溯文本则要重建
// 样式，容易与服务端口径漂移。
//
// **两种输出**（官方头文件 `GhosttyFormatterFormat`）：
//   · `plain` —— **纯文本**，不含任何 ANSI 序列（复制纯文本用）；
//   · `vt`    —— **VT 序列**（带 SGR 样式，复制为 ANSI 用）。
//
// ⚠️ **实测口径**（真 WASM 探针，2026-12-24）：
//   ① **纯文本输出里一个 ESC 都没有**（探针：整屏 PLAIN = `"hello world\nsecond
//      line"`，源是 `"\e[1;31mhello\e[0m world\r\nsecond line\r\n"`）；
//   ② **行分隔用 `\n`（不是 `\r\n`）**，末尾的空行被去掉（`TRIM`）；
//   ③ **VT 输出 ≠ 源 raw** —— 引擎把样式**规范化**了（源 `\e[1;31m` → 输出
//      `\e[0m\e[1m\e[38;5;1m`）→ 「与源 raw 逐字节相等」这条口径**只能**靠
//      取回消息的**源 raw**（见 `view/copySelection.ts`），不能靠 VT 输出；
//   ④ **`UNWRAP` 决定折行的长行是否接回一行**（探针：100 个 a 在 80 列的
//      终端里，缺省拆成 80 + 20 两行，`UNWRAP=true` 接成 100 个一行）。
//
// 本模块属终端内核（src/terminal/），**不 import Vue**。

import type { GhosttyExports } from './wasm.ts'
import { alloc, free, memoryView } from './wasm.ts'
import {
  FormatterEnums,
  freeFormatter,
  formatToBytes,
  newFormatter,
  selectionStructSize,
  setFormatterOption,
  writeGridRefSlot,
} from './bindings/formatter.ts'
import { gridRefAt } from './bindings/selection.ts'
import type { TerminalHandle } from './bindings/terminal.ts'

/** 输出格式。 */
export type FormatterEmit = 'plain' | 'vt' | 'html'

/** 选区（**视口**坐标 —— 与选区控制器一致）。 */
export interface FormatterSelection {
  start: { x: number; y: number }
  end: { x: number; y: number }
}

/**
 * `GHOSTTY_FORMATTER_EXTRA_*`（官方头文件 `formatter.h` 的宏）。
 *
 * ⚠️ 这些是**宏**不是枚举 → ABI 清单里没有 → 只能照抄头文件的位定义。
 *   `PALETTE` 1、`MODES` 2、`SCROLLING_REGION` 4、`TABSTOPS` 8、`PWD` 16、
 *   `KEYBOARD` 32、`CURSOR` 64、`STYLE` 128、`HYPERLINK` 256、
 *   `PROTECTION` 512、`KITTY_KEYBOARD` 1024、`CHARSETS` 2048。
 */
export const FORMATTER_EXTRAS = {
  /** 不带任何额外状态（VT 输出只有文本与样式）。 */
  NONE: 0,
  /** 用 OSC 4 恢复调色板。 */
  PALETTE: 1 << 0,
  /** 用 CSI h / l 恢复终端模式。 */
  MODES: 1 << 1,
  /** 用 DECSTBM / DECSLRM 恢复滚动区域。 */
  SCROLLING_REGION: 1 << 2,
  /** 恢复制表位。 */
  TABSTOPS: 1 << 3,
  /** 用 OSC 7 恢复工作目录。 */
  PWD: 1 << 4,
  /** 恢复键盘模式。 */
  KEYBOARD: 1 << 5,
  /** 用 CUP 恢复光标位置。 */
  CURSOR: 1 << 6,
  /** 用 SGR 恢复光标的样式。 */
  STYLE: 1 << 7,
  /** 用 OSC 8 恢复超链接。 */
  HYPERLINK: 1 << 8,
  /** 恢复字符保护。 */
  PROTECTION: 1 << 9,
  /** 恢复 Kitty 键盘协议标志。 */
  KITTY_KEYBOARD: 1 << 10,
  /** 恢复字符集（如制表符图形）。 */
  CHARSETS: 1 << 11,
  /** 全部。 */
  ALL: 0xfff,
  /**
   * 缺省（官方头文件）：调色板 + 光标样式 + 光标超链接 ——
   * 这三个是「影响外观」的。
   */
  DEFAULT: (1 << 0) | (1 << 7) | (1 << 8),
} as const

/** 格式化选项。 */
export interface FormatOptions {
  /** 输出格式（缺省 `plain`）。 */
  emit?: FormatterEmit
  /** 选区（视口坐标）；`null` / 不给 = 整屏。 */
  selection?: FormatterSelection | null
  /**
   * 把折行的长行接回一行（缺省 `true`）。
   *
   * ⚠️ **官方口径**：Ghostty 自己复制到剪贴板时用的就是「纯文本 +
   *   `UNWRAP` + `TRIM` 都为 true」（头文件 `formatter.h` 的
   *   `GHOSTTY_FORMATTER_OPT_SELECTION` 说明）→ 纯文本复制**必须**开。
   */
  unwrap?: boolean
  /** 去掉行尾空白（缺省 `true`）。 */
  trim?: boolean
  /** VT 输出要带的额外状态（缺省 `NONE` —— 只要文本与样式）。 */
  extras?: number
}

/** 格式化器（终端的屏幕视图）。 */
export interface TerminalFormatter {
  /**
   * 格式化一次。
   *
   * @returns 输出文本（UTF-8 解码后的字符串）
   */
  format(options?: FormatOptions): string
  /** 释放（formatter 只借终端的引用，终端可以比它活得久）。 */
  dispose(): void
}

/** 把字节解成字符串（UTF-8）。 */
function decode(bytes: Uint8Array): string {
  return new TextDecoder('utf-8').decode(bytes)
}

/**
 * 造一个终端的格式化器。
 *
 * @param exports  引擎导出
 * @param terminal 终端句柄（必须活得比格式化器久）
 */
export function createTerminalFormatter(
  exports: GhosttyExports,
  terminal: TerminalHandle,
): TerminalFormatter {
  const formatter = newFormatter(exports, terminal)
  let disposed = false

  /**
   * 把选区装进 formatter（`GhosttySelection`，两端是 grid ref）。
   *
   * ⚠️ **坐标要先转成 grid ref**（实测事实 ④）：选项要的是 ref，不是坐标点。
   */
  const applySelection = (selection: FormatterSelection): void => {
    const size = selectionStructSize()
    const ptr = alloc(exports, size)
    try {
      const startRef = gridRefAt(
        exports,
        terminal,
        selection.start.x,
        selection.start.y,
        FormatterEnums.pointTag('VIEWPORT'),
      )
      const endRef = gridRefAt(
        exports,
        terminal,
        selection.end.x,
        selection.end.y,
        FormatterEnums.pointTag('VIEWPORT'),
      )
      try {
        const view = memoryView(exports)
        // `GhosttySelection`：start@0 · end@8 · rectangle@16
        writeGridRefSlot(exports, ptr, 0, startRef)
        writeGridRefSlot(exports, ptr, 8, endRef)
        view.setUint8(ptr + 16, 0)
      } finally {
        free(exports, startRef)
        free(exports, endRef)
      }
      setFormatterOption(exports, formatter, FormatterEnums.option('SELECTION'), ptr)
    } finally {
      free(exports, ptr)
    }
  }

  /** 设一个 u32 选项。 */
  const setU32 = (option: string, value: number): void => {
    const ptr = alloc(exports, 4)
    try {
      memoryView(exports).setUint32(ptr, value, true)
      setFormatterOption(exports, formatter, FormatterEnums.option(option), ptr)
    } finally {
      free(exports, ptr)
    }
  }

  return {
    format(options: FormatOptions = {}): string {
      if (disposed) throw new Error('格式化器已释放')
      const emit = options.emit ?? 'plain'
      setU32('EMIT', FormatterEnums.format(emit.toUpperCase()))
      setU32('UNWRAP', options.unwrap === false ? 0 : 1)
      setU32('TRIM', options.trim === false ? 0 : 1)
      setU32('EXTRAS', options.extras ?? FORMATTER_EXTRAS.NONE)
      if (options.selection) {
        applySelection(options.selection)
      } else {
        // 传 NULL = 清除选区（整屏）—— 官方头文件：「Set NULL to clear the
        // selection and format the whole screen again」。
        setFormatterOption(exports, formatter, FormatterEnums.option('SELECTION'), 0)
      }
      return decode(formatToBytes(exports, formatter))
    },

    dispose(): void {
      if (disposed) return
      disposed = true
      freeFormatter(exports, formatter)
    },
  }
}
