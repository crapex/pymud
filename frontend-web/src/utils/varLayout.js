// 对象列表 / 变量列表排版（session_view 的 kind=obj_list / kind var_list）。
// 后端只推语义数据（title / items / vars），居中、列槽、折行全在这里按本地终端列数算。
//
// var_list 的算法忠实复刻后端原 buildDisplayLines（已迁走）：
// - simple 组按列槽排布：超长值只「溢出列槽」，不折行不独占；「下一处判定」把
//   cursor 推到下一个够宽的列位起点，让后续变量仍从列位开始；
//   唯一有意偏离旧后端的地方：列位被溢出值占满时换行（旧后端此处没有兜底，
//   会把下一个变量紧贴到行尾、既不换行也不对齐任何列位）；
// - complex 组按类型逐个独占成块：宽度够单行，不够才按 dict / list / 其它展开；
// - splitByPrintableWidth 的切分语义是「显示宽度 >= 上限时切一刀（含触发字符）」。
import { displayWidth } from './textWidthCorrection.js'
import { helpWidth } from './helpLayout.js'

const MIN_MARGIN = 4
const VALUE_WIDTH = 20 // 列槽的标称值宽：超过只溢出，不是折行阈值

// displayWidth 遇控制符返回 -1，而 Python 侧 DStr.__len__ 兜底为 0：
// 宽度计算统一在这里兜底，别在各处散落 Math.max。
function textWidth(s) {
  return Math.max(0, displayWidth(s))
}

// 按显示宽度右 / 左对齐。不能用 padStart/padEnd：那是按字符数，中文会错位。
function rjust(s, w) {
  const pad = w - textWidth(s)
  return pad > 0 ? ' '.repeat(pad) + s : s
}

function ljust(s, w) {
  const pad = w - textWidth(s)
  return pad > 0 ? s + ' '.repeat(pad) : s
}

// 复刻后端 splitByPrintableWidth：从左往右逐字符试，
// 显示宽度 >= printable_length 时切一刀（切点含触发该宽度的那个字符）。
// 按码位切（Array.from），与 Python 的按字符切一致，免得把 emoji 劈成两半。
function splitByPrintableWidth(str, printableLength) {
  const chars = Array.from(str)
  const out = []
  let startIndex = 0
  let remain = false
  for (let idx = 1; idx < chars.length; idx++) {
    remain = true
    const chunk = chars.slice(startIndex, idx).join('')
    if (textWidth(chunk) >= printableLength) {
      out.push(chunk)
      startIndex = idx
      remain = false
    }
  }
  if (remain) out.push(chars.slice(startIndex).join(''))
  return out
}

function byName(a, b) {
  const x = String(a?.name ?? '')
  const y = String(b?.name ?? '')
  return x < y ? -1 : x > y ? 1 : 0
}

// 裸 key：载荷的 key 字段（= str(key)），只用于算列宽，绝不显示。
// 老载荷没有该字段时回退到 name（= repr(key)）。
function rawKeyOf(v) {
  return typeof v?.key === 'string' ? v.key : String(v?.name ?? '')
}

/**
 * 对象列表（kind=obj_list）：空行 + 居中标题线 + 每项缩进 2 空格一行 + 底线。
 * 原后端在标题行前还有一个空行（writetobuffer("", newline=True)），保留。
 */
export function renderObjList(view, cols) {
  const width = helpWidth(cols)
  const title = String(view?.title ?? '')
  // displayWidth 对含控制符的串返回 -1，兜到 0 免得 repeat 负数抛错。
  const titleWidth = Math.max(0, displayWidth(title))
  const left = Math.max(0, Math.floor((width - titleWidth) / 2))
  const right = Math.max(0, width - titleWidth - left)
  const items = Array.isArray(view?.items) ? view.items : []
  let text = `\n${'='.repeat(left)}${title}${'='.repeat(right)}\n`
  for (const item of items) text += `  ${item}\n`
  return `${text}${'='.repeat(width)}\n`
}

/** dict 子项形如 {key, repr}；list 子项是裸字符串。 */
function isDictItem(it) {
  return Boolean(it) && typeof it === 'object' && typeof it.key === 'string'
}

/**
 * 变量列表（kind var_list）：标题行 + simple 列槽组 + complex 独占组 + 底线。
 * 常量与公式照搬原 buildDisplayLines：KEY_WIDTH 由 **裸 key** 的最大显示宽度
 * 四舍五入到 4 的倍数再 +4；totalWidth = 本地列数 - 2。
 */
