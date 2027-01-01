// pymud WS 客户端：全局单例连接 + 下行帧 reducer。
// 协议见 src/pymud/ws/protocol.py（19 种帧，mud.* 前缀）。
// 其中 mud.session.close.request 由前端弹确认框，走 UI 回调，不进下行 reducer。
import { ElMessage } from 'element-plus'
import { useSessionStore } from '../stores/session.js'
import { useAuthStore } from '../stores/auth.js'
import { useConfigStore } from '../stores/config.js'
import { usePanelsStore } from '../stores/panels.js'
import { useResourceStore } from '../stores/resource.js'
import { useMessageDialogStore } from '../stores/messageDialog.js'
import { renderSessionView } from '../utils/sessionView.js'
import { STATUS_PROTOCOL_VERSION } from '../utils/statusPanel.js'
import { wsBase } from '../api/backend.js'
import { normalizeTriggered } from '../utils/triggerMarks.js'
import { buildCopyFrame, canSyncCopy } from '../utils/copySync.js'

// ── 连接单例 ────────────────────────────

export const RECONNECT_MS = 3000

// 单例连接：一条 WS 承载全部 session，session 由首帧 subscribe 绑定。
let socket = null
let socketToken = null
let reconnectTimer = null
let manualClose = false
// 单例 socket 的 UI 副作用由 Home 注册，不混入下行 reducer。
let closeRequestHandler = null
export function setCloseRequestHandler(fn) { closeRequestHandler = fn }

function handleCloseRequest(frame) {
  try {
    Promise.resolve(closeRequestHandler?.(frame)).catch((err) => {
      console.error('关闭确认请求处理失败：', err)
    })
  } catch (err) {
    console.error('关闭确认请求处理失败：', err)
  }
}

export function mudSocketUrl(token = null) {
  const scheme = location.protocol === 'https:' ? 'wss' : 'ws'
  const remote = wsBase()
  // host 为空时保持本地逻辑逐字符不变（相对到当前站点）
  const url = remote
    ? `${remote}/api/v1/pymud/ws`
    : `${scheme}://${location.host}/api/v1/pymud/ws`
  return token ? `${url}?token=${encodeURIComponent(token)}` : url
}

// ── 排版 ───────────────────────────────

/**
 * 信息类内容统一排版：{样式}〔标题〕正文{清除样式}\n。
 * info / warning / error 与 GMCP 广播共用。
 */
function formatInfoLine(caption, message, styleKey, styles) {
  const style = styles[styleKey] || ''
  const clear = style ? (styles.clr_style || '') : ''
  return `${style}${caption ? `〔${caption}〕` : ''}${message}${clear}\n`
}

