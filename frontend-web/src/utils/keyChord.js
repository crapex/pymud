// 按键归一化与匹配（纯函数）。
// 身份用 event.code（物理键位）；白名单只放行 F1-F12 与小键盘区块。

const FUNCTION_KEYS = new Set(Array.from({ length: 12 }, (_, i) => `F${i + 1}`))
const NUMPAD_DIGITS = new Set(Array.from({ length: 10 }, (_, i) => `Numpad${i}`))
const NUMPAD_EXTRA = new Set(['NumpadAdd', 'NumpadSubtract', 'NumpadMultiply', 'NumpadDivide', 'NumpadEnter', 'NumpadDecimal'])
const ALLOWED = new Set([...FUNCTION_KEYS, ...NUMPAD_DIGITS, ...NUMPAD_EXTRA])

const CODE_ALIASES = new Map([
  ['NUMPADPLUS', 'NumpadAdd'], ['NUMPADMINUS', 'NumpadSubtract'],
])

const MOD_NAMES = new Set(['SHIFT', 'CTRL', 'CONTROL', 'ALT', 'OPTION', 'META', 'CMD', 'COMMAND', 'MOD'])

export function isAllowedKey(code) {
  return ALLOWED.has(code)
}

export function isPadNumpadCode(code) {
  return NUMPAD_DIGITS.has(code)
}

function normalizeCodeToken(token) {
  const raw = String(token || '').trim()
  if (!raw) return ''
  const upper = raw.toUpperCase()
  if (/^F([1-9]|1[0-2])$/.test(upper)) return 'F' + upper.slice(1)
  if (/^NUMPAD(ADD|SUBTRACT|MULTIPLY|DIVIDE|ENTER|DECIMAL|[0-9])$/.test(upper)) {
    const tail = upper.slice('NUMPAD'.length)
    if (/^[0-9]$/.test(tail)) return `Numpad${tail}`
    const map = { ADD: 'Add', SUBTRACT: 'Subtract', MULTIPLY: 'Multiply', DIVIDE: 'Divide', ENTER: 'Enter', DECIMAL: 'Decimal' }
    return `Numpad${map[tail] || tail}`
  }
  return CODE_ALIASES.get(upper) || raw
}

export function parseChord(spec, opts = {}) {
  if (typeof spec !== 'string' || !spec.trim()) return null
  const mac = !!opts.mac
  const parts = spec.split('+').map((s) => s.trim()).filter(Boolean)
  if (!parts.length) return null
  let ctrl = false, shift = false, alt = false, meta = false
  let code = ''
  for (const part of parts) {
    const upper = part.toUpperCase()
    if (MOD_NAMES.has(upper)) {
      if (upper === 'SHIFT') shift = true
      else if (upper === 'CTRL' || upper === 'CONTROL') ctrl = true
      else if (upper === 'ALT' || upper === 'OPTION') alt = true
      else if (upper === 'META' || upper === 'CMD' || upper === 'COMMAND') meta = true
      else if (upper === 'MOD') {
        if (mac) meta = true
        else ctrl = true
      }
      continue
    }
    if (code) return null
    code = normalizeCodeToken(part)
  }
  if (!code || !isAllowedKey(code)) return null
  // Mod 展开后不与同平台主键重复表达；但 Ctrl/Cmd 同时出现允许按字面保留? 不允许由白名单语义外处理。
  return { code, ctrl, shift, alt, meta }
}

export function chordFromEvent(event) {
  if (!event) return null
  return {
    code: String(event.code || ''),
    ctrl: !!event.ctrlKey,
    shift: !!event.shiftKey,
    alt: !!event.altKey,
    meta: !!event.metaKey,
  }
}

export function chordKey(chord) {
  if (!chord || !chord.code) return ''
  const parts = []
  if (chord.ctrl) parts.push('Ctrl')
  if (chord.alt) parts.push('Alt')
  if (chord.shift) parts.push('Shift')
  if (chord.meta) parts.push('Meta')
  parts.push(chord.code)
  return parts.join('+')
}

export function formatChord(chord, opts = {}) {
  if (!chord || !chord.code) return ''
  const mac = !!opts.mac
  const parts = []
  if (mac) {
    if (chord.ctrl) parts.push('Ctrl+')
    if (chord.alt) parts.push('⌥')
    if (chord.shift) parts.push('⇧')
    if (chord.meta) parts.push('⌘')
  } else {
    if (chord.ctrl) parts.push('Ctrl+')
    if (chord.alt) parts.push('Alt+')
    if (chord.shift) parts.push('Shift+')
    if (chord.meta) parts.push('Meta+')
  }
  let key = chord.code
  if (key.startsWith('Numpad')) key = 'Num ' + key.slice('Numpad'.length)
  return parts.join('') + key
}

export function matchChord(event, chord) {
  const e = chordFromEvent(event)
  if (!e || !chord) return false
  return e.code === chord.code && e.ctrl === !!chord.ctrl && e.shift === !!chord.shift && e.alt === !!chord.alt && e.meta === !!chord.meta
}
