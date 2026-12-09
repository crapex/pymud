<script setup>
// 单个分栏的 xterm 终端：只渲染 props.sessionId 那个会话的 bufferLines。
//
// 从 MainWorkspace 原样搬来（增量写游标 + 切会话 term.reset() 清屏归零），
// 差别只有两点：
//   1) 会话从 prop 来（每个分栏一个 xterm 实例，分栏销毁时 dispose）
//   2) 字体等待加了超时 —— 无限等下去终端永远不会出现，主窗口整块空白
//
// 行定位：每批写入前记下光标绝对行，写后注册 marker，按「下一条起点 - 本条是否换行」
// 反推每条占用的行区间，供复制 ANSI 原文使用。
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { Terminal } from '@xterm/xterm'
import { FitAddon } from '@xterm/addon-fit'
import { Unicode11Addon } from '@xterm/addon-unicode11'
import { CanvasAddon } from '@xterm/addon-canvas'
import { useSessionStore } from '../stores/session.js'
import { useConfigStore } from '../stores/config.js'
import { fetchSessionTriggers } from '../api/sessions.js'
import { registerTerminal, unregisterTerminal } from '../composables/terminalRegistry.js'
import { advance } from '../utils/terminalAdvance.js'
import { buildTooltipRows, computeMarkLayout } from '../utils/triggerMarks.js'
import { writeClipboard } from '../utils/clipboard.js'
import { copyWithFeedback } from '../composables/copyFeedback.js'
import { MONO_FONT_FAMILY, MONO_FONT_STACK } from '../fonts.js'
import { useMudSocket } from '../composables/useMudSocket.js'
import {
  TERM_FONT_SIZE_DEFAULT,
  ensureTermFontLoaded,
  readStoredTermFont,
  termFont,
  termFontSize,
  termFontStack,
} from '../termFont.js'

const props = defineProps({
  sessionId: { type: String, default: null },
})

// 默认档 = 「视图 → 终端字号」的基准（termFont.js 里唯一一份 13）
const FONT_SIZE = TERM_FONT_SIZE_DEFAULT
// 字体等待上限（毫秒）：fonts.load() 一直挂着时（网络卡住 / 服务没起来 / 服务重启），
// 无限等下去终端永远不出现 —— 主窗口整块空白比「列有点歪」严重得多。
const FONT_WAIT_TIMEOUT = 2500

const store = useSessionStore()
const config = useConfigStore()
const { sendLinkClick } = useMudSocket()
const root = ref(null)
const host = ref(null)
const markLayer = ref(null)
const tipEl = ref(null)
const marks = ref([])
const tip = reactive({ visible: false, left: 0, top: 0, rows: [], mark: null })
const menuEl = ref(null)
const menu = ref({ open: false, x: 0, y: 0 })
// 是否贴在最底端：悬浮球显隐只认 xterm 视口状态（viewportY vs baseY），不轮询 DOM。
const atBottom = ref(true)
let term = null
let fit = null
let ro = null
// xterm 的 viewport（可滚动的那个 DOM 元素）：滚轮只改它的 scrollTop，
// 必须直接听它的 scroll 事件才能即时同步悬浮球（见 onMounted 里滚动同步段的注释）。
let viewportEl = null
// 字体等待期间组件可能被卸载，卸载后不能再建终端（host 已为 null）
let unmounted = false

// 等自托管等宽字体加载完再构造 Terminal：xterm 首次渲染要量字符格宽，
// webfont 没到位时量到的是回退字体（比例中文字体），中文会被画到错误的列上。
//
// prod 构建里 @font-face 在独立的 CSS 文件中（<link> 排在 script 之后），
// 可能晚于 JS 执行才注册进 document.fonts —— 那时 fonts.load() 会直接返回空数组，
// 终端照样量到回退字体。所以先等样式表就位，再等字体真正加载完。
function whenStylesheetsReady() {
  const pending = Array.from(document.querySelectorAll('link[rel="stylesheet"]')).filter((l) => !l.sheet)
  return Promise.all(
    pending.map(
      (l) =>
        new Promise((resolve) => {
          l.addEventListener('load', resolve, { once: true })
          l.addEventListener('error', resolve, { once: true })
        })
    )
  )
}

/**
 * 等等宽字体就位。返回 true = 字体确实加载完了；false = 环境不支持 / 失败 / 超时。
 * 永不抛错 —— 字体加载失败就退回系统字体，不该让主窗口挂掉。
 */
async function waitForMonoFont() {
  if (typeof document === 'undefined') return false
  try {
    await whenStylesheetsReady()
    // 不支持 FontFaceSet 的环境（如 happy-dom）没有 fonts.load，跳过即可
    const fonts = document.fonts
    if (!fonts || typeof fonts.load !== 'function') return false
    await fonts.load(`${FONT_SIZE}px "${MONO_FONT_FAMILY}"`)
    return true
  } catch (e) {
    return false
  }
}

