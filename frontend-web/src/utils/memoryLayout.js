// #mem 内存监控报告排版（session_view 的 kind=memory_report）。
// 后端只推语义数据（subcommand + 数值 / 位置），标题居中、列对齐、路径裁切
// 全在前端按本地终端列数计算（与 help / var / trigger_test 同口径）。
import { displayWidth } from './displayWidth.js'
import { helpWidth } from './helpLayout.js'

const YELLOW = '\x1b[33m'
const RED = '\x1b[31m'
const RESET = '\x1b[0m'

function textWidth(s) {
  return Math.max(0, displayWidth(String(s ?? '')))
}

function padStart(s, width) {
  const text = String(s ?? '')
  const pad = width - textWidth(text)
  return pad > 0 ? ' '.repeat(pad) + text : text
}

function padEnd(s, width) {
  const text = String(s ?? '')
  const pad = width - textWidth(text)
  return pad > 0 ? text + ' '.repeat(pad) : text
}

function clipRight(s, maxWidth) {
  const text = String(s ?? '')
  if (maxWidth <= 0) return ''
  if (textWidth(text) <= maxWidth) return text
  if (maxWidth <= 1) return '…'
  const chars = Array.from(text)
  let out = ''
  let used = 0
  for (const ch of chars) {
    const w = textWidth(ch)
    if (used + w > maxWidth - 1) break
    out += ch
    used += w
  }
  return `${out}…`
}

// 左侧裁切（保留尾部）：路径尾巴通常比前缀更有鉴别力。
function clipLeft(s, maxWidth) {
  const text = String(s ?? '')
  if (maxWidth <= 0) return ''
  if (textWidth(text) <= maxWidth) return text
  if (maxWidth <= 1) return '…'
  const chars = Array.from(text)
  let used = 1 // 省略号占 1 列
  const picked = []
  for (let i = chars.length - 1; i >= 0; i--) {
    const w = textWidth(chars[i])
    if (used + w > maxWidth) break
    picked.unshift(chars[i])
    used += w
  }
  return `…${picked.join('')}`
}

function fitLine(line, width) {
  return clipRight(line, width)
}

function paint(color, text) {
  return text ? `${color}${text}${RESET}` : ''
}

function formatMib(bytes) {
  const n = Number(bytes)
  if (!Number.isFinite(n)) return '? MiB'
  return `${(n / 1048576).toFixed(1)} MiB`
}

function formatSignedMib(bytes) {
  const n = Number(bytes)
  if (!Number.isFinite(n)) return '? MiB'
  const value = n / 1048576
  const sign = value >= 0 ? '+' : ''
  return `${sign}${value.toFixed(2)} MiB`
}

function formatBaseline(ts) {
  if (ts === null || ts === undefined || ts === '') return '-'
  const value = Number(ts)
  if (!Number.isFinite(value) || value <= 0) return '-'
  const date = new Date(value * 1000)
  if (Number.isNaN(date.getTime())) return '-'
  const p = (n) => String(n).padStart(2, '0')
  return (
    `${date.getFullYear()}-${p(date.getMonth() + 1)}-${p(date.getDate())} ` +
    `${p(date.getHours())}:${p(date.getMinutes())}:${p(date.getSeconds())}`
  )
}

function frameTitle(caption, width) {
  let title = String(caption ?? '')
  if (textWidth(title) > width) title = clipRight(title, width)
  const titleWidth = textWidth(title)
  const left = Math.max(0, Math.floor((width - titleWidth) / 2))
  const right = Math.max(0, width - titleWidth - left)
  return `${'='.repeat(left)}${title}${'='.repeat(right)}`
}

function renderPanel(caption, width, bodyLines) {
  const lines = [frameTitle(caption, width), ...bodyLines, '='.repeat(width)]
  return `${lines.join('\n')}\n`
}