/** 组合对象 / 变量值的统一文本化：对象走 JSON，其余走 String；缺失显示 ?。 */
function formatJsonValue(value) {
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

// ── 终端文本渲染 ───────────────────────

// raw_data 现在可能是 TracePayload 的 JSON 字符串，按 payload.kind 分派
//（后端所有事件的 event.type 都是 session_text，没有区分度）。
// 换行规则（后端已不再 rstrip，前端相应不再兜底）：
//  - server_text 原样保留内容里的 \r\n，行内空行是 MUD 分段、ANSI 是上色，都不能动；
//  - info / client_input 等前端自己排版的内容不带换行，由前端补一个 \n
//    （xterm 已开 convertEol，\n 按 CR+LF 处理，渲染效果与 \r\n 相同）；
//  - xterm 侧只拼接、不补任何行结束符。
function normalizeSegments(segs) {
  if (!Array.isArray(segs) || segs.length === 0) return null
  const out = []
  for (const seg of segs) {
    if (!seg || typeof seg !== 'object') continue
    const text = String(seg.text ?? '')
    if (!text) continue
    const link = seg.link && typeof seg.link === 'object' ? seg.link : null
    let safeLink = null
    if (link && (link.kind === 'command' || link.kind === 'url')) {
      if (link.kind === 'command' && typeof link.command === 'string' && link.command) {
        safeLink = { kind: 'command', command: link.command }
      } else if (link.kind === 'url' && typeof link.url === 'string' && link.url) {
        safeLink = { kind: 'url', url: link.url }
      }
    }
    out.push({ text, link: safeLink })
  }
  return out.length ? out : null
}

/** 单个事件 → { text, seq, raw, segments } | null（null = 不进终端）。 */
function classifyEvent(e, styles, opts) {
  const seq = typeof e.seq === 'number' ? e.seq : null
  // segments 仅在存在时附带：保持既有 toLineRecords 返回形状不变（既有测试断言不变）。
  const record = (text, raw = null, segments = null, triggered = null) => {
    const normalized = normalizeTriggered(triggered)
    const result = segments ? { text, seq, raw, segments } : { text, seq, raw }
    return normalized.length ? { ...result, triggered: normalized } : result
  }
  // session_data 是控制事件（{"session.connected": true}），不是终端文本：
  // 必须在解析 JSON 之前拦掉，否则这行 JSON 会被原样打进终端。
  // 这道拦截同时服务 rebuild 路径 —— rebuildBuffers 会把 rawEvents（含 session_data）重新过一遍 classifyEvent。
  if (e.type === 'session_data') return null
  // APP_MESSAGE 走右侧面板消息列表，绝不进会话原始事件 / 终端（rebuild 同样靠这里拦）。
  if (e.type === 'app_message') return null
  // APP_CONTROL 是应用层控制指令（如 {"action":"clear"}），不进终端 / rawEvents。
  if (e.type === 'app_control') return null
  // session_view 是一次性视图内容：进终端，但不进 trace、不占 seq、不被补发重放。
  // 与 session_text 的区别是「不落历史」——所以补发帧永远不会带回它。
  // 放在通用 JSON 兜底之前：session_view 的畸形载荷要静默忽略，不能当纯文本打进终端。
  if (e.type === 'session_view') {
    let view
    try {
      view = JSON.parse(String(e.raw_data ?? ''))
    } catch {
      return null
    }
    if (!view || typeof view !== 'object') return null
    // kind → 渲染函数查表（utils/sessionView.js 的注册表）：新增 kind 只加一条注册项。
    const rendered = renderSessionView(view, opts)
    if (!rendered) return null // 未知 kind 暂不处理（静默忽略）
    const { text, segments } = rendered
    // v2：前端不再做宽度 / 制表矫正 —— 宽度由「码位替换层」在写入引擎前处理，
    // 制表由引擎自己展开（见 web-frontend-rewrite.md §7.2.4(3) 与 §7.2.5）。
    // 消息层保持原文，替换是 1:1 的（不改字符数），原文一致性不破。
    const joined = segments ? segments.map((s) => s.text).join('') : String(text ?? '')
    // 渲染结果为空（如缺失/未知 subcommand 的 memory_report）→ 没有可显示内容，
    // 不产生空消息（空消息会污染消息缓存的行锚点换算与复制/搜索下标）。
    if (!joined) return null
    if (segments) return record(joined, null, segments)
    return record(joined)
  }
  const data = String(e.raw_data ?? '')
  const plain = data
  let payload
  try {
    payload = JSON.parse(data)
  } catch {
    // 旧格式纯文本继续显示，只提醒上游格式变了。
    console.warn('raw_data 不是 JSON，按纯文本处理：', data)
    return record(plain)
  }
  // 合法 JSON 不等于 payload：协议保证 payload 是带字符串 kind 的对象。
  if (payload === null || typeof payload !== 'object' || typeof payload.kind !== 'string') {
    return record(plain)
  }
  if (payload.kind === 'info') {
    const styleKey = { info: 'info_style', warning: 'warn_style', error: 'err_style' }[payload.level]
    // info 内容不自带换行，补一个才能独立成行。
    return record(formatInfoLine(String(payload.caption ?? ''), String(payload.message ?? ''), styleKey, styles))
  }
  if (payload.kind === 'client_input') {
    if (!styles.echo_input) return null
    return record(`${styles.cmd_style || ''}${styles.cmd_prefix || ''}${String(payload.text ?? '')}${styles.clr_style || ''}\n`)
  }
  if (payload.kind === 'server_gmcp') {
    // GMCP 信息开关（terminal.gmcp_info，默认开）：关掉后后端推送的 GMCP 内容不进终端。
    // 只认「显式 false」——配置里没这个键时按默认（显示）处理。
    if (styles.gmcp_info === false) return null
    // 后端把 GMCP 数据从 self.info 改成了独立广播，这里沿用旧实现的显示样式：
    // info_style + 〔GMCP〕标题 + "name: value"。
    return record(formatInfoLine(
      'GMCP',
      `${String(payload.name ?? '')}: ${String(payload.data ?? '')}`,
      'info_style',
      styles,
    ))
  }
  if (payload.kind === 'server_msdp' || payload.kind === 'server_mssp') {
    // MSDP / MSSP 的载荷是**组合对象**（data 为整条子协商的全部数据）：
    // 整块转成 JSON 后按 info_style + 〔MSDP〕/〔MSSP〕标题显示。
    // 显示开关与 GMCP 同机制（terminal.msdp_info / terminal.mssp_info，默认开），
    // 只认「显式 false」——配置里没这个键时按默认（显示）处理。
    const isMsdp = payload.kind === 'server_msdp'
    if (styles[isMsdp ? 'msdp_info' : 'mssp_info'] === false) return null
    return record(formatInfoLine(
      isMsdp ? 'MSDP' : 'MSSP',
      formatJsonValue(payload.data ?? {}),
      'info_style',
      styles,
    ))
  }
  if (payload.kind === 'watcher_fired') {
    // 条件命中调试行：默认显示，可关（terminal.watcher_debug）。
    // 后端是否产生该事件由 client.trace_watchers 控制（默认开）——这里是纯渲染开关。
    if (styles.watcher_debug === false) return null
    const group = payload.group ? `[${payload.group}] ` : ''
    const id = String(payload.watcher_id ?? '?')
    const key = String(payload.key ?? '?')
    const change = String(payload.change ?? '')
    const delta = payload.delta === null || payload.delta === undefined ? '' : ` (${payload.delta})`
    const message = `${group}${id} ${key} ${change} ${formatJsonValue(payload.old_value)}→${formatJsonValue(payload.new_value)}${delta}`
    return record(formatInfoLine('WATCHER', message, 'info_style', styles))
  }
  if (payload.kind !== 'server_text') return null // 其它 kind 已识别，暂不进终端
  // display 为 null 表示没有后处理过的文本，回落 raw。换行原样保留。
  const raw = String(payload.raw ?? '')
  const segs = normalizeSegments(payload.segments)
  // 有 segments 时它是权威；v2 不再在此处矫正（替换层在写入引擎前做，1:1 替身）。
  if (segs) {
    const text = segs.map((s) => s.text).join('')
    return record(text, raw, segs, payload.triggered)
  }
  const text = String(payload.display ?? payload.raw ?? '')
  return record(text, raw, null, payload.triggered)
}

/** 每行附带来源：seq 是真消息序号，raw 仅 server_text 有值。 */
export function toLineRecords(events, styles = {}, opts = {}) {
  const arr = Array.isArray(events) ? events : [events]
  return arr
    .filter(Boolean)
    .map((e) => classifyEvent(e, styles, opts))
    .filter((record) => record !== null)
}

export function toLines(events, styles = {}, opts = {}) {
  return toLineRecords(events, styles, opts).map((r) => r.text)
}

// ── 事件类型分派（帧类型 → 事件类型 → 内容 的第二级）──

/**
 * 按 event.type 分流：app_message 走右侧面板，app_control 走控制指令，
 * 其余进会话事件流。
 * 畸形元素（undefined / null，后端不会发）滤掉 —— 塞进 rawEvents 会让 rebuildBuffers 遍历到它时抛错。
 */
function splitEventTypes(events) {
  const list = Array.isArray(events) ? events : [events]
  const panels = []
  const controls = []
  const rest = []
  for (const event of list) {
    if (!event) continue
    if (event.type === 'app_message') panels.push(event)
    else if (event.type === 'app_control') controls.push(event)
    else rest.push(event)
  }
  return { panels, controls, rest }
}

/**
 * APP_CONTROL → 应用层控制指令。
 *
 * 目前只定义 ``{"action":"clear"}``（后端 #clear / #cls 发布）：
 * 清空该会话的显示缓冲与原始事件（水位保留，见 store.clearSessionBuffer）。
 * 不碰 rawEvents、不进终端；未知 action 静默忽略。
 */
function handleAppControl(store, sessionId, event) {
  let payload
  try {
    payload = JSON.parse(String(event.raw_data ?? ''))
  } catch {
    return
  }
  if (!payload || typeof payload !== 'object') return
  if (payload.action === 'clear') store.clearSessionBuffer(sessionId)
}

/**
 * APP_MESSAGE → 面板消息（L2 / L6 / L7）。
 *
 * 不碰会话 store：既不进 rawEvents 也不进终端行缓冲。
 * 面板不在集合里才动态创建（标题取 id）；已关闭的面板只写消息、不自动重开。
 */
function handleAppMessage(event) {
  let payload
  try {
    payload = JSON.parse(String(event.raw_data ?? ''))
  } catch {
    return
  }
  if (!payload || typeof payload !== 'object') return
  const panelId = payload.panel
  if (typeof panelId !== 'string' || !panelId) return
  const panels = usePanelsStore()
  if (!panels.panels.some((panel) => panel.id === panelId)) panels.openPanel(panelId)
  panels.appendMessage(panelId, {
    message_id: typeof payload.message_id === 'string' ? payload.message_id : '',
    session: typeof payload.session === 'string' ? payload.session : '',
    timestamp: payload.timestamp ?? '',
    text: typeof payload.text === 'string' ? payload.text : '',
    img: payload.img ?? '',
  })
}

// ── session_data 的点键分派（第三级）────

/**
 * 三个点键各管各的校验与落库；raw_data 由 applySessionData 只解析一次后按表分派。
 * 键的书写顺序即分派顺序（connected → status → overview），与重构前逐个调 apply* 一致。
 */
const SESSION_DATA_HANDLERS = {
  'session.connected': applyConnected,
  'session.status': applyStatus,
  'session.overview': applyOverview,
  'session.directions': applyDirections,
}
const SESSION_DATA_KEYS = Object.keys(SESSION_DATA_HANDLERS)
// 补发帧只回填状态类点键：这些是「当前状态」快照，重放安全。
const BACKFILL_DATA_KEYS = ['session.connected', 'session.status', 'session.overview', 'session.directions']

/**
 * 单条事件 → 会话状态副作用（只对 session_data 生效）。
 *
 * raw_data 只 JSON.parse 一次 —— 过去多个 apply* 各自 parse 同一份字符串，这里收敛成一次；
 * 解析失败 / 形状不对只忽略，事件本身已由 applySessionEvents 留档。
 */
function applySessionData(store, sessionId, event, keys) {
  if (!event || event.type !== 'session_data') return
  let payload
  try {
    payload = JSON.parse(String(event.raw_data ?? ''))
  } catch {
    return
  }
  if (!payload || typeof payload !== 'object') return
  for (const key of keys) {
    if (Object.prototype.hasOwnProperty.call(payload, key)) {
      SESSION_DATA_HANDLERS[key](store, sessionId, payload[key])
    }
  }
}

/**
 * 点键 session.connected → 会话连接状态。
 *
 * 后端在连接/断开时广播 {"session.connected": true|false}（键名带点，不是嵌套对象）；非 boolean 忽略。
 */
function applyConnected(store, sessionId, connected) {
  if (typeof connected !== 'boolean') return
  store.setConnected(sessionId, connected)
}

/**
 * 点键 session.status → 状态面板内容（docs/design/status-panel.md §5.2–§5.4）。
 *
 * 载荷 {version?, layout?, data}：
 * - layout 只在「首次 / 布局变了 / 订阅补发」时出现，其余周期只有 data
 *   → 只更新绑定值、不重建元素（沿用同一份 layout 引用）；
 * - version 缺失按 1；version < STATUS_PROTOCOL_VERSION(2) 整条丢弃；version > 2 尽力渲染（未知 widget 由组件占位）；
 * - layout 形状不对 → 整条忽略（不动已有内容）。
 */
function applyStatus(store, sessionId, status) {
  if (!status || typeof status !== 'object' || Array.isArray(status)) return
  if (Object.prototype.hasOwnProperty.call(status, 'version')) {
    const version = status.version
    if (typeof version !== 'number' || !Number.isFinite(version) || version < STATUS_PROTOCOL_VERSION) {
      console.warn('[session.status] 协议版本不受支持，整条丢弃：', version)
      return
    }
  }
  const prev = store.eachSession[sessionId]?.statusContent || null
  let layout = null
  if (Object.prototype.hasOwnProperty.call(status, 'layout')) {
    if (!Array.isArray(status.layout)) return // 形状不对：整个事件忽略，不动已有内容
    layout = status.layout
  } else {
    layout = prev?.layout || null // 没带 layout → 沿用上一次的
  }
  const data = (status.data && typeof status.data === 'object' && !Array.isArray(status.data))
    ? status.data
    : {}
  // 没有可显示的 layout → 按「没有状态」处理（statusContent 保持 null）
  store.setStatusContent(sessionId, layout && layout.length ? { layout, data } : null)
}

/**
 * 点键 session.overview → 会话概览（全局概览表）。
 *
 * 后端广播 {"session.overview": {...}}（点键，扁平 dict，没有 status 那套 layout/data）。
 * 没配 overview_maker 也推；形状不对只忽略 —— 不动已有 overview。
 */
function applyOverview(store, sessionId, overview) {
  if (!overview || typeof overview !== 'object' || Array.isArray(overview)) return
  store.setOverview(sessionId, overview)
}

/**
 * 点键 session.directions → 当前会话的可走方向列表。
 *
 * 载荷是方向码数组（如 ["n","nw","enter"]）。形状不对只忽略 —— 不动已有值。
 */
function applyDirections(store, sessionId, directions) {
  if (!Array.isArray(directions)) return
  const cleaned = directions.filter((d) => typeof d === 'string')
  store.setDirections(sessionId, cleaned)
}

/** 取某会话的 tabstop；会话不存在或字段非法时回落后端默认值 8。 */
function sessionTabstop(store, id) {
  const tabstop = store.eachSession[id]?.tabstop
  return tabstop > 0 ? tabstop : 8
}

/** 取某会话的终端列数；未知时回落 80。 */
function sessionCols(store, id) {
  const cols = store.eachSession[id]?.cols
  return cols > 0 ? cols : 80
}

/** 行文本与来源一起进 store，保证 bufferLines / lineSources 同下标。 */
function appendLineRecords(store, sessionId, records) {
  store.appendLines(
    sessionId,
    records.map((r) => r.text),
    records.map((r) => ({ seq: r.seq, raw: r.raw, triggered: r.triggered ?? [] })),
    records.map((r) => r.segments || null),
  )
}

// ── 事件路由 ─────────────────────────────

/**
 * 事件列表 → 会话 store 的固定三步：① 归档 ② 上屏 ③ 状态副作用。
 * 顺序不能改：归档按事件原序，上屏再按同一顺序渲染，二者始终一一对应。
 */
function applySessionEvents(store, sessionId, events, styles, keys = SESSION_DATA_KEYS) {
  // 渲染上下文（样式 + 渲染函数）存进 store：终端宽度变化时 store 可自行重排该会话。
  store.rememberLayoutContext(styles, toLineRecords)
  // ① 归档（按事件原序）
  store.appendRawEvents(sessionId, events)
  // ② 上屏（只渲染文本/视图类事件；session_data / app_message 在 classifyEvent 就被拦掉）
  appendLineRecords(store, sessionId, toLineRecords(events, styles, {
    tabstop: sessionTabstop(store, sessionId),
    cols: sessionCols(store, sessionId),
  }))
  // ③ 逐条状态副作用
  for (const event of events) applySessionData(store, sessionId, event, keys)
}

/**
 * 事件列表 → store：面板消息先投递，其余按 pending 分流。
 *
 * 「纯面板帧」（有 panels 却没有 rest，如 publish 只带 app_message）完全不碰会话 store ——
 * 不建镜像、不排队；其余帧（含空 events / 缺 event 字段）照常走会话槽位，
 * appendRawEvents 的 ensureSession 因此照旧建出空镜像。
 */
function applyEvents(store, sessionId, events, styles) {
  const { panels, controls, rest } = splitEventTypes(events)
  for (const event of panels) handleAppMessage(event)
  for (const event of controls) handleAppControl(store, sessionId, event)
  if (!rest.length && (panels.length || controls.length)) return
  // 补发未落地前先排队：补发帧按 seq 覆盖到 to_seq，实时事件才不会重复渲染
  if (store.isBackfillPending(sessionId)) {
    store.queueEvents(sessionId, rest)
    return
  }
  applySessionEvents(store, sessionId, rest, styles)
}

/**
 * 把后端 `mud.sessions.changed` 的元素（SessionState: {name, connected}）归一成
 * store.setServerSessions 认的 {id, label, connected}。
 *
 * 不归一化会出事：setServerSessions 用 `s.id` 算 keep 集合，拿到 {name} 时 keep 为空，
 * 于是判定所有已知会话「已不存在」，把会话列表和 eachSession 里的缓冲全删掉。
 */
function normalizeSessionStates(list) {
  return (Array.isArray(list) ? list : [])
    .map((s) => {
      const id = s && (s.id || s.name)
      if (!id) return null
      return {
        id,
        label: s.label || id,
        connected: !!s.connected,
        ignore: !!s.ignore,
      }
    })
    .filter(Boolean)
}

// ── 帧路由 ───────────────────────────────

/**
 * 构造命令发送帧：source 缺省 / 未知一律归一为 ui，只有 command_line 标记
 * 命令行输入（后端仅对该来源在 client.verbatim 开启时原样透传）。
 */
export function buildCommandSendFrame(sessionId, text, source = 'ui') {
  return {
    type: 'mud.session.command.send',
    session_id: sessionId,
    payload: String(text == null ? '' : text).trim(),
    source: source === 'command_line' ? 'command_line' : 'ui',
  }
}

/**
 * 全局（不绑定会话）下行帧路由：处理进程资源采样与 #message 模态提示，返回 true；
 * 其余返回 false。走 onmessage 的独立分支，不进 handleFrame 的会话事件分派（未知帧警告）。
 */
export function handleGlobalFrame(frame) {
  if (frame && frame.type === 'mud.app.resource.usage') {
    useResourceStore().applyUsage(frame)
    return true
  }
  if (frame && frame.type === 'mud.app.message.show') {
    useMessageDialogStore().enqueue(frame)
    return true
  }
  return false
}

/** 下行帧 → store（纯 reducer，无 IO，便于单测）：按 frame.type 分派。 */
export function handleFrame(frame, store, styles = {}) {
  switch (frame && frame.type) {
    case 'mud.session.event.publish':
      applyEvents(store, frame.session_id, frame.event, styles)
      break
    case 'mud.session.event.batch':
      // 补发帧本身就是 batch：to_seq 非空即补发（实时批量推送不填 to_seq）
      if (frame.to_seq != null) {
        applyBackfill(frame, store, styles)
        break
      }
      applyEvents(store, frame.session_id, frame.events, styles)
      break
    case 'mud.sessions.changed':
      store.setServerSessions(normalizeSessionStates(frame.state))
      break
    case 'mud.session.state.changed':
      // 单个会话的状态变化（连接/断开）：只改这个会话的 status，不动其它会话。
      store.setStatus(frame.session_id, frame.state)
      break
    case 'mud.transport.heartbeat':
      break // 纯保活，无需处理
    case 'mud.error.report':
      console.error('[mud.error.report]', frame.code, frame.message)
      try {
        ElMessage.error(frame.message)
      } catch {
        /* 无 UI 上下文时忽略 */
      }
      break
    default:
      console.warn('未知下行帧类型：', frame && frame.type)
  }
}

/**
 * 订阅补发帧（``mud.session.event.batch`` 且 ``to_seq`` 非空）→ store。
 *
 * 补发帧是服务端按前端水位（since_seq）算出的增量：
 * - 正常：只收 seq 大于**补发前水位**的部分（更早的 seq 前端已有，重发会重复渲染；
 *   重复补发同一批时水位已到 to_seq，故第二次不会追加任何行）；
 * - 缺口（missing_before > 0）：在补发内容**之前**插一行提示；
 * - 纪元重置（前端水位已越过 to_seq，后端重启导致 seq 归零）：全量追加、
 *   水位回退到 to_seq，不插提示行。
 */
export function applyBackfill(frame, store, styles = {}) {
  const sid = frame.session_id
  const toSeq = frame.to_seq
  const target = store.ensureSession(sid)
  if (!target) return
  // 纪元重置：前端水位已越过本批终点 → 保留旧内容、全量追加、不做过滤
  const isReset = target.lastTraceSeq > toSeq
  // 过滤基准是**补发前**的水位（n1）：seq <= n1 的前端已有，重复补发时会被这一条件挡掉
  const prevSeq = target.lastTraceSeq
  const evts = isReset
    ? (frame.events || [])
    : (frame.events || []).filter((e) => e.type !== 'session_text' || e.seq > prevSeq)
  const hasNew = evts.some((e) => e.type === 'session_text')

  // 缺口提示行：只在真的要追加新内容时插一次（重复补发不再插第二条）
  if (!isReset && (frame.missing_before ?? 0) > 0 && hasNew) {
    const notice = {
      type: 'session_text',
      seq: null,
      raw_data: JSON.stringify({
        kind: 'info',
        caption: '历史缺口',
        message: `缺少 ${frame.missing_before} 条数据，已被循环缓冲丢弃`,
        level: 'warning',
      }),
    }
    // 同时进 rawEvents（rebuildBuffers 后仍在）与行缓冲（立即可见）
    store.appendRawEvents(sid, notice)
    appendLineRecords(store, sid, toLineRecords(notice, styles, {
      tabstop: sessionTabstop(store, sid),
      cols: sessionCols(store, sid),
    }))
  }

  // 水位先显式落位（纪元重置时这是唯一能把它调低的地方），再走正常追加
  store.setLastTraceSeq(sid, toSeq)
  if (evts.length) {
    const { panels, controls, rest } = splitEventTypes(evts)
    for (const event of panels) handleAppMessage(event)
    for (const event of controls) handleAppControl(store, sid, event)
    // 只回填状态类点键（BACKFILL_DATA_KEYS）；session_view 不落历史，补发帧不会带回它
    if (rest.length) applySessionEvents(store, sid, rest, styles, BACKFILL_DATA_KEYS)
  }

  // 冲刷 pending 期间排队的实时事件：丢掉补发已覆盖的（seq <= toSeq），纪元重置时全放行
  const queued = store.takeBackfillQueue(sid)
  const fresh = isReset
    ? queued
    : queued.filter((e) => e?.type !== 'session_text' || e?.seq > toSeq)
  // 先解除 pending 再回灌：否则回灌的 batch 又会被排队逻辑截住
  store.endBackfill(sid)
  if (fresh.length) {
    handleFrame({ type: 'mud.session.event.batch', session_id: sid, events: fresh }, store, styles)
  }
}

// ── 连接 ─────────────────────────────────

export function useMudSocket() {
  const store = useSessionStore()

  function send(frame) {
    if (!socket || socket.readyState !== 1) {
      console.warn('WS 未就绪，丢弃帧：', frame.type)
      return false
    }
    socket.send(JSON.stringify(frame))
    return true
  }

  /** 订阅某 session 的事件流（连上后的第一帧）。 */
  function subscribe(sessionId = store.activeSessionId) {
    if (!sessionId) return false
    // 带上前端水位：服务端据此补发增量（未持有数据时 -1 = 全量）
    const since = store.eachSession[sessionId]?.lastTraceSeq ?? -1
    const ok = send({ type: 'mud.session.event.subscribe', session_id: sessionId, since_seq: since })
    if (ok) store.beginBackfill(sessionId)
    return ok
  }

  function unsubscribe(sessionId) {
    if (!sessionId) return false
    return send({ type: 'mud.session.event.unsubscribe', session_id: sessionId })
  }

  function sendCloseConfirm(requestId, confirmed) {
    if (!requestId) return false
    return send({ type: 'mud.session.close.confirm', request_id: requestId, confirmed: !!confirmed })
  }

  /** 发送裸 MUD 命令；source 区分命令行回车（command_line）与其它 UI 动作（ui）。 */
  function sendCommand(sessionId, text, source = 'ui') {
    return send(buildCommandSendFrame(sessionId, text, source))
  }

  /** 命令型链接点击（D7）：独立帧，当前行为与 sendCommand 一致。 */
  function sendLinkClick(sessionId, command, linkId = null) {
    const frame = { type: 'mud.session.link.click', session_id: sessionId, command: String(command ?? '') }
    if (linkId) frame.link_id = String(linkId)
    return send(frame)
  }

  /**
   * 复制内容上报（`%copy`）：连接未就绪 / 无会话 / 空内容 / 超限时静默跳过。
   * 复制本身已在本地成功，上报失败不能反向打断复制流程。
   */
  function sendCopy(sessionId, kind, text) {
    if (!sessionId || !canSyncCopy(text)) return false
    if (!socket || socket.readyState !== 1) return false
    const frame = buildCopyFrame(sessionId, kind, text)
    socket.send(JSON.stringify(frame))
    return true
  }

  /** 修改 L2 运行时全局客户端开关（如 verbatim）；后端写内存 + 落盘后广播 config.reload。 */
  function sendClientSetting(key, value) {
    if (!key || typeof value !== 'boolean') return false
    return send({
      type: 'mud.app.setting.client.set',
      key: String(key),
      value,
    })
  }

  /** 设置指定会话的全局忽略触发器开关（状态栏点击；后端广播 sessions.changed）。 */
  function sendSessionIgnore(sessionId, value) {
    if (!sessionId || typeof value !== 'boolean') return false
    return send({
      type: 'mud.session.ignore.set',
      session_id: sessionId,
      value,
    })
  }

  function connect() {
    const auth = useAuthStore()
    const token = auth.access
    if (!token) {
      disconnect()
      return null
    }

    // 样式只影响信息展示；加载失败不能阻止 WS 建连。
    // loadStyles 内部已有「已加载 / 正在加载」去重，这里不再用 config.loaded 加守卫：
    // 守卫会让「谁先调用谁负责加载」，而 Home.onMounted 也调 loadStyles，
    // 于是 connect 可能什么都不做、样式永远拿不到。
    const config = useConfigStore()
    void config.loadStyles().then(() => {
      // 配置到达后补渲染一次：此刻已收到的 rawEvents 要按完整配置重算
      // （此前 echo_input 未知，client_input 回显被跳过）。
      if (Object.values(store.eachSession).some((session) => session.rawEvents.length)) {
        store.rebuildBuffers(config.frameConfig, toLineRecords)
      }
    })

    if (socket && socketToken === token && (socket.readyState === 0 || socket.readyState === 1)) {
      return socket
    }
    if (socket) {
      const oldSocket = socket
      manualClose = true
      oldSocket.close()
      socket = null
      socketToken = null
      manualClose = false
    }

    manualClose = false
    socketToken = token
    store.setWsStatus('connecting')
    const currentSocket = new WebSocket(mudSocketUrl(token))
    socket = currentSocket
    currentSocket.onopen = () => {
      store.setWsStatus('open')
      // 建连 / 重连后**强制**重拉运行时配置：client.verbatim 等开关是服务端状态，
      // 沿用旧缓存会让状态栏显示「开」而后端实际为「关」（loadStyles 的 loaded
      // 一次性标志必须用 force 绕过）。失败静默——配置只影响展示与开关显示。
      void config.loadStyles(true).catch(() => {})
      if (store.activeSessionId) {
        subscribe()
      }
    }
    currentSocket.onmessage = (ev) => {
      let frame
      try {
        frame = JSON.parse(ev.data)
      } catch {
        console.error('WS 帧非 JSON，丢弃：', ev.data)
        return
      }
      if (frame && frame.type === 'mud.session.close.request') {
        handleCloseRequest(frame)
        return
      }
      if (handleGlobalFrame(frame)) {
        return
      }
      if (frame && frame.type === 'mud.app.config.reload') {
        // 配置已重载：首页这份 styles / client 缓存要跟着刷新，
        // 否则「两个页面配置不一致」（本页显示新的、首页还是旧的）。
        // 只刷本地缓存——服务端已经重载完了，再 POST 一次会自激成环。
        void useConfigStore().refreshFromServer().catch(() => {})
        return
      }
      handleFrame(frame, store, useConfigStore().frameConfig)
    }
    currentSocket.onerror = () => {
      // 上一代 socket 的迟到事件不能改当前连接的状态灯。
      if (socket !== currentSocket) return
      store.setWsStatus('error')
    }
    currentSocket.onclose = (ev) => {
      if (socket !== currentSocket) return
      socket = null
      store.setWsStatus('closed')
      // 断连后补发作废：清 pending 与队列（水位保留，重连后由后端重新补齐）
      store.clearAllBackfillState()
      if (manualClose) return
      if (ev?.code === 1008) {
        // 后端先 accept 再鉴权：1008 = 死 token → 先刷新，成功后立即重连。
        //
        // 刷新失败**不再**在这里 clear() 登录态：是否终局由 auth.refreshNow 按
        // 错误码判定（只有 10208/10209/10210 才清）。网络错误 / 后端重启中只是
        // 暂时失败，清掉就等于一次断网把人永久踢下线；这里按普通断线的节奏
        // 重排一次重连，网络恢复后握手会再触发刷新并自动接上。
        void (async () => {
          try {
            if (await auth.refreshNow()) {
              connect()
              return
            }
          } catch (err) {
            console.error('WS 认证失败后刷新 token 失败：', err)
          }
          // 终局失败时 refreshNow 已清掉 access：connect() 会因无 token 早退，
          // 不会形成无限重连；暂时失败则 RECONNECT_MS 后重试握手。
          clearTimeout(reconnectTimer)
          reconnectTimer = setTimeout(connect, RECONNECT_MS)
        })()
        return
      }
      clearTimeout(reconnectTimer)
      reconnectTimer = setTimeout(connect, RECONNECT_MS)
    }
    return socket
  }

  /** 主动断开：清重连定时器并关连接（logout / 组件卸载用）。 */
  function disconnect() {
    manualClose = true
    clearTimeout(reconnectTimer)
    // 浏览器里 onclose 可能晚于本函数返回，这里先清一次补发状态
    store.clearAllBackfillState()
    if (socket) {
      socket.close()
      socket = null
    }
  }

  return {
    connect,
    disconnect,
    subscribe,
    unsubscribe,
    sendCommand,
    sendCloseConfirm,
    sendLinkClick,
    sendCopy,
    sendClientSetting,
    sendSessionIgnore,
  }
}