/**
 * 字体姗姗来迟时重新量一次格宽。
 * term.refresh() **不会**清 xterm 的字符测量缓存（clearMeasurements 只在 fontFamily /
 * fontSize 等 option 真正变化时才触发），所以先把 fontFamily 改成别的值再改回来，
 * 逼它触发一次 clearMeasurements，然后再 refresh。
 */
function remeasure() {
  if (!term || unmounted) return
  try {
    const cur = term.options.fontFamily
    term.options.fontFamily = `${cur}, sans-serif`
    term.options.fontFamily = cur
    term.refresh(0, term.rows - 1)
  } catch (e) {
    // 终端已销毁时忽略
  }
}

// bufferLines / lineSources / lineSegments 从 eachSession（map）里取，不是数组
const lines = computed(() => store.eachSession[props.sessionId]?.bufferLines ?? [])
const sources = computed(() => store.eachSession[props.sessionId]?.lineSources ?? [])
const segmentsList = computed(() => store.eachSession[props.sessionId]?.lineSegments ?? [])

// 增量写游标：written = 已写入 xterm 的内容块数，writtenSid = 上次写入的会话。
// 同会话只补写新增块；切会话则 term.reset() 清屏并归零游标，重新写全量。
// 每块自带行结束符（server_text 原样带、info 由 toLines 补），这里只拼接，不补换行。
let written = 0
// reset 已排队等 write 队列排空（见 flush 的 reset 分支）
let resetPending = false
let writtenSid = null
let writtenEpoch = -1
// store 从头部 splice 时 written 是绝对计数，必须回退，否则终端到 2000 行就冻结。
let lastDropped = 0
// 每条写入内容的行定位：{ seq, raw, marker, endsNL }，marker.line 会随 scrollback 回收自动下移。
let lineMeta = []
let metrics = null
let showDelay = null
let hideDelay = null
let hoverToken = 0
// 批量 write 排队时，后续批次必须从「上批推算完的位置」接着算，不能读此刻还没刷新完的光标。
let nextRow = null
let nextCol = null

function cursorRow() {
  const buffer = term.buffer.active
  return buffer.baseY + buffer.cursorY
}

function disposeMeta() {
  for (const m of lineMeta) m.marker.dispose()
  lineMeta = []
  marks.value = []
  hideTip()
}

function hideTip() {
  clearTimeout(showDelay)
  clearTimeout(hideDelay)
  tip.visible = false
  tip.mark = null
  hoverToken++
}

function measureMetrics() {
  const screenEl = term?.element?.querySelector('.xterm-screen')
  if (!screenEl || typeof screenEl.getBoundingClientRect !== 'function' || !root.value || !term?.cols || !term?.rows) {
    metrics = null
    marks.value = []
    return
  }
  const screenRect = screenEl.getBoundingClientRect()
  if (typeof root.value.getBoundingClientRect !== 'function') {
    metrics = null
    marks.value = []
    return
  }
  const rootRect = root.value.getBoundingClientRect()
  if (!screenRect.width || !screenRect.height) {
    metrics = null
    marks.value = []
    return
  }
  metrics = {
    cellW: screenRect.width / term.cols,
    cellH: screenRect.height / term.rows,
    originX: screenRect.left - rootRect.left,
    originY: screenRect.top - rootRect.top,
    cols: term.cols,
    rows: term.rows,
    screenWidth: screenRect.width,
  }
  updateTriggerMarks()
}

function updateTriggerMarks() {
  if (!config.showTriggerMarks || !metrics || !term) {
    marks.value = []
    hideTip()
    return
  }
  marks.value = computeMarkLayout({
    marks: lineMeta.filter((item) => item.marker.line >= 0 && item.triggered.length)
      .map((item) => ({ ...item, line: item.marker.line })),
    metrics: { ...metrics, viewportY: term.buffer.active.viewportY },
  }).map((item) => ({ ...item, id: item.triggered[0]?.id ?? '' }))
  if (tip.mark && !marks.value.some((item) => item.visible && item.seq === tip.mark.seq)) hideTip()
}

function positionTip(mark) {
  if (!tipEl.value || !metrics) return
  const rect = tipEl.value.getBoundingClientRect()
  const width = rect.width || 300
  const height = rect.height || 80
  const left = Math.max(metrics.originX, Math.min(mark.left - 8 - width, metrics.originX + metrics.screenWidth - width))
  const bottom = metrics.originY + metrics.rows * metrics.cellH
  tip.left = left
  tip.top = Math.max(metrics.originY, Math.min(mark.top, bottom - height))
}

function openTip(mark) {
  clearTimeout(showDelay)
  clearTimeout(hideDelay)
  const token = ++hoverToken
  showDelay = setTimeout(async () => {
    if (!config.showTriggerMarks || token !== hoverToken) return
    tip.mark = mark
    tip.rows = buildTooltipRows(mark.triggered, null)
    tip.visible = true
    await nextTick()
    positionTip(mark)
    const liveInfo = await fetchSessionTriggers(props.sessionId, mark.triggered.map((item) => item.id)).catch(() => null)
    if (token !== hoverToken || !config.showTriggerMarks || !tip.visible || !liveInfo) return
    tip.rows = buildTooltipRows(mark.triggered, liveInfo)
    await nextTick()
    positionTip(mark)
  }, 150)
}

