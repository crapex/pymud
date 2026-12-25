// WASM 实例与内存视图管理。
//
// 两条硬约束（web-frontend-rewrite.md §5.3）：
//   ① **内存视图每次重新取** —— WASM 的 `memory.buffer` 可能在任意导出调用后
//      增长（增长后旧 ArrayBuffer 会被 detach，读它会得到空数据）。
//      所以本模块**不缓存** Uint8Array / DataView，一律现取。
//   ② **本模块不 import Vue** —— 它属于终端内核（src/terminal/）。
//
// 内存分配走引擎自带的 `ghostty_wasm_alloc` / `ghostty_wasm_free`，
// 不自己搞 bump allocator —— 引擎的分配器与它内部的内存同源，最省事。

/** 引擎导出的 WASM 实例。 */
export interface GhosttyExports {
  memory: WebAssembly.Memory
  ghostty_wasm_alloc: (size: number) => number
  ghostty_wasm_free: (ptr: number) => void
  [key: string]: unknown
}

/** 取一份**当前有效**的字节视图（不缓存）。 */
export function memoryBytes(exports: GhosttyExports): Uint8Array {
  return new Uint8Array(exports.memory.buffer)
}

/**
 * 上一份 DataView 及其对应的 buffer 身份。
 *
 * ⚠️ 仍是「现取」语义：每次比对 `memory.buffer` 的**对象身份** —— WASM 内存
 *   增长后 `memory.buffer` 会换成一个新对象（旧对象已被 detach）→ 身份不等 →
 *   重建 DataView。只是同一次 buffer 生命周期内不再每次 `new DataView`。
 */
let cachedViewBuffer: ArrayBuffer | null = null
let cachedView: DataView | null = null

/** 取一份**当前有效**的 DataView（按 buffer 身份缓存，内存增长自动重建）。 */
export function memoryView(exports: GhosttyExports): DataView {
  const buffer = exports.memory.buffer
  if (cachedView === null || cachedViewBuffer !== buffer) {
    cachedView = new DataView(buffer)
    cachedViewBuffer = buffer
  }
  return cachedView
}

/** 在引擎内存里分配一块（返回指针）。 */
export function alloc(exports: GhosttyExports, size: number): number {
  const ptr = exports.ghostty_wasm_alloc(size)
  if (!ptr) throw new Error(`WASM 内存分配失败（${size} 字节）`)
  return ptr
}

/** 释放一块引擎内存。 */
export function free(exports: GhosttyExports, ptr: number): void {
  if (ptr) exports.ghostty_wasm_free(ptr)
}

/** 把字节写进引擎内存的指定位置。 */
export function writeBytes(exports: GhosttyExports, ptr: number, data: Uint8Array): void {
  memoryBytes(exports).set(data, ptr)
}

/** 读引擎内存里的一段字节（复制出来）。 */
export function readBytes(exports: GhosttyExports, ptr: number, length: number): Uint8Array {
  return memoryBytes(exports).slice(ptr, ptr + length)
}

/** 读一个 u32（小端，wasm32）。 */
export function readU32(exports: GhosttyExports, ptr: number): number {
  return memoryView(exports).getUint32(ptr, true)
}

/** 读一个 u16（小端，wasm32）。 */
export function readU16(exports: GhosttyExports, ptr: number): number {
  return memoryView(exports).getUint16(ptr, true)
}

/** 读一个字节（bool / u8）。 */
export function readU8(exports: GhosttyExports, ptr: number): number {
  return memoryView(exports).getUint8(ptr)
}

/** 写一个 u32（小端，wasm32）。 */
export function writeU32(exports: GhosttyExports, ptr: number, value: number): void {
  memoryView(exports).setUint32(ptr, value >>> 0, true)
}

/**
 * 实例化引擎。
 *
 * @param source ArrayBuffer / Response（fetch 的响应体）
 */
export async function instantiateGhostty(
  source: ArrayBuffer | Uint8Array | Response,
): Promise<GhosttyExports> {
  const imports: WebAssembly.Imports = {}
  let instance: WebAssembly.Instance
  if (source instanceof Response) {
    // instantiateStreaming 需要正确的 MIME；Vite 静态托管时 application/wasm 没问题，
    // 但本地文件服务器未必给对 —— 失败就退回 instantiate。
    try {
      const result = await WebAssembly.instantiateStreaming(source.clone(), imports)
      instance = result.instance
    } catch {
      const buffer = await source.arrayBuffer()
      instance = (await WebAssembly.instantiate(buffer, imports)).instance
    }
  } else {
    // 统一成「新建的」Uint8Array 再交给 instantiate：
    //  ① BufferSource 重载才返回 InstantiatedSource（Module 重载返回 Instance）；
    //  ② new Uint8Array(...) 一定分配新的 ArrayBuffer（类型上也是
    //     Uint8Array<ArrayBuffer>），顺带避开共享 buffer 的限制。
    const bytes = new Uint8Array(source instanceof ArrayBuffer ? source : source)
    instance = (await WebAssembly.instantiate(bytes, imports)).instance
  }
  const exports = instance.exports as unknown as GhosttyExports
  if (!exports.memory) throw new Error('WASM 实例没有导出 memory')
  if (typeof exports.ghostty_wasm_alloc !== 'function') {
    throw new Error('WASM 实例没有导出 ghostty_wasm_alloc —— 不是 libghostty-vt 产物')
  }
  return exports
}