function formatLocation(item, maxWidth) {
  const category = String(item?.category ?? '')
  const path = String(item?.path ?? '')
  const line = Number(item?.line ?? 0) || 0
  const prefix = category ? `[${category}] ` : ''
  const suffix = line > 0 ? `, Line ${line}` : ''
  if (!path) return clipRight(`${prefix}${suffix}`, maxWidth)

  const full = `${prefix}${path}${suffix}`
  if (textWidth(full) <= maxWidth) return full

  const fixed = textWidth(prefix) + textWidth(suffix)
  const budget = maxWidth - fixed
  if (budget < 2) return clipLeft(full, maxWidth)
  return `${prefix}${clipLeft(path, budget)}${suffix}`
}

function statRows(items, width, withDiff) {
  const rows = Array.isArray(items)
    ? items.filter((it) => it && typeof it === 'object')
    : []
  if (!rows.length) return []

  if (withDiff) {
    const parts = rows.map((it) => {
      const count = String(it.count ?? 0)
      const countDiff = Number(it.count_diff ?? 0) || 0
      const countText = `${count}(${countDiff >= 0 ? '+' : ''}${countDiff})`
      const sizeText = `${formatMib(it.size)}(${formatSignedMib(it.size_diff ?? 0)})`
      return { countText, sizeText }
    })
    const countW = Math.max(6, ...parts.map((p) => textWidth(p.countText)))
    const sizeW = Math.max(10, ...parts.map((p) => textWidth(p.sizeText)))
    return rows.map((it, index) => {
      const part = parts[index]
      const prefix = `  ${padStart(part.countText, countW)}  ${padStart(part.sizeText, sizeW)}  `
      if (textWidth(prefix) >= width) {
        return clipRight(`  ${part.countText} ${part.sizeText}`, width)
      }
      return fitLine(
        `${prefix}${formatLocation(it, width - textWidth(prefix))}`,
        width,
      )
    })
  }

  const countW = Math.max(
    6,
    ...rows.map((it) => textWidth(String(it.count ?? 0))),
  )
  const sizeW = Math.max(10, ...rows.map((it) => textWidth(formatMib(it.size))))
  return rows.map((it) => {
    const prefix = `  ${padStart(String(it.count ?? 0), countW)}  ${padStart(formatMib(it.size), sizeW)}  `
    if (textWidth(prefix) >= width) {
      return clipRight(`  ${it.count ?? 0} ${formatMib(it.size)}`, width)
    }
    return fitLine(
      `${prefix}${formatLocation(it, width - textWidth(prefix))}`,
      width,
    )
  })
}

function labelValueRows(rows, width) {
  const labelW = Math.max(...rows.map(([label]) => textWidth(label)))
  return rows.map(([label, value]) =>
    fitLine(`  ${padEnd(label, labelW)}  ${value}`, width),
  )
}

function renderNotice(view) {
  const message = String(view?.message ?? '')
  const level = view?.level === 'warning' || view?.level === 'error' ? view.level : 'info'
  const color = level === 'error' ? RED : level === 'warning' ? YELLOW : null
  return (
    message
      .split('\n')
      .map((line) => {
        const text = `〔MEMORY〕${line}`
        return color ? paint(color, text) : text
      })
      .join('\n') + '\n'
  )
}

function renderTop(view, width) {
  const items = Array.isArray(view?.items) ? view.items : []
  const limit = Number(view?.limit) || items.length || 5
  const rows = statRows(items, width, false)
  return renderPanel(
    ` 内存监控 · 当前占用 Top ${limit} `,
    width,
    rows.length ? rows : ['  没有可显示的分配记录。'],
  )
}

function renderDiff(view, width) {
  const items = Array.isArray(view?.items) ? view.items : []
  const limit = Number(view?.limit) || items.length || 5
  const rows = statRows(items, width, true)
  return renderPanel(
    ` 内存监控 · 基线对比 Top ${limit} `,
    width,
    rows.length ? rows : ['  相对基线未观测到内存增长。'],
  )
}