function scheduleHideTip() {
  clearTimeout(showDelay)
  clearTimeout(hideDelay)
  hideDelay = setTimeout(() => {
    tip.visible = false
    tip.mark = null
    hoverToken++
  }, 120)
}

function getTriggerMarks() {
  return marks.value.map(({ seq, id, row, left, top, visible }) => ({ seq, id, row, left, top, visible }))
}

function onViewportScroll() {
  syncAtBottom()
  updateTriggerMarks()
}

// 头部条目被 xterm 回收（marker.line < 0）时裁掉，防止 meta 无限增长。
function trimMeta() {
  while (lineMeta.length > 1) {
    const end = lineMeta[1].marker.line - (lineMeta[0].endsNL ? 1 : 0)
    if (end >= 0) break
    lineMeta[0].marker.dispose()
    lineMeta.shift()
  }
}

const ALLOWED_LINK_SCHEMES = new Set(['http:', 'https:', 'pymud:'])

function isAllowedLinkUri(uri) {
  try {
    const u = new URL(uri)
    return ALLOWED_LINK_SCHEMES.has(u.protocol)
  } catch {
    return false
  }
}

function renderLinkedText(text, link) {
  // D9：常显下划线（SGR 4/24）+ OSC 8；OSC 8 不进协议，只在终端前端渲染层使用。
  // link 段文本里若含 ESC[0m 会清掉下划线，兜底降级为普通文本。
  const body = String(text ?? '')
  if (!link || body.includes('\x1b[0m')) return body
  let uri = null
  if (link.kind === 'url' && typeof link.url === 'string') uri = link.url
  if (link.kind === 'command' && typeof link.command === 'string') {
    // 命令型链接：用 pymud:// 自定义 scheme 供 linkHandler 识别（不进协议）。
    uri = `pymud://command/${encodeURIComponent(link.command)}`
  }
  if (!uri || !isAllowedLinkUri(uri)) {
    if (uri) console.warn('忽略不允许的链接 scheme：', uri)
    return body
  }
  return `\x1b]8;;${uri}\x1b\\\x1b[4m${body}\x1b[24m\x1b]8;;\x1b\\`
}

function renderSegmentsToTerminal(segments) {
  if (!Array.isArray(segments) || segments.length === 0) return null
  let out = ''
  let hasLink = false
  for (const seg of segments) {
    const text = String(seg?.text ?? '')
    if (!text) continue
    const link = seg && typeof seg.link === 'object' ? seg.link : null
    if (link && (link.kind === 'command' || link.kind === 'url')) {
      hasLink = true
      out += renderLinkedText(text, link)
    } else {
      out += text
    }
  }
  return hasLink ? out : null
}

// xterm linkHandler.activate：按 URI scheme 分流（D7/D9/D10）。
// - http/https：本地开新标签，不上行任何帧
// - pymud://command/<encoded>：上行 mud.session.link.click
// - 其它/非法：忽略 + warn，不抛异常
function handleLinkActivate(_event, uri) {
  if (typeof uri !== 'string' || !uri) return
  let parsed
  try {
    parsed = new URL(uri)
  } catch (e) {
    console.warn('[XtermView] 忽略非法链接 URI：', uri)
    return
  }
  const scheme = parsed.protocol
  if (scheme === 'http:' || scheme === 'https:') {
    window.open(uri, '_blank', 'noopener,noreferrer')
    return
  }
  if (scheme === 'pymud:') {
    if (parsed.host !== 'command') {
      console.warn('[XtermView] 忽略未知的 pymud 链接：', uri)
      return
    }
    const raw = parsed.pathname.startsWith('/') ? parsed.pathname.slice(1) : parsed.pathname
    let command = ''
    try {
      command = decodeURIComponent(raw)
    } catch (e) {
      console.warn('[XtermView] 命令链接解码失败：', uri)
      return
    }
    if (!props.sessionId) {
      console.warn('[XtermView] 无活跃会话，忽略命令链接：', command)
      return
    }
    sendLinkClick(props.sessionId, command)
    return
  }
  console.warn('[XtermView] 忽略不支持的链接 scheme：', uri)
}

