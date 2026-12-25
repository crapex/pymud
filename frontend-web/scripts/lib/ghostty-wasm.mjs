// 加载官方 libghostty-vt 的 WASM 产物，并读取它的 ABI 描述。
//
// 关键事实：`ghostty_type_json()` 返回一个**指向 JSON 字符串的指针**，
// 内容是二进制自述的完整 ABI（结构体尺寸 / 对齐 / 字段偏移、枚举值、
// 位域布局、回调签名）。这是 ABI 校验层唯一的「尺寸权威来源」
// （web-frontend-rewrite.md §4.3：结构体布局、枚举值、位域位置全部从
// ghostty_type_json() 读取，不硬编码）。
//
// 本模块只跑在 Node（构建期 / 测试期）。

import { readFileSync } from 'node:fs'

/** 读 WASM 内存里的 C 字符串。 */
export function readCString(memory, ptr) {
  if (ptr <= 0) return null
  const view = new Uint8Array(memory.buffer)
  let end = ptr
  while (end < view.length && view[end] !== 0) end += 1
  return Buffer.from(view.slice(ptr, end)).toString('utf8')
}

/**
 * 实例化 WASM 并返回 { exports, typeJson }。
 *
 * 注意：WASM 的 `memory.buffer` 可能在任意导出调用后被增长（detached），
 * 所以每次访问内存前都要重新取视图 —— 这里每次调用都新建 Uint8Array。
 */
export async function loadGhosttyWasm(wasmPath) {
  const bytes = readFileSync(wasmPath)
  const module = await WebAssembly.compile(bytes)
  const instance = await WebAssembly.instantiate(module, {})
  const exports = instance.exports
  if (typeof exports.ghostty_type_json !== 'function') {
    throw new Error('WASM 缺少 ghostty_type_json 导出 —— 不是 libghostty-vt 产物')
  }
  const ptr = exports.ghostty_type_json()
  const raw = readCString(exports.memory, ptr)
  if (!raw) throw new Error('ghostty_type_json() 返回空指针')
  return { exports, typeJson: JSON.parse(raw), bytes }
}

/** 取 WASM 自报的库版本（ghostty_version() 返回的是指针）。 */
export function readLibraryVersion(exports) {
  const raw = readCString(exports.memory, exports.ghostty_version())
  return raw ?? null
}
