#!/usr/bin/env node
// 生成引擎契约快照（tests/vectors/engine-contract-001.json）。
//
// ⚠️ **本脚本刻意不复用 src/terminal/core/bindings/ 下的任何代码** ——
// 那是**被测对象**。快照必须由一条**独立实现路径**产出，否则就是
// 「用被测模块自己的输出算期望值」（本项目 v1.8 的事故）。
//
// 所以这里直接对着 WASM 的原始导出手写一遍调用序列：结构体尺寸从
// ghostty_type_json() 现读，枚举值也现读 —— 与绑定层同样的事实来源，
// 但是**两套独立代码**。
//
// 用法：node scripts/dump-engine-snapshot.mjs [--wasm <路径>] [--out <路径>]

import { readFileSync, writeFileSync, mkdirSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { loadGhosttyWasm } from './lib/ghostty-wasm.mjs'

const HERE = dirname(fileURLToPath(import.meta.url))
const ROOT = resolve(HERE, '..')
const LOCK = JSON.parse(readFileSync(join(HERE, 'ghostty-vt.lock.json'), 'utf8'))

const args = process.argv.slice(2)
function argValue(name, fallback) {
  const i = args.indexOf(`--${name}`)
  return i >= 0 && args[i + 1] ? args[i + 1] : fallback
}

const WASM_PATH = argValue('wasm', join(ROOT, LOCK.wasm.localPath))
const OUT_FILE = argValue('out', join(ROOT, 'tests', 'vectors', 'engine-contract-001.json'))

// ── 契约样本（含 ANSI 颜色 / 粗体 / 宽字符 / 闪烁 / 下划线）──────────────
const COLS = 16
const ROWS = 3
const INPUT =
  '\x1b[1;31m红\x1b[0mA\x1b[5m闪\x1b[0m中│' +
  '\x1b[4m下划线\x1b[0m\r\n' +
  '\x1b[32mgreen\x1b[0m \x1b[1mbold\x1b[0m\r\n'

const { exports, typeJson } = await loadGhosttyWasm(WASM_PATH)

// ── 从二进制自述里取 ABI 事实 ───────────────────────────────────────────
const types = typeJson.types
const enumValue = (typeName, suffix) => {
  const type = types[typeName]
  const prefix = type.prefix ?? ''
  const values = type.values ?? {}
  const value = values[`${prefix}${suffix}`] ?? values[suffix]
  if (value === undefined) throw new Error(`枚举 ${typeName}.${suffix} 不存在`)
  return value
}
const structSize = (typeName) => {
  const size = types[typeName].size
  if (!size) throw new Error(`类型 ${typeName} 没有尺寸`)
  return size
}

const mem = () => new Uint8Array(exports.memory.buffer)
const view = () => new DataView(exports.memory.buffer)
const alloc = (size) => exports.ghostty_wasm_alloc(size)
const free = (ptr) => exports.ghostty_wasm_free(ptr)

// ── 建终端 ──────────────────────────────────────────────────────────────
const terminalSlot = alloc(structSize('GhosttyTerminal'))
const newStatus = exports.ghostty_terminal_new(0, terminalSlot, COLS, ROWS)
if (newStatus !== 0) throw new Error(`ghostty_terminal_new 失败：${newStatus}`)
const terminal = view().getUint32(terminalSlot, true)

// ── 写入字节流 ──────────────────────────────────────────────────────────
const bytes = new TextEncoder().encode(INPUT)
const dataSlot = alloc(bytes.length)
mem().set(bytes, dataSlot)
exports.ghostty_terminal_vt_write(terminal, dataSlot, bytes.length)
free(dataSlot)

// ── 读渲染状态 ──────────────────────────────────────────────────────────
const stateSlot = alloc(structSize('GhosttyRenderState'))
const stateStatus = exports.ghostty_render_state_new(0, stateSlot)
if (stateStatus !== 0) throw new Error(`ghostty_render_state_new 失败：${stateStatus}`)
const state = view().getUint32(stateSlot, true)
exports.ghostty_render_state_update(state, terminal)

// 行列数
const colsSlot = alloc(4)
const rowsSlot = alloc(4)
exports.ghostty_render_state_get(state, enumValue('GhosttyRenderStateData', 'COLS'), colsSlot)
exports.ghostty_render_state_get(state, enumValue('GhosttyRenderStateData', 'ROWS'), rowsSlot)
const stateCols = view().getUint32(colsSlot, true)
const stateRows = view().getUint32(rowsSlot, true)
free(colsSlot)
free(rowsSlot)

// 行迭代器
const iterSlot = alloc(structSize('GhosttyRenderStateRowIterator'))
// 两步：先创建迭代器，再把渲染状态绑定上去（顺序不能换）
exports.ghostty_render_state_row_iterator_new(0, iterSlot)
exports.ghostty_render_state_get(state, enumValue('GhosttyRenderStateData', 'ROW_ITERATOR'), iterSlot)
const iterator = view().getUint32(iterSlot, true)

// 样式标志位的位号：从清单的 GhosttyStyleFlags packed 布局读
const flagBits = {}
for (const [name, bit] of Object.entries(types.GhosttyStyleFlags.bits)) {
  flagBits[name] = bit.lsb
}
const styleField = (field) => types.GhosttyStyle.fields[field]

function parseFlags(raw) {
  const out = {}
  for (const [name, lsb] of Object.entries(flagBits)) {
    out[name] = (raw & (1 << lsb)) !== 0
  }
  return out
}

function parseColor(ptr) {
  const tagLayout = types.GhosttyStyleColor.fields.tag
  const valueLayout = types.GhosttyStyleColor.fields.value
  const v = view()
  const tag = v.getUint8(ptr + tagLayout.offset)
  let value = null
  if (tag === enumValue('GhosttyStyleColorTag', 'PALETTE')) {
    value = v.getUint8(ptr + valueLayout.offset)
  } else if (tag === enumValue('GhosttyStyleColorTag', 'RGB')) {
    const base = ptr + valueLayout.offset
    value = [v.getUint8(base), v.getUint8(base + 1), v.getUint8(base + 2)]
  }
  return { tag, value }
}

const cellSlot = alloc(8)
const styleSlot = alloc(structSize('GhosttyStyle'))
const cpSlot = alloc(4)
const wideSlot = alloc(4)
const rows = []
let rowIndex = 0

while (exports.ghostty_render_state_row_iterator_next(iterator)) {
  const cellsSlot = alloc(structSize('GhosttyRenderStateRowCells'))
  exports.ghostty_render_state_row_cells_new(0, cellsSlot)
  const cellsStatus = exports.ghostty_render_state_row_get(
    iterator,
    enumValue('GhosttyRenderStateRowData', 'CELLS'),
    cellsSlot,
  )
  if (cellsStatus !== 0) throw new Error(`ghostty_render_state_row_get 失败：${cellsStatus}`)
  const cells = view().getUint32(cellsSlot, true)

  const outCells = []
  while (exports.ghostty_render_state_row_cells_next(cells)) {
    exports.ghostty_render_state_row_cells_get(
      cells,
      enumValue('GhosttyRenderStateRowCellsData', 'RAW'),
      cellSlot,
    )
    exports.ghostty_render_state_row_cells_get(
      cells,
      enumValue('GhosttyRenderStateRowCellsData', 'STYLE'),
      styleSlot,
    )
    const packed = view().getBigUint64(cellSlot, true)
    exports.ghostty_cell_get(packed, enumValue('GhosttyCellData', 'CODEPOINT'), cpSlot)
    exports.ghostty_cell_get(packed, enumValue('GhosttyCellData', 'WIDE'), wideSlot)

    const v = view()
    const wideRaw = v.getUint32(wideSlot, true)
    outCells.push({
      codepoint: v.getUint32(cpSlot, true),
      wide: ['NARROW', 'WIDE', 'SPACER_TAIL', 'SPACER_HEAD'][wideRaw] ?? `UNKNOWN(${wideRaw})`,
      style: {
        flags: parseFlags(v.getUint16(styleSlot + styleField('flags').offset, true)),
        fg: parseColor(styleSlot + styleField('fg_color').offset),
        bg: parseColor(styleSlot + styleField('bg_color').offset),
        underlineColor: parseColor(styleSlot + styleField('underline_color').offset),
      },
    })
  }
  exports.ghostty_render_state_row_cells_free(cells)
  free(cellsSlot)
  rows.push({ index: rowIndex, cells: outCells })
  rowIndex += 1
}

exports.ghostty_render_state_row_iterator_free(iterator)
free(iterSlot)
exports.ghostty_render_state_free(state)
free(stateSlot)
exports.ghostty_terminal_free(terminal)
free(terminalSlot)
free(cellSlot)
free(styleSlot)
free(cpSlot)
free(wideSlot)

const snapshot = {
  name: 'engine-contract-001',
  desc: '含 ANSI 颜色 / 粗体 / 宽字符 / 闪烁 / 下划线的字节流 → 引擎行数据快照',
  source: {
    library: LOCK.library,
    version: LOCK.version,
    sha256: LOCK.wasm.sha256,
    generator: 'scripts/dump-engine-snapshot.mjs（独立实现路径，不复用被测的绑定层）',
  },
  cols: COLS,
  rows: ROWS,
  stateCols,
  stateRows,
  input: INPUT,
  rowData: rows,
}

mkdirSync(dirname(OUT_FILE), { recursive: true })
writeFileSync(OUT_FILE, `${JSON.stringify(snapshot, null, 2)}\n`, 'utf8')
console.log(
  `[dump-engine-snapshot] 已写入 ${OUT_FILE}\n` +
    `  ${stateCols}×${stateRows} · ${rows.length} 行 · ` +
    `${rows.reduce((n, r) => n + r.cells.length, 0)} 个单元格`,
)