function flush() {
  if (!term || !props.sessionId) return
  const sid = props.sessionId
  const session = store.eachSession[sid]
  const dropped = session?.droppedLines ?? 0
  // 上一次 reset 还在等 write 队列排空：期间的 flush 一律等它完成后再统一写
  // （否则会拿旧会话的 written 游标去切新会话的行）。
  if (resetPending) return
  let reset = false
  if (sid !== writtenSid) {
    writtenSid = sid
    reset = true
  }
  const epoch = session?.renderEpoch ?? 0
  if (epoch !== writtenEpoch) {
    writtenEpoch = epoch
    reset = true
  }
  if (reset) {
    // ★ term.reset() 不丢弃 xterm 的 write 队列（实测：reset 后未写完的数据照样落盘）。
    // 重新订阅 backfill 时队列里积着大量未写完数据，切会话立刻 reset 会让它们落进
    // 新会话 → 内容错乱 + ydisp/ybase 错乱（用户实测：点悬浮球回底后切 Tab 跳回首行）。
    // 先用空 write 的 callback 等队列排空，再 reset + 重写全量。
    const sidAtReset = sid
    resetPending = true
    term.write('', () => {
      resetPending = false
      if (unmounted) return
      // 排空期间会话又变了（连续切换 / 刷新后连续订阅）：**必须重新 flush**，
      // 不能直接丢弃 —— 否则新会话永远没人 reset/写入/贴底（用户实测：刷新后
      // 订阅会话1 正常，紧接着订阅会话2 却停在最顶部，因为 cb1 触发时 sessionId
      // 已变而 return，而此前所有 flush 又都撞在 resetPending 上被挡住）。
      if (props.sessionId !== sidAtReset) {
        flush()
        return
      }
      // term.reset() 不会让 marker 自动失效，必须自己 dispose，否则残留旧 line 值
      term.reset()
      disposeMeta()
      metrics = null
      written = 0
      lastDropped = store.eachSession[sidAtReset]?.droppedLines ?? 0
      nextRow = null
      nextCol = null
      // reset 分支（切会话 / 清 buffer）不触发 onScroll，这里兜底同步悬浮球状态
      syncAtBottom()
      writePending(() => {
        if (unmounted) return
        // 重建后一律贴底（不再还原原位置），必须等全量重写完成再钉
        stickToBottom()
      })
    })
    return
  }
  written -= dropped - lastDropped
  lastDropped = dropped
  // reset 分支（切会话 / 清 buffer）不触发 onScroll，这里兜底同步悬浮球状态
  syncAtBottom()
  writePending()
}

/** 把 store 里尚未写入 xterm 的新增块写进去。reset 回调与常规 flush 共用。 */
function writePending(onWritten) {
  const sid = props.sessionId
  const session = store.eachSession[sid]
  const ls = lines.value
  if (ls.length <= written) {
    onWritten?.()
    return
  }

  const S = nextRow ?? cursorRow()
  let col = nextCol ?? term.buffer.active.cursorX
  const newTexts = ls.slice(written)
  const newSrc = sources.value.slice(written)
  const newSegments = segmentsList.value.slice(written)
  const tabstop = session?.tabstop ?? 8
  const starts = []
  const renderedChunks = []
  let predictedRow = S
  for (let i = 0; i < newTexts.length; i++) {
    const text = newTexts[i]
    starts.push(predictedRow)
    // advance() 只能看纯文本（不含 OSC 8）——链接序列超过 30 字符窗口会被误当可见字符。
    ;[predictedRow, col] = advance(text, predictedRow, col, term.cols, tabstop)
    const linked = renderSegmentsToTerminal(newSegments[i])
    renderedChunks.push(linked != null ? linked : text)
  }
  const batchEndRow = predictedRow
  // 立即推进游标：write 是排队的，下一次 flush 可能在本批回调之前发生
  nextRow = predictedRow
  nextCol = col
  written = ls.length
  term.write(renderedChunks.join(''), () => {
    const E = cursorRow()
    // 走位退化保护：本批已是最后一批排队写入时，推算终点必须落在真实光标上。
    if (nextRow === batchEndRow && predictedRow !== E) {
      console.error(`终端走位推算与真实光标不一致：推算 ${predictedRow}，真实 ${E}`)
    }
    for (let i = 0; i < newTexts.length; i++) {
      lineMeta.push({
        seq: newSrc[i]?.seq ?? null,
        raw: newSrc[i]?.raw ?? null,
        triggered: newSrc[i]?.triggered ?? [],
        marker: term.registerMarker(starts[i] - E),
        endsNL: /\r?\n$/.test(newTexts[i]),
      })
    }
    trimMeta()
    if (!metrics) measureMetrics()
    updateTriggerMarks()
    onWritten?.()
  })
}

