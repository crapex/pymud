// 超链接（OSC 8）的 ABI 绑定（grid_ref.h）。
//
// ⚠️ **实测口径**（真 WASM 探针，2026-12-24）：
//   ① **URI 不是 NUL 结尾的**（官方头文件：「The URI is not NUL-terminated」）→
//      按长度解码；
//   ② **没有链接的格子返回 `GHOSTTY_SUCCESS` + 长度 0**（不是错误码）→
//      「没链接」与「读失败」要分开；
//   ③ **问大小的那次调用返回 `GHOSTTY_OUT_OF_SPACE`（-3）**，并把所需字节数
//      写进 `out_written`；
//   ④ 写进引擎的 OSC 8 形如 `\x1b]8;;<uri>\x1b\\…\x1b]8;;\x1b\\` → 读回来
//      就是**原样的 uri 字符串**（探针：写入 `pymud://command/claim%20reward`
//      → 读回同一个字符串）。
//
// 本模块只做「字节 ↔ 结构体」的搬运，**不含任何链接语义**（语义在
// `view/linkHit.ts`）。

import type { GhosttyExports } from '../wasm.ts'
import { alloc, free, memoryView } from '../wasm.ts'
import { gridRefAt } from './selection.ts'
import type { TerminalHandle } from './terminal.ts'

/** 引擎结果码。 */
export const RESULT_SUCCESS = 0
/** `GHOSTTY_OUT_OF_SPACE` —— 缓冲不够大（同时给出所需大小）。 */
export const RESULT_OUT_OF_SPACE = -3

/**
 * 读某个格子上的**超链接 URI**。
 *
 * @param x 列号（0 起）
 * @param y 行号（0 起；坐标系由 `tag` 决定）
 * @returns URI 字符串；**该格没有链接**时返回 `null`
 */
export function readHyperlinkUri(
  exports: GhosttyExports,
  terminal: TerminalHandle,
  x: number,
  y: number,
  tag: number,
): string | null {
  const ref = gridRefAt(exports, terminal, x, y, tag)
  try {
    const sizeSlot = alloc(exports, 4)
    try {
      // ① 问大小
      const query = (exports.ghostty_grid_ref_hyperlink_uri as (
        r: number,
        b: number,
        l: number,
        w: number,
      ) => number)(ref, 0, 0, sizeSlot)
      const needed = memoryView(exports).getUint32(sizeSlot, true)
      if (query === RESULT_SUCCESS) {
        // ② 没有链接（长度 0）
        return null
      }
      if (query !== RESULT_OUT_OF_SPACE) {
        throw new Error(`读超链接 URI 失败：GhosttyResult=${query}`)
      }
      if (needed === 0) return null
      // ③ 真读
      const buf = alloc(exports, needed)
      try {
        const writtenSlot = alloc(exports, 4)
        try {
          const status = (exports.ghostty_grid_ref_hyperlink_uri as (
            r: number,
            b: number,
            l: number,
            w: number,
          ) => number)(ref, buf, needed, writtenSlot)
          const written = memoryView(exports).getUint32(writtenSlot, true)
          if (status !== RESULT_SUCCESS) {
            throw new Error(`读超链接 URI 失败：GhosttyResult=${status}`)
          }
          const bytes = new Uint8Array(exports.memory.buffer, buf, written)
          return new TextDecoder('utf-8').decode(bytes)
        } finally {
          free(exports, writtenSlot)
        }
      } finally {
        free(exports, buf)
      }
    } finally {
      free(exports, sizeSlot)
    }
  } finally {
    free(exports, ref)
  }
}
