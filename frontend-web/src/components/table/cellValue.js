// 单元格值的显示 / 类型推断（与数据源无关，{t,v} 是通用编码）。
export const LONG_TEXT_THRESHOLD = 15

export function isNullCell(cell) {
  return !!cell && cell.t === 'n'
}

export function isBlobCell(cell) {
  return !!cell && cell.t === 'b'
}

export function displayCell(cell) {
  if (!cell) return ''
  if (cell.t === 'n') return 'NULL'
  if (cell.t === 'b') return `BLOB[${String(cell.v || '').length / 2}B]`
  return String(cell.v ?? '')
}

export function isLongText(cell) {
  return !!cell && cell.t !== 'b' && displayCell(cell).length > LONG_TEXT_THRESHOLD
}

// 列类型（PRAGMA/驱动的 type 字符串）→ 输入解析类别。
export function numericKind(type, cell) {
  if (cell && (cell.t === 'i' || cell.t === 'f')) return cell.t
  const upper = String(type || '').toUpperCase()
  if (upper.includes('INT')) return 'i'
  if (upper.includes('REAL') || upper.includes('FLOA') || upper.includes('DOUB')) return 'f'
  return 's'
}

/**
 * 输入文本 → {t,v}；不合法返回 null。
 * 「设为 NULL」只能走显式的独立动作：输入 "NULL" 一律存成字符串。
 */
export function parseCellInput(cell, text, type) {
  if (cell && cell.t === 'n' && text === '') return { t: 'n', v: null }
  const kind = numericKind(type, cell)
  if (kind === 'i') {
    if (!/^-?\d+$/.test(text)) return null
    return { t: 'i', v: Number.parseInt(text, 10) }
  }
  if (kind === 'f') {
    const n = Number(text)
    if (!Number.isFinite(n)) return null
    return { t: 'f', v: n }
  }
  return { t: 's', v: text }
}