/** 选区覆盖的整行，按每条的 [start,end] 取回原始 server_text。 */
async function copyANSI() {
  if (!term) return { ok: false, reason: 'no-selection' }
  const pos = term.getSelectionPosition()
  if (!pos) return { ok: false, reason: 'no-selection' }
  const startY = Math.min(pos.start.y, pos.end.y)
  const endY = Math.max(pos.start.y, pos.end.y)
  const cursor = cursorRow()
  const raws = []
  for (let i = 0; i < lineMeta.length; i++) {
    const meta = lineMeta[i]
    const s = meta.marker.line
    const next = i < lineMeta.length - 1 ? lineMeta[i + 1].marker.line : cursor
    const e = next - (meta.endsNL ? 1 : 0)
    // 起始行可能已被 scrollback 回收（s<0）但尾部仍在视口内（e>=0）——
    // 这类跨边界的条目仍要参与复制，所以只按 e<0 判「整条已消失」。
    if (e < 0 || s > endY || e < startY) continue
    if (meta.raw !== null && meta.raw !== undefined) raws.push(meta.raw)
  }
  const text = raws.join('')
  const ok = await writeClipboard(text)
  if (!ok) return { ok: false, reason: 'clipboard' }
  // 带出内容：触发器测试窗口要预填「最近一次复制的内容」，只能从这里取。
  return { ok: true, chars: text.length, messages: raws.length, text }
}

async function copyText() {
  if (!term) return { ok: false, reason: 'no-selection' }
  if (!term.getSelectionPosition()) return { ok: false, reason: 'no-selection' }
  const text = term.getSelection()
  const ok = await writeClipboard(text)
  if (!ok) return { ok: false, reason: 'clipboard' }
  // 同上：带出内容供触发器测试窗口预填。
  return { ok: true, chars: text.length, text }
}

const api = {
  copyText,
  copyANSI,
  hasSelection: () => !!term?.getSelectionPosition(),
  // 测试 / 诊断用：拿到真实终端实例与行定位表
  getTerminal: () => term,
  getLineMeta: () => lineMeta,
  getTriggerMarks,
}

// 右键菜单只服务「已有选区」：xterm 自己的右键处理不 preventDefault，
// 所以无选区时完全不插手，保留浏览器原生菜单。
function clampToViewport(value, room) {
  return Math.max(0, Math.min(value, Math.max(0, room)))
}

function closeMenu() {
  menu.value.open = false
  window.removeEventListener('click', closeMenu)
  window.removeEventListener('keydown', onMenuKeydown)
}

function onMenuKeydown(e) {
  if (e.key === 'Escape') closeMenu()
}

function onContextMenu(e) {
  if (!term || !term.hasSelection()) return
  e.preventDefault()
  const x = Number.isFinite(e.clientX) ? e.clientX : 0
  const y = Number.isFinite(e.clientY) ? e.clientY : 0
  menu.value = { open: true, x, y }
  window.addEventListener('click', closeMenu)
  window.addEventListener('keydown', onMenuKeydown)
  nextTick(() => {
    if (!menu.value.open || !menuEl.value) return
    const rect = menuEl.value.getBoundingClientRect()
    menu.value.x = clampToViewport(x, (window.innerWidth || 0) - (rect.width || 0))
    menu.value.y = clampToViewport(y, (window.innerHeight || 0) - (rect.height || 0))
  })
}

async function pickCopy(kind) {
  closeMenu()
  await copyWithFeedback(kind, api)
}

/**
 * 同步「是否到底」：viewportY（视口顶行）到达 baseY（完全下滚时视口顶行）即到底。
 * 判定走 xterm buffer 的视口状态，不轮询 DOM。
 */
function syncAtBottom() {
  if (!term) {
    atBottom.value = true
    return
  }
  const buf = term.buffer.active
  atBottom.value = buf.viewportY >= buf.baseY
}

// 强制贴底：DOM 与 buffer 两层都要钉住，顺序不能反。
//
// 为什么不能只调 term.scrollToBottom()：
// xterm 的 DOM scrollTop 与 buffer.ydisp 是两套状态。term.reset() 之后 DOM 的
// scrollTop 还是旧值，而浏览器派发 scroll 事件比 xterm 的 rAF 同步更早，
// _handleScroll 按 scrollTop 反推 ydisp → scrollTop 偏小就把视图拽回首行
// （xterm 自己的注释：scrollTop will be corrupt which causes the terminal to
// scroll the buffer to the top）。切会话没这问题是因为 resize 会同步一次，
// 重建 buffer 没有这次 resize。
//
// 所以：先把 DOM 的 scrollTop 钉到最底（同步，赶在 scroll 事件之前），
// 再让 buffer 跟上（ydisp = ybase）；随后那个 scroll 事件读到正确的 scrollTop，
// diff = 0，不会再把视图拽走。
// 最后一帧再钉一次：xterm 的 _innerRefresh 会在下一个动画帧用 ydisp * 行高
// 重算 scrollTop，行高还没量好时会算成 0 把视图甩回首行。
function stickToBottom() {
  const vp = viewportEl
  if (vp) vp.scrollTop = vp.scrollHeight
  term.scrollToBottom()
  requestAnimationFrame(() => {
    const el = viewportEl
    if (el) el.scrollTop = el.scrollHeight
  })
  syncAtBottom()
}

/** 悬浮球单击：直接到底。 */
function scrollToBottom() {
  if (!term) return
  term.scrollToBottom()
  syncAtBottom()
}

/**
 * 关掉最后一个标签（sessionId → null）：清空 xterm 显示与写游标，
 * 不销毁终端（销毁重建会闪）；重新订阅时 flush 的 reset 分支会全量重写。
 */