export function renderVarList(view, cols) {
  const totalWidth = helpWidth(cols)
  const title = String(view?.title ?? '')
  const rawVars = Array.isArray(view?.vars) ? view.vars : []
  const vars = rawVars.filter((v) => v && typeof v === 'object')

  // KEY_WIDTH 按 **裸 key** 的宽度算，与旧后端 getMaxLength(vars.keys()) 同口径。
  // 若按 repr(key)（name）算会宽 2 列 → 列位整体偏移 → 超宽值与后面的变量重叠。
  const maxKeyWidth = vars.reduce((m, v) => Math.max(m, textWidth(rawKeyOf(v))), 0)
  const KEY_WIDTH = Math.floor(maxKeyWidth / 4) * 4 + 4
  const VAR_WIDTH = KEY_WIDTH + 3 + VALUE_WIDTH
  const varsPerLine = Math.floor(totalWidth / VAR_WIDTH)

  const lines = []

  // 标题行：按显示宽度居中（原后端用 len(title)，中文会偏 —— 口径统一到显示宽度）。
  const titleWidth = Math.max(0, displayWidth(title))
  const titleLeft = Math.max(0, Math.floor((totalWidth - titleWidth) / 2))
  const titleRight = Math.max(0, totalWidth - titleWidth - titleLeft)
  lines.push(`${'='.repeat(titleLeft)}${title}${'='.repeat(titleRight)}`)

  // 分组按 complex 标记（后端已按类型判定），各组按 name（= repr(key)）排序。
  const simple = vars.filter((v) => !v.complex).sort(byName)
  const complex = vars.filter((v) => v.complex).sort(byName)

  const leftMargin = Math.min(
    MIN_MARGIN,
    Math.floor((totalWidth - varsPerLine * VAR_WIDTH) / 2),
  )
  const rightMargin = Math.min(
    leftMargin,
    totalWidth - varsPerLine * VAR_WIDTH - leftMargin,
  )

  // ── simple 组：列槽排布 ──
  let line = ' '.repeat(leftMargin)
  let cursor = leftMargin
  let varCount = 0
  // 本行列位已被前面的溢出值占满 → 下一个变量换到下一行（否则会紧贴行尾、不对齐任何列位）
  let lineFull = false

  for (const v of simple) {
    const name = String(v.name ?? '')
    const label =
      textWidth(name) <= KEY_WIDTH
        ? rjust(name, KEY_WIDTH)
        : rjust(name, KEY_WIDTH + VAR_WIDTH) // key 显示宽度超 KEY_WIDTH 时用更宽的槽
    const varDisplay = `${label} = ${String(v.repr ?? '')}`
    const varWidth = textWidth(varDisplay)

    if (lineFull || cursor + varWidth > totalWidth || varCount >= varsPerLine) {
      lines.push(line)
      line = ' '.repeat(leftMargin)
      cursor = leftMargin
      varCount = 0
      lineFull = false
    }

    line += varDisplay
    cursor += varWidth
    varCount += 1

    // 下一处判定：向后找下一个够宽的列位起点，把 cursor 推过去 ——
    // 这样前一个值溢出占掉的列位不会让后面的变量紧贴上来，仍对齐在列位上。
    let slotFound = false
    for (let x = varsPerLine; x >= 1; x--) {
      const nextStart = leftMargin + (varsPerLine - x) * VAR_WIDTH
      if (cursor < nextStart) {
        line += ' '.repeat(nextStart - cursor)
        cursor = nextStart
        if (varsPerLine - x > varCount) varCount = varsPerLine - x
        slotFound = true
        break
      }
    }
    // 溢出值已越过本行所有列位 → 本行列位耗尽，下一个变量换行（对齐下一行第一个列位）。
    // 旧后端 buildDisplayLines 在这里没有兜底，会把下一个变量紧贴到行尾。
    if (!slotFound) lineFull = true
  }
  if (cursor > leftMargin) lines.push(line)

  // ── complex 组：逐个独占成块 ──
  const allowLen = totalWidth - leftMargin - KEY_WIDTH - 3 - rightMargin

  for (const v of complex) {
    const name = rjust(String(v.name ?? ''), KEY_WIDTH)
    const value = String(v.repr ?? '')
    let cur = `${' '.repeat(leftMargin)}${name} = `

    if (textWidth(value) <= allowLen) {
      // 宽度够 → 单行。key 用 repr（str key 带引号），与 simple 分支统一。
      lines.push(cur + value)
      continue
    }

    const items = Array.isArray(v.items) ? v.items : null
    if (!items) {
      // 其它 complex（set / 元组 / dataclass…）：repr 按显示宽度切段，
      // 每段一行，续行对齐到值列起点。
      for (const chunk of splitByPrintableWidth(value, allowLen)) {
        cur += chunk
        lines.push(cur)
        cur = ' '.repeat(leftMargin + KEY_WIDTH + 3)
      }
      continue
    }

    // 空 items 从值形态判（{} vs []），非空按子项结构判（dict 项带 key 字段）。
    const isDict = items.length === 0 ? !/^\s*\[/.test(value) : items.every(isDictItem)
    const indent = leftMargin + KEY_WIDTH + 4

    if (isDict) {
      // dict 展开：{ / 每子项一行 / }，子项 key 按其 repr 显示宽度左对齐补齐。
      // max_len 用裸子键宽（raw_key，对齐旧后端 getMaxLength(value.keys())），
      // 老载荷没有 raw_key 时回退到子项 key（= repr(子键)）。
      const maxLen = items.reduce(
        (m, it) => Math.max(m, textWidth(String(it?.raw_key ?? it?.key ?? ''))),
        0,
      )
      cur += '{'
      lines.push(cur)
      cur = ' '.repeat(indent)
      for (const it of items) {
        const sub = `${String(it?.repr ?? '')},`
        const allowSub = allowLen - maxLen - 4
        if (textWidth(sub) > allowSub) {
          cur += `${ljust(String(it?.key ?? ''), maxLen)}: `
          for (const chunk of splitByPrintableWidth(sub, allowSub)) {
            cur += chunk
            lines.push(cur)
            cur = ' '.repeat(leftMargin + KEY_WIDTH + 4 + maxLen + 2)
          }
          cur = ' '.repeat(indent)
        } else {
          cur += `${ljust(String(it?.key ?? ''), maxLen)}: ${sub}`
          lines.push(cur)
          cur = ' '.repeat(indent)
        }
      }
      lines.push(`${cur.slice(0, -1)}}`)
    } else {
      // list：每个元素一行，缩进到值列，末行去尾逗号补 ]。
      cur += '['
      for (const item of items) {
        cur += `${String(item ?? '')},`
        lines.push(cur)
        cur = ' '.repeat(indent)
      }
      lines.push(`${cur.slice(0, -1)}]`)
    }
  }

  // 底线
  lines.push('='.repeat(totalWidth))
  return `${lines.join('\n')}\n`
}
