// 单元格与样式的解析（screen.h + style.h）。
//
// 关键点：
//   ① **packed cell 的位不自己解** —— 用引擎给的 `ghostty_cell_get()` 取
//      码位与宽度标记（头文件明说「manifest 是权威，禁止硬编码位位置」，
//      而引擎自己的访问器比手解位更稳）。
//   ② 样式里的**标志位**从 ABI 清单的 packed 布局里读位号（GhosttyStyleFlags），
//      颜色是带 tag 的联合体 → 按 tag 分派。

import type { GhosttyExports } from '../wasm.ts'
import { alloc, free, memoryView } from '../wasm.ts'
import { getEnumValue, getFieldLayout, getPackedBits } from '../abi.ts'

/** 单元格宽度标记。 */
export type CellWide = 'NARROW' | 'WIDE' | 'SPACER_TAIL' | 'SPACER_HEAD'

/** 样式标志位（位号来自 ABI 清单的 GhosttyStyleFlags 布局）。 */
export interface StyleFlags {
  bold: boolean
  italic: boolean
  faint: boolean
  blink: boolean
  inverse: boolean
  invisible: boolean
  strikethrough: boolean
  overline: boolean
  underline: boolean
}

/** 颜色（tag + 值）。 */
export interface StyleColor {
  /** 0 = 无 / 1 = 调色板 / 2 = RGB（取值来自清单 GhosttyStyleColorTag）。 */
  tag: number
  /** 调色板索引（tag=PALETTE）或 RGB 三分量（tag=RGB，形如 [r,g,b]）。 */
  value: number | number[] | null
}

/** 一个单元格的样式。 */
export interface CellStyle {
  flags: StyleFlags
  fg: StyleColor
  bg: StyleColor
  underlineColor: StyleColor
}

/** 读一个 cell 的某个数据项（ghostty_cell_get）。 */
export function cellGet(
  exports: GhosttyExports,
  cell: bigint,
  dataSuffix: string,
  out: number,
): void {
  const status = (exports.ghostty_cell_get as (
    cell: bigint,
    data: number,
    out: number,
  ) => number)(cell, getEnumValue('GhosttyCellData', dataSuffix), out)
  if (status !== 0) {
    throw new Error(`ghostty_cell_get(${dataSuffix}) 失败：GhosttyResult=${status}`)
  }
}

/** 宽度标记枚举值 → 名称（下标 = `GhosttyCellWide` 枚举值）。 */
const WIDE_MARKS: readonly CellWide[] = ['NARROW', 'WIDE', 'SPACER_TAIL', 'SPACER_HEAD']

/**
 * 取 cell 的码位（结果写进调用方预分配的 `out` 槽位，**不再分配 WASM 内存**）。
 *
 * ⚠️ D25：读行热路径每格调用两次（码位 / 宽度）→ 每次 `alloc` + `free`
 *   在 40×142 的地图上是一帧上万次分配。调用方可复用同一个 scratch 槽位。
 */
export function cellCodepointInto(exports: GhosttyExports, cell: bigint, out: number): number {
  cellGet(exports, cell, 'CODEPOINT', out)
  return memoryView(exports).getUint32(out, true)
}

/** 取 cell 的宽度标记（结果写进调用方预分配的 `out` 槽位，不再分配 WASM 内存）。 */
export function cellWideInto(exports: GhosttyExports, cell: bigint, out: number): CellWide {
  cellGet(exports, cell, 'WIDE', out)
  const value = memoryView(exports).getUint32(out, true)
  const mark = WIDE_MARKS[value]
  if (!mark) throw new Error(`未知的 cell 宽度标记：${value}`)
  return mark
}

/** 取 cell 的码位（自带分配 / 释放的便捷版本；热路径请用 {@link cellCodepointInto}）。 */
export function cellCodepoint(exports: GhosttyExports, cell: bigint): number {
  const out = alloc(exports, 4)
  try {
    return cellCodepointInto(exports, cell, out)
  } finally {
    free(exports, out)
  }
}

/** 取 cell 的宽度标记（自带分配 / 释放的便捷版本；热路径请用 {@link cellWideInto}）。 */
export function cellWide(exports: GhosttyExports, cell: bigint): CellWide {
  const out = alloc(exports, 4)
  try {
    return cellWideInto(exports, cell, out)
  } finally {
    free(exports, out)
  }
}