function clearTerminal() {
  if (!term) return
  term.reset()
  disposeMeta()
  written = 0
  writtenSid = null
  writtenEpoch = -1
  lastDropped = 0
  nextRow = null
  nextCol = null
  syncAtBottom()
}

watch(
  () => props.sessionId,
  (sid, old) => {
    if (old) unregisterTerminal(old, api)
    if (sid) registerTerminal(sid, api)
    // 切会话时把当前列数写给新会话的 store 项（immediate 首跑时 term 还没建）
    if (sid && term) store.setTerminalCols(sid, term.cols)
    if (!sid) {
      // 关掉最后一个标签：清空显示
      clearTerminal()
    } else if (term) {
      // 订阅即到底：切/打开会话直接滚到最底端。
      // 真正贴底的时机在 flush() 的 reset 分支里 —— scrollToBottom 跑在 term.reset()
      // 之前会被 reset 抵消（reset 把滚动带回第一行），所以那里重写完全量后再贴底。
      syncAtBottom()
    }
  },
  { immediate: true }
)

onMounted(async () => {
  // 每个分栏挂载时从 localStorage 恢复全局字体/字号选择（值没变不动 ref，不触发无谓重测量）
  readStoredTermFont()
  // 字体等待带上限：等不到就用回退字体先显示，终端不能不出现
  const fontPromise = (async () => {
    const mono = await waitForMonoFont()
    // 选了自定义字体就先把它加载进 document.fonts，否则量到的是回退字体
    if (!termFont.value) return mono
    const loaded = await ensureTermFontLoaded(termFont.value)
    return mono && loaded
  })()
  let timer = null
  const timeoutPromise = new Promise((resolve) => {
    timer = setTimeout(() => resolve(false), FONT_WAIT_TIMEOUT)
  })
  const fontReady = await Promise.race([fontPromise, timeoutPromise])
  clearTimeout(timer)
  if (unmounted) return

  term = new Terminal({
    fontFamily: termFontStack(),
    fontSize: termFontSize.value,
    cursorInactiveStyle: 'none',
    scrollback: 2000,
    // 链接点击分派（D7/D9/D10）：OSC 8 由 xterm 解析命中，activate 里按 scheme 分流。
    linkHandler: {
      allowNonHttpProtocols: true,
      activate: (event, uri) => handleLinkActivate(event, uri),
    },
    // \n 按 CR+LF 处理：前端自己补的行结束符统一用 \n，
    // 与 terminalAdvance.advance 的走位口径一致
    convertEol: true,
    // term.unicode 是 proposed API（换 Unicode 宽度表要用），不开这个会直接抛错
    allowProposedApi: true,
    theme: {
      background: '#1e1e1e',
      foreground: '#d4d4d4',
      cursor: '#d4d4d4',
      selectionBackground: '#264f78',
    },
  })
  // 滚动同步悬浮球的两条入口：
  //  1) term.onScroll —— 程序性滚动与新数据写入（scrollLines / _inputHandler.onScroll）
  //  2) viewport 的 DOM scroll —— **用户滚轮**。
  // 为什么 2) 不能省：滚轮走 Viewport.handleWheel，它只改 viewportElement.scrollTop，
  //  回程 _handleScroll 触发 onRequestScrollLines 时带 suppressScrollEvent:true
  //  （xterm 源码 src/browser/Viewport.ts:199），BufferService.scrollLines 收到 suppress
  //  就不 fire onScroll —— 只听 onScroll 的话，悬浮球要等下一条服务端数据
  //  （走 _inputHandler.onScroll，不受 suppress 影响）才会出现，与「一滚就该显示」不符。
  //  DOM scroll 由 xterm 自己的 listener 先处理（它在 open() 时就绑了），等我们这里
  //  执行时 ydisp 已更新，syncAtBottom 读到的就是滚轮后的真实位置。
  term.onScroll(() => { syncAtBottom(); updateTriggerMarks() })
  fit = new FitAddon()
  term.loadAddon(fit)
  // emoji 等非 BMP 字符的列宽：xterm 默认只带 Unicode 6.0 表，UnicodeV6.wcwidth()
  // 对非 BMP 只认 0x20000-0x3FFFD 两段 CJK 扩展区，emoji 整段 0x1F000-0x1FFFF 落到
  // `return 1` —— 👍 被判 1 格，而字形本身 2 格宽，TextureAtlas 按 chWidth 裁剪
  // 绘制 → 右半被裁，且 buffer 里只占 1 列 → 后续字符整体错位。Unicode 11 表判 2 格。
  term.loadAddon(new Unicode11Addon())
  term.unicode.activeVersion = '11'
  term.open(host.value)
  // 终端列数随窗口/侧边栏/字号变化 → 存进 store，供按宽度排版的内容使用
  term.onResize(({ cols }) => {
    store.setTerminalCols(props.sessionId, cols)
    measureMetrics()
  })
  // 切到 canvas renderer（官方 addon）：xterm 内置的**像素级 box-drawing 绘制**
  // （CustomGlyphs.ts，按格子尺寸画 SVG path、完全不走字体，PR #3416 / 4.14.0+）
  // 只存在于 TextureAtlas 里，而 TextureAtlas 只有 canvas renderer 会用 ——
  // 主包 5.5 的 _createRenderer() 硬编码返回 DomRenderer，canvas 被拆成了官方 addon。
  // 不加载它 → box 字形走浏览器文本渲染 → 格宽带小数时（advance×字号 非整数）
  // 各列落点的小数部分不同、抗锯齿结果不同 → 表格竖线出现亚像素偏差。
  // 必须在 open() 之后加载（addon 要操作已创建的 DOM/canvas）。
  // 拿不到 2D context 时 addon 会抛 "value must not be falsy"（如测试环境的
  // happy-dom、或浏览器禁用 canvas）—— 那就回退 DOM renderer，不能把整个
  // 终端挂载带崩；warn 保留诊断，便于区分「canvas 没生效」与「对齐没修好」。
  try {
    term.loadAddon(new CanvasAddon())
  } catch (e) {
    console.warn('[XtermView] canvas renderer 不可用，回退 DOM renderer：', e?.message || e)
  }
  // 必须在 open() 之后：viewport 这个 DOM 元素是 open() 才创建的，早于它取不到。
  viewportEl = term.element?.querySelector('.xterm-viewport') ?? null
  viewportEl?.addEventListener('scroll', onViewportScroll, { passive: true })
  fit.fit()
  flush()
  measureMetrics()
  // 字体到位后再整屏重绘一次，避免首帧按回退字体的格宽画歪
  term.refresh(0, term.rows - 1)
  if (!fontReady) {
    // 超时兜底建的终端：字体之后真到位了要重新量一次格宽
    fontPromise.then((ok) => {
      if (ok) {
        remeasure()
        measureMetrics()
      }
    })
  }
  if (typeof ResizeObserver !== 'undefined') {
    ro = new ResizeObserver(() => {
      // 贴底保持：fit 重算行数后仍在底端就继续贴底
      const stick = atBottom.value
      fit.fit()
      measureMetrics()
      if (stick) term.scrollToBottom()
      syncAtBottom()
    })
    ro.observe(host.value)
  }
  window.addEventListener('resize', measureMetrics)
})

