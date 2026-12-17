// Stateful BLINK (SGR 5/6) mapper for terminal/DOM renderers.
//
// Store text keeps raw SGR 5/6; mapping happens at renderer boundaries only.
const SGR_RE = /\x1b\[([0-9;:]*)m/g

const STYLE_MAP = {
  xterm: {
    bold: { on: '\x1b[1m', off: '\x1b[22m' },
    italic: { on: '\x1b[3m', off: '\x1b[23m' },
    underline: { on: '\x1b[4m', off: '\x1b[24m' },
    // SGR 21 is double underline in xterm (and does not cancel bold).
    double_underline: { on: '\x1b[21m', off: '\x1b[24m' },
  },
  dom: {
    bold: { on: '\x1b[1m', off: '\x1b[22m' },
    italic: { on: '\x1b[3m', off: '\x1b[23m' },
    underline: { on: '\x1b[4m', off: '\x1b[24m' },
    // ansi_up treats 21 as bold-off and does not understand 4:2.
    double_underline: { on: '\x1b[4m', off: '\x1b[24m' },
  },
}

const STYLE_ORDER = ['bold', 'italic', 'underline', 'double_underline']

function normalizeStyleSet(styleSet) {
  const set = new Set(Array.isArray(styleSet) ? styleSet : [])
  return STYLE_ORDER.filter((name) => set.has(name))
}

function scanSgrFlags(raw) {
  const parts = raw === '' ? ['0'] : raw.split(';')
  const nums = []
  for (const part of parts) {
    if (part === '') { nums.push(0); continue }
    for (const piece of part.split(':')) {
      if (piece === '') { nums.push(0); continue }
      const n = Number(piece)
      if (Number.isFinite(n)) nums.push(n)
    }
  }
  let on = false
  let off = false
  let reset = false
  for (let i = 0; i < nums.length; i++) {
    const n = nums[i]
    // Extended color: 38;5;n / 48;5;n / 58;5;n consume index; 38;2;r;g;b consume 4 values.
    if (n === 38 || n === 48 || n === 58) {
      const mode = nums[i + 1]
      if (mode === 5) { i += 2; continue }
      if (mode === 2) { i += 4; continue }
      if (mode !== undefined) { i += 1; continue }
      continue
    }
    if (n === 0) reset = true
    else if (n === 5 || n === 6) on = true
    else if (n === 25) off = true
  }
  return { on, off, reset }
}

export function createBlinkMapper(styleSet = [], profile = 'xterm') {
  const styles = normalizeStyleSet(styleSet)
  const map = STYLE_MAP[profile] || STYLE_MAP.xterm
  let blinkOn = false

  const onSeq = () => styles.map((name) => map[name].on).join('')
  const offSeq = () => styles.map((name) => map[name].off).join('')

  function mapText(text) {
    const src = String(text ?? '')
    if (!src) return ''
    if (!styles.length) return src
    let out = ''
    let last = 0
    SGR_RE.lastIndex = 0
    let m
    while ((m = SGR_RE.exec(src))) {
      out += src.slice(last, m.index)
      const seq = m[0]
      const flags = scanSgrFlags(m[1])
      const hasBlinkOn = flags.on
      const hasBlinkOff = flags.off
      const hasReset = flags.reset

      if (hasReset) {
        blinkOn = false
        out += seq
      } else if (hasBlinkOff) {
        if (blinkOn) out += offSeq()
        blinkOn = false
        out += seq
      } else if (hasBlinkOn) {
        out += seq
        if (!blinkOn) {
          out += onSeq()
          blinkOn = true
        }
      } else {
        out += seq
      }
      last = m.index + seq.length
    }
    out += src.slice(last)
    return out
  }

  mapText.reset = () => { blinkOn = false }
  mapText.isActive = () => blinkOn
  return mapText
}