/**
 * 样式解析用到的 ABI 布局 / 枚举 / 位号（**懒加载一次**）。
 *
 * ⚠️ D25：`parseStyle()` 每格调用一次；之前每次调用都要做 4 次
 *   `getFieldLayout` + 2 次 `getEnumValue` + 重建标志位表（对象分配 + 字符串
 *   拼键）→ 一帧几千格 → 纯浪费。ABI 清单是静态的 → 缓存在这里。
 */
interface StyleAbiInfo {
  flagsOffset: number
  fgOffset: number
  bgOffset: number
  underlineOffset: number
  colorTagOffset: number
  colorValueOffset: number
  paletteTag: number
  rgbTag: number
  bits: Record<string, number>
}

let styleAbiCache: StyleAbiInfo | null = null

function styleAbi(): StyleAbiInfo {
  if (styleAbiCache) return styleAbiCache
  const packed = getPackedBits('GhosttyStyleFlags')
  const bits: Record<string, number> = {}
  for (const [name, bit] of Object.entries(packed)) bits[name] = bit.lsb
  styleAbiCache = {
    flagsOffset: getFieldLayout('GhosttyStyle', 'flags').offset,
    fgOffset: getFieldLayout('GhosttyStyle', 'fg_color').offset,
    bgOffset: getFieldLayout('GhosttyStyle', 'bg_color').offset,
    underlineOffset: getFieldLayout('GhosttyStyle', 'underline_color').offset,
    colorTagOffset: getFieldLayout('GhosttyStyleColor', 'tag').offset,
    colorValueOffset: getFieldLayout('GhosttyStyleColor', 'value').offset,
    paletteTag: getEnumValue('GhosttyStyleColorTag', 'PALETTE'),
    rgbTag: getEnumValue('GhosttyStyleColorTag', 'RGB'),
    bits,
  }
  return styleAbiCache
}

/** 解析样式标志位（u16）。 */
export function parseStyleFlags(raw: number): StyleFlags {
  return parseStyleFlagsWith(styleAbi().bits, raw)
}

function parseStyleFlagsWith(bits: Record<string, number>, raw: number): StyleFlags {
  const on = (name: string): boolean => (raw & (1 << bits[name]!)) !== 0
  return {
    bold: on('bold'),
    italic: on('italic'),
    faint: on('faint'),
    blink: on('blink'),
    inverse: on('inverse'),
    invisible: on('invisible'),
    strikethrough: on('strikethrough'),
    overline: on('overline'),
    underline: on('underline'),
  }
}

function parseStyleColorFromView(
  view: DataView,
  ptr: number,
  abi: StyleAbiInfo,
): StyleColor {
  const tag = view.getUint8(ptr + abi.colorTagOffset)
  let value: number | number[] | null = null
  if (tag === abi.paletteTag) {
    // 调色板索引：联合体的 palette 臂在 offset 0，1 字节
    value = view.getUint8(ptr + abi.colorValueOffset)
  } else if (tag === abi.rgbTag) {
    // RGB：3 个分量各 1 字节，按 r/g/b 顺序打包
    const base = ptr + abi.colorValueOffset
    value = [view.getUint8(base), view.getUint8(base + 1), view.getUint8(base + 2)]
  }
  return { tag, value }
}

/** 解析一个带 tag 的颜色（GhosttyStyleColor，4 字节：tag 1 字节 + value 3 字节）。 */
export function parseStyleColor(
  exports: GhosttyExports,
  ptr: number,
): StyleColor {
  return parseStyleColorFromView(memoryView(exports), ptr, styleAbi())
}

/** 解析整份样式（GhosttyStyle，16 字节）。 */
export function parseStyle(exports: GhosttyExports, ptr: number): CellStyle {
  const view = memoryView(exports)
  const abi = styleAbi()
  return {
    flags: parseStyleFlagsWith(abi.bits, view.getUint16(ptr + abi.flagsOffset, true)),
    fg: parseStyleColorFromView(view, ptr + abi.fgOffset, abi),
    bg: parseStyleColorFromView(view, ptr + abi.bgOffset, abi),
    underlineColor: parseStyleColorFromView(view, ptr + abi.underlineOffset, abi),
  }
}