watch(() => config.showTriggerMarks, (enabled) => {
  if (!enabled) hideTip()
  updateTriggerMarks()
})

// 「视图 → 终端字体 / 终端字号」改的是全局选择：同步进本分栏的 xterm 并重新量格宽。
// 字体没加载成就不切（量到回退字体会把中文画到错列），保持当前显示。
watch([termFont, termFontSize], async ([font]) => {
  const usable = font ? await ensureTermFontLoaded(font) : true
  if (!term || unmounted) return
  const wasAtBottom = atBottom.value
  term.options.fontFamily = usable ? termFontStack(font) : MONO_FONT_STACK
  term.options.fontSize = termFontSize.value
  remeasure() // 逼 xterm 清测量缓存并重能量格子（fontSize 变化本身也会触发 measure）
  await nextTick()
  measureMetrics()
  // fit 必须在 fontSize 设好**之后**跑：先 fit 再改字号 = 用旧字号算行列，
  // 大字号会裁掉底行、小字号会在底部留大片空白（只有拖分隔线触发 ResizeObserver
  // 才会重算）。行数变了，之前贴底就继续贴底。
  try {
    if (fit) fit.fit()
  } catch (e) {
    // 元素还没布局、算不出尺寸：保持原行列即可
  }
  if (wasAtBottom) term.scrollToBottom()
  syncAtBottom()
  measureMetrics()
})

// watch 源必须读 bufferLines.length：store.appendLines 用原地 push，不改数组引用。
// 早前写成 () => [sessionId, lines]（只取属性、不读 length）时未在数组内容上登记依赖，
// push 永远触发不了回调，推送内容因此不上屏。
// droppedLines 也要进 watch 源：到 2000 行后 push 一条再 splice 一条，length 不变，
// 只有丢弃计数变化才能触发游标回退，否则终端永久冻结。
watch(
  () => `${props.sessionId}:${lines.value.length}:${store.eachSession[props.sessionId]?.renderEpoch ?? 0}:${store.eachSession[props.sessionId]?.droppedLines ?? 0}`,
  () => flush()
)

onBeforeUnmount(() => {
  closeMenu()
  unmounted = true
  if (props.sessionId) unregisterTerminal(props.sessionId, api)
  if (ro) ro.disconnect()
  window.removeEventListener('resize', measureMetrics)
  // 滚轮的 DOM scroll 监听挂在 viewport 上，term.dispose() 前先摘掉，避免残留引用
  viewportEl?.removeEventListener('scroll', onViewportScroll)
  viewportEl = null
  if (term) {
    disposeMeta()
    term.dispose()
  }
})

