// 回放渲染纯函数：item → 伪事件 → 行记录；时间戳前缀；原始视图显形；连接事件行；导出序列化。
//
// **本模块是数据层**（M6 / 专文 §7.6）：只做「录制数据 → 行文本」的加工，
// **不含任何终端语义** ——
//   · **不做宽度矫正 / 不补字符**（v1 的 `utils/textWidthCorrection.js` 一整套
//     都不要了）：宽度由「码位替换层」（`width/replace.ts`，1:1 替换）在**写入
//     引擎前**处理，制表由引擎自己展开（专文 §7.2.4(3) / §7.2.5）；
//   · **不算折行 / 不推进行号**（v1 的 `utils/terminalAdvance.js` 的 `advance`）：
//     物理行由行来源层（`terminal/source/rowsource.ts`）按**引擎口径**排，
//     与实时终端同一条路径；
//   · **不引 xterm**：回放宿主已换成新引擎（`terminal/view/mount.ts`）。
//
// 复用实时渲染链（`composables/useMudSocket.js` 的 `toLineRecords`）：
// /events 的 item {seq, ts, kind, payload} 包成 {type:'session_text', seq, raw_data} 即可。
import { normalizeTriggered } from './triggerMarks.js'

// 时间戳前缀样式：只改前景色、不发 ESC[0m —— SGR 状态跨 write 延续，
// reset 会清掉上一条未闭合的颜色/粗体，导致回放与实时不一致。
export const ANSI_STAMP = '\x1b[38;5;244m'
export const ANSI_STAMP_END = '\x1b[39m'

// ⚠️ **D31（2026-12-24）**：行首的「触发标记槽」已**整体移除** ——
//   触发标记改成**渲染层装饰**（画在**最后一列**，与实时终端同一条路径：
//   `terminal/view/triggerMark.ts` 的 `markColumn` + 宿主的 `RowMark`）。
//   → 文本里不再有 ⚡ / 等宽空格 → 所有行的正文都从第 0 列开始，
//     回放页与实时终端的正文起始列也**一致**了。

// 去 ANSI：OSC / CSI / 两字节转义（与后端 persistence/export.py 同口径）
const ANSI_RE = /\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[@-Z\\-_]/g

/** 去掉 ANSI 转义序列，只留可见文本。 */
export function stripAnsi(text) {
  return String(text ?? '').replace(ANSI_RE, '')
}

/** 把 Trace item 包成实时渲染链认得的伪事件。 */
export function pseudoEvent(item) {
  return {
    type: 'session_text',
    seq: typeof item?.seq === 'number' ? item.seq : null,
    raw_data: JSON.stringify(item?.payload ?? {}),
  }
}

/** 搜索框里的 ANSI 转义写法归一：\e / \x1b / ␛ → 真实 ESC。 */
export function normalizeAnsiQuery(query) {
  return String(query ?? '').replace(/\\e|\\x1b|␛/gi, '\x1b')
}

// 原始视图显形：不可见控制字符映射到 Unicode Control Pictures（ESC → ␛，DEL → ␡）；
// \t \n \r 保留（换行与制表语义不变）。
const RAW_VIEW_RE = /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/g

/** 原始视图：把控制字符显形为可见符号。 */
export function escapeControl(text) {
  return String(text ?? '').replace(RAW_VIEW_RE, (ch) => {
    const code = ch.charCodeAt(0)
    if (code === 0x7f) return '␡'
    return String.fromCodePoint(0x2400 + code)
  })
}

function pad(value, width = 2) {
  return String(value).padStart(width, '0')
}

/** 时间戳 → 本地时区分量；非法时间返回 null。 */
export function localParts(ts) {
  const d = ts instanceof Date ? ts : new Date(ts)
  if (Number.isNaN(d.getTime())) return null
  return {
    dateKey: `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`,
    dateText: `${pad(d.getMonth() + 1)}-${pad(d.getDate())}`,
    timeText: `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}.${pad(d.getMilliseconds(), 3)}`,
  }
}

/**
 * 时间戳前缀（带暗灰样式）。
 * @param {string} ts ISO8601 时间串
 * @param {{precision?: 'ms'|'s'|'off', prevDateKey?: string|null}} opts
 * @returns {{prefix: string, dateKey: string|null}} dateKey 需传给同批下一条做跨天判断
 */
export function timestampPrefix(ts, opts = {}) {
  const { precision = 'ms', prevDateKey = null } = opts
  if (!precision || precision === 'off') return { prefix: '', dateKey: prevDateKey }
  const parts = localParts(ts)
  if (!parts) return { prefix: '', dateKey: prevDateKey }
  const time = precision === 's' ? parts.timeText.slice(0, 8) : parts.timeText
  // 首条或跨天：补 MM-DD，便于知道是哪一天
  const showDate = !prevDateKey || prevDateKey !== parts.dateKey
  const label = showDate ? `${parts.dateText} ${time}` : time
  return { prefix: `${ANSI_STAMP}[${label}]${ANSI_STAMP_END} `, dateKey: parts.dateKey }
}