function renderStatus(view, width) {
  const tracing = Boolean(view?.tracing)
  const rows = [
    ['状态', tracing ? '运行中' : '未启动'],
    ['统计维度', String(view?.mode ?? '-')],
  ]
  if (tracing) {
    rows.push(['栈帧深度', String(view?.nframe ?? '-')])
    rows.push(['当前内存', formatMib(view?.current_bytes ?? 0)])
    rows.push(['峰值内存', formatMib(view?.peak_bytes ?? 0)])
    rows.push(['基线时间', formatBaseline(view?.baseline_at)])
  } else {
    rows.push(['默认栈帧深度', String(view?.nframe ?? '-')])
  }
  return renderPanel(' 内存监控 · 状态 ', width, labelValueRows(rows, width))
}

function renderGc(view, width) {
  const rows = labelValueRows(
    [
      ['回收对象数', String(view?.collected ?? 0)],
      ['当前 GC 追踪对象数', String(view?.objects ?? 0)],
    ],
    width,
  )
  return renderPanel(' 内存监控 · 垃圾回收 ', width, rows)
}

function renderObjects(view, width) {
  const items = Array.isArray(view?.items)
    ? view.items.filter((it) => it && typeof it === 'object')
    : []
  let rows
  if (!items.length) {
    rows = ['  没有可显示的对象类型。']
  } else {
    const countW = Math.max(
      6,
      ...items.map((it) => textWidth(String(it.count ?? 0))),
    )
    rows = items.map((it) => {
      const prefix = `  ${padStart(String(it.count ?? 0), countW)}  `
      const name = String(it.name ?? '')
      return fitLine(
        `${prefix}${clipRight(name, Math.max(0, width - textWidth(prefix)))}`,
        width,
      )
    })
  }
  const limit = Number(view?.limit) || items.length || 20
  return renderPanel(` 内存监控 · 对象类型 Top ${limit} `, width, rows)
}

function renderRss(view, width) {
  let lines
  if (!view?.available || view?.rss_bytes === null || view?.rss_bytes === undefined) {
    lines = ['  当前平台无法读取进程 RSS。']
  } else {
    const suffix = view?.approximate ? '（非 Linux 平台，以峰值近似）' : ''
    lines = [fitLine(`  当前进程 RSS：${formatMib(view.rss_bytes)}${suffix}`, width)]
  }
  return renderPanel(' 内存监控 · RSS ', width, lines)
}

function renderSample(view, width) {
  const command = String(view?.command ?? '')
  const lines = [
    fitLine(`  命令：${command}`, width),
    fitLine(`  traced 内存变化：${formatSignedMib(view?.delta_bytes ?? 0)}`, width),
  ]
  if (view?.error) {
    lines.push(
      paint(
        YELLOW,
        fitLine(`  采样期间命令执行出错：${String(view.error)}`, width),
      ),
    )
  }
  const items = Array.isArray(view?.items) ? view.items : []
  if (!items.length) {
    lines.push('  未观测到内存增长。')
  } else {
    lines.push('  增长明细：')
    lines.push(...statRows(items, width, true))
  }
  return renderPanel(' 内存监控 · 命令行采样 ', width, lines)
}

// 导出渲染器（供 sessionView.js 注册表调用）；未知/畸形载荷返回空串。
export function renderMemoryReport(view, cols) {
  if (!view || typeof view !== 'object') return ''
  const width = helpWidth(cols)
  switch (view.subcommand) {
    case 'notice':
      return renderNotice(view)
    case 'top':
      return renderTop(view, width)
    case 'diff':
      return renderDiff(view, width)
    case 'status':
      return renderStatus(view, width)
    case 'gc':
      return renderGc(view, width)
    case 'objects':
      return renderObjects(view, width)
    case 'rss':
      return renderRss(view, width)
    case 'sample':
      return renderSample(view, width)
    default:
      return ''
  }
}