defineExpose({ copyText, copyANSI, hasSelection: api.hasSelection, getTerminal: () => term, getLineMeta: () => lineMeta, getTriggerMarks })
</script>

<template>
  <div ref="root" class="relative h-full w-full" @contextmenu="onContextMenu">
    <div ref="host" class="h-full w-full overflow-hidden bg-[#1e1e1e] p-1" />
    <div ref="markLayer" class="absolute inset-0 pointer-events-none z-10" data-testid="trigger-mark-layer">
      <span
        v-for="mark in marks.filter((item) => item.visible)"
        :key="`${mark.seq}:${mark.line}`"
        class="trigger-mark"
        data-testid="trigger-mark"
        :style="{ left: `${mark.left}px`, top: `${mark.top}px`, width: `${metrics?.cellW || 0}px`, fontSize: `${(metrics?.cellH || 0) * 0.9}px` }"
        @mouseenter="openTip(mark)"
        @mouseleave="scheduleHideTip"
      >⚡</span>
    </div>
    <div
      v-if="tip.visible"
      ref="tipEl"
      class="trigger-tip"
      data-testid="trigger-tip"
      :style="{ left: `${tip.left}px`, top: `${tip.top}px`, maxWidth: `${Math.min(380, metrics?.screenWidth || 380)}px`, maxHeight: `${metrics?.rows * metrics?.cellH || 500}px` }"
      @mouseenter="clearTimeout(hideDelay)"
      @mouseleave="scheduleHideTip"
    >
      <div class="trigger-tip-title">触发 {{ tip.rows.length }} 个</div>
      <div v-for="row in tip.rows" :key="row.id" class="trigger-tip-trigger">
        <div class="trigger-tip-id">{{ ['①','②','③','④','⑤','⑥','⑦','⑧','⑨','⑩'][row.index] || `${row.index + 1}.` }} {{ row.id }}</div>
        <div class="trigger-tip-field"><span>组</span><span>{{ row.group || '（无）' }}</span></div>
        <div class="trigger-tip-field"><span>模式</span><span>{{ row.patterns }}</span></div>
        <div class="trigger-tip-field"><span>通配</span><span>{{ row.wildcards.map((value) => `⟨${value}⟩`).join(' ') }}</span></div>
      </div>
    </div>
    <!-- 不在最底端时的悬浮球：窗口内底部居中，单击直接到底，到底后自动消失 -->
    <button
      v-if="sessionId && !atBottom"
      type="button"
      data-testid="scroll-to-bottom"
      aria-label="滚动到底部"
      class="absolute bottom-3 left-1/2 z-10 flex h-7 w-7 -translate-x-1/2 items-center justify-center rounded-full border border-[#555] bg-[#3c3c3c] text-[12px] text-[#d4d4d4] shadow-lg hover:bg-[#4a4a4a]"
      @click="scrollToBottom"
    >▼</button>
    <div
      v-if="menu.open"
      ref="menuEl"
      class="fixed z-[1100] min-w-36 border border-[#3c3c3c] bg-[#252526] py-1 shadow-lg"
      data-testid="xterm-ctx-menu"
      :style="{ left: menu.x + 'px', top: menu.y + 'px' }"
      @click.stop
    >
      <button
        class="flex w-full items-center gap-6 px-3 py-1 text-left hover:bg-[#04395e]"
        data-testid="xterm-ctx-copy-text"
        @click="pickCopy('text')"
      >复制文本</button>
      <button
        class="flex w-full items-center gap-6 px-3 py-1 text-left hover:bg-[#04395e]"
        data-testid="xterm-ctx-copy-ansi"
        @click="pickCopy('ansi')"
      >复制ANSI</button>
    </div>
  </div>
</template>

<style scoped>
:deep(.xterm-cursor) {
  display: none;
}
.trigger-mark {
  position: absolute;
  width: 1em;
  text-align: center;
  color: #d29922;
  line-height: 1;
  pointer-events: auto;
  user-select: none;
  cursor: default;
}
.trigger-tip {
  position: absolute;
  z-index: 20;
  max-width: 380px;
  overflow-y: auto;
  overflow-wrap: anywhere;
  padding: 8px 10px;
  border: 1px solid #3c3c3c;
  background: #252526;
  color: #d4d4d4;
  box-shadow: 0 4px 12px #0008;
  font-size: 12px;
  user-select: none;
  pointer-events: auto;
}
.trigger-tip-title { padding-bottom: 5px; border-bottom: 1px solid #3c3c3c; }
.trigger-tip-trigger { padding: 5px 0; }
.trigger-tip-trigger + .trigger-tip-trigger { border-top: 1px solid #3c3c3c; }
.trigger-tip-id { margin-bottom: 3px; }
.trigger-tip-field { display: grid; grid-template-columns: 36px minmax(0, 1fr); gap: 6px; }
</style>