function valueText(value) {
  if (value === undefined) return '?'
  if (value === null) return 'null'
  if (typeof value === 'object') {
    try {
      return JSON.stringify(value)
    } catch {
      return String(value)
    }
  }
  return String(value)
}

/** 连接 / 断开事件 → 一行 info 风格文本（实时终端不显示这两类，回放专用）。 */
export function connectionLine(item, styles = {}) {
  const payload = item?.payload ?? {}
  const style = styles.info_style || ''
  const clear = style ? (styles.clr_style || '') : ''
  let body = ''
  if (item?.kind === 'connection_opened') {
    const parts = []
    if (payload.local_addr) parts.push(`local=${payload.local_addr}`)
    if (payload.proxy) parts.push(`proxy=${payload.proxy}`)
    body = `〔连接〕${parts.join(' ')}`
  } else {
    const reason = payload.reason ?? ''
    const clean = !!payload.clean
    body = `〔断开〕reason=${reason} clean=${clean ? 'true' : 'false'}`
  }
  return `${style}${body}${clear}\n`
}

/** 命名 Logger 日志 → 单条回放行文本（含 logger / 批次标签，正文保留原样 ANSI）。 */
export function loggerLine(item) {
  const payload = item?.payload ?? {}
  const logger = String(payload.logger ?? '')
  const run = payload.run ? `@${payload.run}` : ''
  const content = String(payload.content ?? '')
  const line = `[${logger}${run}] ${content}`
  return line.endsWith('\n') ? line : `${line}\n`
}

/**
 * items → 可直接写入引擎的行记录数组。
 *
 * 每行文本 = 时间戳前缀 + 正文。
 *
 * ⚠️ **D31**：行首**不再**有「触发标记槽」—— 触发标记改成**渲染层装饰**
 *   （画在最后一列，与实时终端同一条路径）→ 文本里没有 ⚡、也没有占位空格。
 *
 * @param {Array} items /events 的 item 列表（seq 升序）
 * @param {object} styles 回放 styles（frameConfig 的副本；echo_input 默认 true）
 * @param {object} opts { tabstop, cols, timestamps: 'ms'|'s'|'off', rawView }
 * @param {Function} renderEvents 实时渲染函数（toLineRecords）
 * @returns {Array<{text, seq, raw, segments, triggered, ts, kind}>}
 */
export function renderReplayItems(items, styles = {}, opts = {}, renderEvents) {
  const list = Array.isArray(items) ? items : []
  const tabstop = opts.tabstop > 0 ? opts.tabstop : 8
  const cols = opts.cols > 0 ? opts.cols : 80
  const precision = opts.timestamps ?? 'ms'
  const rawView = !!opts.rawView
  let prevDateKey = null
  const out = []

  for (const item of list) {
    if (!item) continue
    const isConnection = item.kind === 'connection_opened' || item.kind === 'connection_closed'
    const isLogger = item.kind === 'logger_log'
    let records = []
    if (isLogger) {
      records = [{ text: loggerLine(item), seq: item.seq ?? null, raw: null, segments: null, triggered: [] }]
    } else if (isConnection) {
      records = [{ text: connectionLine(item, styles), seq: item.seq ?? null, raw: null, segments: null, triggered: [] }]
    } else if (typeof renderEvents === 'function') {
      records = renderEvents([pseudoEvent(item)], styles, { tabstop, cols })
    }
    if (!records || !records.length) continue

    const stamp = timestampPrefix(item.ts, { precision, prevDateKey })
    prevDateKey = stamp.dateKey
    for (const rec of records) {
      const content = rawView ? escapeControl(rec.text ?? '') : String(rec.text ?? '')
      // ⚠️ **D31**：不再拼行首标记槽（触发行 / 普通行都一样）→ 正文从第 0 列开始。
      const triggered = normalizeTriggered(rec.triggered)
      out.push({
        text: stamp.prefix + content,
        seq: rec.seq ?? item.seq ?? null,
        raw: rec.raw ?? null,
        segments: rec.segments ?? null,
        triggered,
        ts: item.ts ?? null,
        kind: item.kind ?? null,
      })
    }
  }
  return out
}

/**
 * 单条 item 的可搜索文本（不依赖渲染）。
 * mode='text'：去 ANSI 的可见文本；mode='raw'：server_text 用含 ANSI 的 raw，其余退回可见文本。
 */
export function itemSearchText(item, mode = 'text', styles = {}) {
  const p = item?.payload ?? {}
  const kind = item?.kind
  if (kind === 'logger_log') {
    const text = `${p.logger ?? ''} ${p.run ?? ''} ${p.content ?? ''}`.trim()
    return mode === 'raw' ? text : stripAnsi(text)
  }
  if (mode === 'raw' && kind === 'server_text') return String(p.raw ?? '')
  if (kind === 'server_text') {
    if (p.plain != null) return String(p.plain)
    return stripAnsi(String(p.raw ?? ''))
  }
  if (kind === 'info') return `${p.caption ?? ''} ${p.message ?? ''}`.trim()
  if (kind === 'client_input') return String(p.text ?? '')
  if (kind === 'watcher_fired') {
    return `${p.watcher_id ?? ''} ${p.key ?? ''} ${p.condition ?? ''}`.trim()
  }
  if (kind === 'connection_opened') {
    return [p.local_addr ?? '', p.proxy ?? ''].filter(Boolean).join(' ')
  }
  if (kind === 'connection_closed') return String(p.reason ?? '')
  if (kind === 'server_gmcp') {
    return `${p.name ?? ''} ${valueText(p.data)}`.trim()
  }
  if (kind === 'server_msdp' || kind === 'server_mssp') {
    // 组合对象载荷：data 是整条子协商的全部数据（对象 → JSON 文本）
    return valueText(p.data ?? {})
  }
  return JSON.stringify(p)
}

/**
 * 在已载入 items 中搜索；返回命中 seq 数组（按载入顺序）。
 * @param {string} query 搜索词（ANSI 模式下会把 \e / ␛ 归一为真实 ESC）
 * @param {'text'|'raw'} mode
 */
export function searchLoadedItems(items, query, mode = 'text') {
  const raw = String(query ?? '')
  if (!raw) return []
  const needle = mode === 'raw' ? normalizeAnsiQuery(raw) : raw.toLowerCase()
  if (!needle) return []
  const hits = []
  for (const item of Array.isArray(items) ? items : []) {
    if (!item) continue
    const haystack = itemSearchText(item, mode)
    const target = mode === 'raw' ? haystack : haystack.toLowerCase()
    if (target.includes(needle)) hits.push(item.seq)
  }
  return hits
}

/**
 * 把已载入 items 序列化为导出文本，与后端 persistence/export.py 同格式。
 * @param {'ansi'|'txt'|'json'} format
 */
export function renderExport(items, format) {
  const list = Array.isArray(items) ? items : []
  if (format === 'json') return JSON.stringify(list, null, 2)
  if (format === 'ansi') return list.map(itemToAnsiText).join('')
  return list.map(itemToPlainText).join('')
}

/** 单条 item → 保留 ANSI 的文本。 */
export function itemToAnsiText(item) {
  const kind = item?.kind
  const p = item?.payload ?? {}
  if (kind === 'server_text') return String(p.raw ?? '')
  if (kind === 'client_input') return `${p.text ?? ''}\n`
  if (kind === 'info') {
    const title = p.caption ? `〔${p.caption}〕` : ''
    return `${title}${p.message ?? ''}\n`
  }
  if (kind === 'server_gmcp') {
    return `〔GMCP〕${p.name ?? ''}: ${valueText(p.data)}\n`
  }
  if (kind === 'server_msdp' || kind === 'server_mssp') {
    // 组合对象载荷：整个 data 字典转成 JSON 整块显示
    const prefix = kind === 'server_msdp' ? 'MSDP' : 'MSSP'
    return `〔${prefix}〕${valueText(p.data ?? {})}\n`
  }
  if (kind === 'watcher_fired') {
    const group = p.group ? `[${p.group}] ` : ''
    const delta = p.delta === null || p.delta === undefined ? '' : ` (${p.delta})`
    return `〔WATCHER〕${group}${p.watcher_id ?? '?'} ${p.key ?? '?'} ${p.change ?? ''} `
      + `${valueText(p.old_value)}→${valueText(p.new_value)}${delta}\n`
  }
  if (kind === 'connection_opened') {
    const parts = []
    if (p.local_addr) parts.push(`local=${p.local_addr}`)
    if (p.proxy) parts.push(`proxy=${p.proxy}`)
    return `〔连接〕${parts.join(' ')}\n`
  }
  if (kind === 'connection_closed') {
    return `〔断开〕reason=${p.reason ?? ''} clean=${p.clean ? 'true' : 'false'}\n`
  }
  if (kind === 'logger_log') {
    const content = String(p.content ?? '')
    return content.endsWith('\n') ? content : `${content}\n`
  }
  return `${JSON.stringify(p)}\n`
}

/** 单条 item → 去 ANSI 的可见文本。 */
export function itemToPlainText(item) {
  const p = item?.payload ?? {}
  if (item?.kind === 'server_text' && p.plain != null) return String(p.plain)
  return stripAnsi(itemToAnsiText(item))
}
