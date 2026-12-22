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
import { createBlinkMapper } from '../utils/blinkStyle.js'
import { applyTheme } from '../terminalTheme.js'
import { fetchSessionTriggers } from '../api/sessions.js'
import { registerTerminal, unregisterTerminal } from '../composables/terminalRegistry.js'
import { advance } from '../utils/terminalAdvance.js'
import { renderSegmentsToTerminal } from '../utils/linkRender.js'
import {
  anchorIndexFromRows,
  createSplitState,
  enterSplit,
  fromAbsSplitState,
  moveAnchor,
  shiftSplit,
  toAbsSplitState,
  wheelSteps,
  windowRange,
} from '../utils/terminalSplit.js'
import HistoryPane from './HistoryPane.vue'
import Splitter from './Splitter.vue'
import { nextFollowState, targetViewportLine } from '../utils/terminalScroll.js'
import { buildTooltipRows, computeMarkLayout } from '../utils/triggerMarks.js'
import { writeClipboard } from '../utils/clipboard.js'
import { copyWithFeedback } from '../composables/copyFeedback.js'
import { MONO_FONT_STACK } from '../fonts.js'
import { useMudSocket } from '../composables/useMudSocket.js'
import {
  TERMINAL_THEME,
  remeasureTerminal,
  waitForMonoFont,
} from '../composables/useXtermHost.js'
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
// 上半屏组件实例：复制入口要能从它拿选区（菜单 / Ctrl+R 在分屏态下常常是在上半屏选的字）
const historyPane = ref(null)
const markLayer = ref(null)
const tipEl = ref(null)
const marks = ref([])
const tip = reactive({ visible: false, left: 0, top: 0, rows: [], mark: null })
const menuEl = ref(null)
const menu = ref({ open: false, x: 0, y: 0 })
// 是否贴在最底端：悬浮球显隐只认 xterm 视口状态（viewportY vs baseY），不轮询 DOM。
const atBottom = ref(true)
// 跟随意图：用户是否希望新内容自动跟随到底部。
// 与 atBottom（瞬时位置）分开：atBottom 说「现在在哪」，followBottom 说「要不要跟着走」。
// xterm 内部也有一个类似的私有锁存器（BufferService.isUserScrolling），但应用读不到、
// 也改不了它 —— 所以这里自己维护一份意图。
//
// 关键：followBottom 是**用户意图**，只由用户操作改变（DOM scroll / 悬浮球 /
// 清屏 / 切会话），**不能**由程序性滚动或写入反推 —— 否则「程序性滚动」会被
// 误当成「用户想浏览历史」，重建路径的 keepBrowsing 判定随之走偏。
//
// 两套模式对这份意图的用法不同：
//   - 分屏模式：视口位置由应用层接管（见 reanchorViewport），followBottom/historyOffset
//     是**真正的意图**，写入后据此把视口钉回该在的位置。
//   - 连续模式：视口位置由 xterm 原生接管（锁存器），应用层不再主动定位，
//     这两个值只用于 UI（悬浮球、复位按钮）、重建后恢复浏览位置，以及
//     记录「当前浏览位置距底多少行」（重建后定位用）。
const followBottom = ref(true)
// 用户浏览历史时，视口距底部多少行（相对量：底部增长时这段历史整体往上走）
const historyOffset = ref(0)

/** 把当前视口意图写回会话 store（按会话持久化，切 tab/分栏后可恢复）。 */
function persistViewportIntent(sid = props.sessionId) {
  const target = sid ? store.eachSession[sid] : null
  if (!target) return
  target.viewportFollow = followBottom.value
  target.viewportOffset = historyOffset.value
}

/** 从会话 store 恢复视口意图（缺省=跟随底部）。 */
function restoreViewportIntent(sid = props.sessionId) {
  const target = sid ? store.eachSession[sid] : null
  followBottom.value = target?.viewportFollow !== false
  historyOffset.value = Number.isFinite(target?.viewportOffset) ? target.viewportOffset : 0
}
// ── 分屏滚动（docs/design/terminal-split.md）──────────────────────────────
// 分屏状态：{ expanded, anchorIndex, baseIndex }。anchorIndex 是消息在客户端缓存里的
// 绝对下标（不是 xterm marker —— marker 会被 reflow 与缓存裁剪破坏，见 §5.3）。
const split = ref(createSplitState())
// 滚轮累计量（同一方向累加，方向翻转清零；见 terminalSplit.wheelSteps）
let wheelCarry = 0

/** 把当前分屏状态按绝对消息下标写回会话 store（切 tab / 缓存裁剪后仍可恢复）。 */
function persistSplitState(sid = props.sessionId) {
  const target = sid ? store.eachSession[sid] : null
  if (!target) return
  target.splitState = toAbsSplitState(split.value, target.droppedLines ?? 0)
}

/** 从会话 store 恢复分屏状态；连续模式下不展开。 */
function restoreSplitState(sid = props.sessionId) {
  if (config.scrollMode !== 'split') {
    split.value = createSplitState()
    return
  }
  const target = sid ? store.eachSession[sid] : null
  split.value = fromAbsSplitState(target?.splitState, target?.droppedLines ?? 0)
}
// 上半屏渲染窗口最多显示多少条消息（只渲染窗口，不是全量 5000 条）
const HISTORY_WINDOW = 200
// 一格滚轮的像素阈值：一条消息 = 100px（deltaMode=1 时先按 40px/行换算）
const WHEEL_STEP_PX = 100
const WHEEL_LINE_PX = 40
// 拖动分隔线期间用本地值，松手才落盘（setSplitRatio 会发 PUT）
const splitRatioLocal = ref(0.5)
// 必须是响应式：splitRatio 是 computed，拖动期要切到本地值（普通 let 不会触发重算）
const draggingSplit = ref(false)
let term = null
let fit = null
let ro = null
let stopScrollbackSync = null
// xterm 的 viewport（可滚动的那个 DOM 元素）：滚轮只改它的 scrollTop，
// 必须直接听它的 scroll 事件才能即时同步悬浮球（见 onMounted 里滚动同步段的注释）。
let viewportEl = null
// 字体等待期间组件可能被卸载，卸载后不能再建终端（host 已为 null）
let unmounted = false

// 等等宽字体与重新量格宽已抽到 composables/useXtermHost.js（与回放终端共用）；
// 这里保留原有包装以维持调用点与组件内 `unmounted` 守卫。

function remeasure() {
  if (!term || unmounted) return
  remeasureTerminal(term)
}

// bufferLines / lineSources / lineSegments 从 eachSession（map）里取，不是数组
const lines = computed(() => store.eachSession[props.sessionId]?.bufferLines ?? [])
const sources = computed(() => store.eachSession[props.sessionId]?.lineSources ?? [])
const segmentsList = computed(() => store.eachSession[props.sessionId]?.lineSegments ?? [])

// 上半屏要渲染的消息窗口：以锚点结尾、最多 HISTORY_WINDOW 条。
// 只渲染窗口（不是全量缓存），且**不随新数据变化** —— 锚点是绝对下标，
// 新内容只会追加在它之后，窗口不动（选择因此不会被打断，§6.4）。
const splitMessages = computed(() => {
  const st = split.value
  if (!st.expanded) return []
  const ls = lines.value
  const { start, end } = windowRange(st.anchorIndex, ls.length, HISTORY_WINDOW)
  const out = []
  for (let i = start; i < end; i++) {
    out.push({
      index: i,
      seq: sources.value[i]?.seq ?? null,
      text: ls[i] ?? '',
      segments: segmentsList.value[i] ?? null,
      raw: sources.value[i]?.raw ?? null,
    })
  }
  return out
})

// 上半屏高度：拖动分隔线期间用本地值，否则跟配置走
const splitRatio = computed(() => (draggingSplit.value ? splitRatioLocal.value : config.splitRatio))

/**
 * 分裂瞬间的初始锚点：视口顶行落在哪条消息上。
 *
 * lineMeta 的 marker.line 只在定位这一瞬间用（reflow / 裁剪会破坏它）。定位到
 * lineMeta 条目后，取它写入时记下的绝对序号 absIndex，减去当前 droppedLines
 * 才是客户端缓存里的下标 —— 不能再用 written - lineMeta.length：lineMeta 靠
 * xterm 回收 marker 裁剪，缓存靠 store 裁剪，两条独立的头部裁剪量并不相等。
 */
function initialAnchorIndex() {
  if (!term || !lineMeta.length) return -1
  const absoluteRows = lineMeta.map((m) => m.marker.line)
  const local = anchorIndexFromRows(absoluteRows, term.buffer.active.viewportY)
  if (local < 0) return -1
  const abs = lineMeta[local].absIndex
  if (!Number.isFinite(abs)) return -1
  const dropped = store.eachSession[props.sessionId]?.droppedLines ?? 0
  return Math.max(0, abs - dropped)
}

/**
 * 滚轮：连续模式完全不拦；分屏模式全部由应用层接管（§6.3）。
 *
 * 走 xterm 官方的 `attachCustomWheelEventHandler` 而不是自己往 DOM 上挂监听：
 * `.xterm-viewport` 与 `.xterm-screen` 是**兄弟**节点（前者只是滚动条层），
 * 真实滚轮事件的目标是 `.xterm-screen`，挂在 viewport 上的捕获监听根本收不到
 * （2026-12-14 实测：菜单切到分屏后滚轮毫无反应，仍走 xterm 单屏滚动）。
 * 官方钩子由 xterm 在其 `.xterm` 根元素的 wheel 监听里最先调用，覆盖两个子节点；
 * 返回 false = 事件已被接管（xterm 不再滚动视口），返回 true = 交还原生。
 *
 * @returns {boolean} false = 已接管
 */
function onWheel(event) {
  if (unmounted || !term) return true
  if (config.scrollMode !== 'split') return true // 连续模式：交给 xterm 原生
  const raw = Number(event.deltaY) || 0
  if (!raw) return true
  const dy = event.deltaMode === 1 ? raw * WHEEL_LINE_PX : raw

  if (!split.value.expanded) {
    // 未展开 + 向下 → 原生（此时已在底部，向下本来就没动作）
    if (dy >= 0) return true
    const initial = initialAnchorIndex()
    // 视口上方没有历史（锚点在最顶 / 没有 lineMeta）→ 不分裂，交还原生
    if (initial <= 0) return true
    event.preventDefault()
    const { carry } = wheelSteps(dy, wheelCarry, WHEEL_STEP_PX)
    wheelCarry = carry
    split.value = enterSplit(initial)
    persistSplitState()
    return false
  }

  // 已展开：滚轮全部归上半屏，下半屏保持锁底跟随
  event.preventDefault()
  advanceAnchor(dy)
  return false
}

/**
 * 上半屏自身的滚轮：与终端里的滚轮走**同一套**锚点推进。
 *
 * 为什么必须单独接：上半屏是 Vue 树里 xterm 的**兄弟**，事件不会冒泡到 `.xterm` 根，
 * 所以 xterm 的 `attachCustomWheelEventHandler` 收不到它。用户读历史时鼠标就在上半屏，
 * 下滚本该回到初始锚点并合并 —— 不接就等于「卡在分屏态出不来」（2026-12-14 实测）。
 */
function onPaneWheel(event) {
  if (!split.value.expanded) return
  event.preventDefault()
  const raw = Number(event.deltaY) || 0
  if (!raw) return
  advanceAnchor(event.deltaMode === 1 ? raw * WHEEL_LINE_PX : raw)
}

/** 把一次滚轮量折算成锚点推进（两条入口共用：dy < 0 向上 / > 0 向下）。 */
function advanceAnchor(dy) {
  const { steps, carry } = wheelSteps(dy, wheelCarry, WHEEL_STEP_PX)
  wheelCarry = carry
  if (steps) {
    split.value = moveAnchor(split.value, steps, lines.value.length)
    persistSplitState()
  }
}

/**
 * 当前选区是否落在上半屏（分屏态且上半屏里有非折叠选区）。
 * 复制入口据此分流：上半屏是普通 DOM，xterm 的 `getSelectionPosition()` 看不到它。
 */
function paneCopyApi() {
  return split.value.expanded ? (historyPane.value?.copyApi ?? null) : null
}

function selectionInPane() {
  return !!paneCopyApi()?.hasSelection?.()
}

/** 分屏是否展开（Home 的 Ctrl+Z 只在展开时接管按键）。 */
function isSplitExpanded() {
  return !!split.value.expanded
}

/** 取消分屏：等价于「滚轮下滚回到初始锚点」的合并动作（§4.3）。 */
function collapseSplit() {
  if (!split.value.expanded) return
  split.value = createSplitState()
  wheelCarry = 0
  persistSplitState()
}

/** 分隔线拖动：只改本地比例；松手才落盘（高频 PUT 没必要）。 */
function startSplitResize() {
  draggingSplit.value = true
  splitRatioLocal.value = config.splitRatio
}
function resizeSplit(delta) {
  const h = root.value?.getBoundingClientRect?.().height || 0
  if (!h) return
  const next = splitRatioLocal.value + delta / h
  splitRatioLocal.value = Math.min(0.95, Math.max(0.05, next))
}
function endSplitResize() {
  if (!draggingSplit.value) return
  draggingSplit.value = false
  config.setSplitRatio(splitRatioLocal.value).catch(() => {})
}

/** 上半屏里的命令型链接：填进命令行（与终端里的链接同一条路径）。 */
function onHistoryLink(payload) {
  if (!payload || payload.kind !== 'command' || !payload.command) return
  if (!props.sessionId) return
  // 与终端里的命令型链接走同一条路径（sendLinkClick(sessionId, command)）
  sendLinkClick(props.sessionId, payload.command)
}

// 增量写游标：written = 已写入 xterm 的内容块数，writtenSid = 上次写入的会话。
// 同会话只补写新增块；切会话则 term.reset() 清屏并归零游标，重新写全量。
// 每块自带行结束符（server_text 原样带、info 由 toLines 补），这里只拼接，不补换行。
let written = 0
// reset 已排队等 write 队列排空（见 flush 的 reset 分支）
let resetPending = false
let blinkMapper = createBlinkMapper(config.blinkStyle, 'xterm')
// 重建 buffer 的整个过程（reset → 全量重写）期间为 true。
// 重建中 xterm 会自动把视口带到底，浏览器随之派发的 scroll 事件若在此刻更新
// 跟随意图，会把「用户正在浏览历史」误判成「想跟随」—— 重建期间不更新意图。
let rebuilding = false
let writtenSid = null
let writtenEpoch = -1
// 样式 epoch：BLINK 映射变了 → 已渲染的内容要按新映射重画（内容不变）。
// 与 renderEpoch 是两条独立的重建触发源：前者换内容/排版，后者只换画法。
let styleEpoch = 0
let writtenStyleEpoch = 0
// 上一次生效的 BLINK 样式（比对用，避免配置重载时无谓重画）。
// 初值取当前配置：watcher 的 immediate 首跑不算「变化」，否则挂载时会多一次重画。
let appliedBlinkStyle = Array.isArray(config.blinkStyle) ? [...config.blinkStyle] : []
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
  // 标记/提示叠在终端区内层（markLayer）里，坐标必须相对这个容器；
  // 用 root 会把上半屏历史窗 + 分隔条的高度也算进去，分屏时标记整体下偏。
  const layerEl = markLayer.value
  if (!screenEl || typeof screenEl.getBoundingClientRect !== 'function' || !layerEl || typeof layerEl.getBoundingClientRect !== 'function' || !term?.cols || !term?.rows) {
    metrics = null
    marks.value = []
    return
  }
  const screenRect = screenEl.getBoundingClientRect()
  const layerRect = layerEl.getBoundingClientRect()
  if (!screenRect.width || !screenRect.height) {
    metrics = null
    marks.value = []
    return
  }
  metrics = {
    cellW: screenRect.width / term.cols,
    cellH: screenRect.height / term.rows,
    originX: screenRect.left - layerRect.left,
    originY: screenRect.top - layerRect.top,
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

/**
 * 绑定 viewport 的 DOM scroll 监听（幂等：绑到同一个元素上时什么都不做）。
 *
 * xterm 5.5 的 term.reset() 不会重建 DOM（_setup 只重置 customKeyEventHandler），
 * 元素始终是同一个；但历史版本的 _setup 确实会重建整个 DOM。一旦重建，旧元素上的
 * 监听器随之失效 —— 用户的滚轮滚动再也收不到，跟随意图与悬浮球一起失灵。
 * 这里在每次 reset 之后重新确认一次，成本为零，换来「升级 xterm 也不会静默失灵」。
 */
function bindViewportScroll() {
  const el = term?.element?.querySelector('.xterm-viewport') ?? null
  if (el === viewportEl) return
  viewportEl?.removeEventListener('scroll', onViewportScroll)
  viewportEl = el
  viewportEl?.addEventListener('scroll', onViewportScroll, { passive: true })
  // 滚轮**不在这里挂**：改走 term.attachCustomWheelEventHandler(onWheel)，
  // 原因见 onWheel 的注释（viewport 收不到真实滚轮事件）。
}

function onViewportScroll() {
  // 先兜底：xterm 处理同一个 scroll 事件时可能把视口行号写成 NaN（见 repairViewportNaN）
  repairViewportNaN()
  // 分屏模式：下半屏恒为实时尾部。滚轮已由 onWheel 接管，但滚动条拖拽仍会
  // 产生 DOM scroll；这里不能把它当成“用户想浏览历史”，否则 followBottom 被
  // 置 false，后续 reanchorViewport()/resize 会把下半屏钉在错误位置（违反需求 3）。
  if (config.scrollMode === 'split') {
    followBottom.value = true
    historyOffset.value = 0
    if (!rebuilding) persistViewportIntent()
    if (!rebuilding) {
      const buf = term?.buffer?.active
      if (buf && Number.isFinite(buf.viewportY) && Number.isFinite(buf.baseY) && buf.viewportY < buf.baseY) {
        term.scrollToBottom()
      }
    }
    syncAtBottom()
    updateTriggerMarks()
    return
  }
  syncAtBottom()
  updateFollowState()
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

// 链接渲染（OSC 8 + 常显下划线）在 utils/linkRender.js：
// 纯函数、便于单测；含「链接体内复位后补回下划线」的处理。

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
  // 两种重建要分开处理：
  //   switched —— 换会话（换了内容，一律贴底）；
  //   reflowed —— 同会话按新列数重排（内容没换，用户正在浏览的那段历史要保住）。
  const switched = sid !== writtenSid
  if (switched) {
    writtenSid = sid
    reset = true
  }
  const epoch = session?.renderEpoch ?? 0
  const reflowed = !switched && epoch !== writtenEpoch
  const contentChanged = epoch !== writtenEpoch
  if (epoch !== writtenEpoch) {
    writtenEpoch = epoch
    reset = true
  }
  // 样式变化（BLINK 映射改了）→ 内容没变，但要**按新映射重画**已渲染的内容。
  // 与 renderEpoch 是两条独立的重建触发源：前者换内容/排版，后者只换画法。
  const styleChanged = styleEpoch !== writtenStyleEpoch
  if (styleChanged) {
    writtenStyleEpoch = styleEpoch
    reset = true
  }
  if (reset) {
    // 重排/切换会话时用户正在翻历史 → 重建后别把他拽回底部。
    // epochKind 区分「清空」与「重排」：清空是换内容，应贴底；重排是同内容换排版。
    // 纯样式变化（内容没动）同样要保住浏览位置。
    // 切换会话（switched）恢复该会话自己的视口意图（需求 2b），不是一律贴底。
    const pureStyleChange = styleChanged && !contentChanged
    const keepBrowsing = !followBottom.value && (
      pureStyleChange || switched || (reflowed && session?.epochKind === 'reflow')
    )
    // ★ term.reset() 不丢弃 xterm 的 write 队列（实测：reset 后未写完的数据照样落盘）。
    // 重新订阅 backfill 时队列里积着大量未写完数据，切会话立刻 reset 会让它们落进
    // 新会话 → 内容错乱 + ydisp/ybase 错乱（用户实测：点悬浮球回底后切 Tab 跳回首行）。
    // 先用空 write 的 callback 等队列排空，再 reset + 重写全量。
    const sidAtReset = sid
    resetPending = true
    rebuilding = true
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
      blinkMapper.reset?.()
      term.reset()
      // reset 重建 buffer → 幂等地重新确认一次滚轮监听（见 bindViewportScroll 注释）
      bindViewportScroll()
      disposeMeta()
      metrics = null
      written = 0
      lastDropped = store.eachSession[sidAtReset]?.droppedLines ?? 0
      // 清空缓冲 → 上半屏关闭；换会话时上半屏由会话 watcher 恢复该会话自己的快照。
      // 同会话 reflow（改字号 / 改列数）不动上半屏 —— 锚点是消息下标，不依赖 marker；
      // 纯样式变化（BLINK 映射改了）内容没变 → 上半屏同样保持不动。
      if (!switched && !pureStyleChange && session?.epochKind !== 'reflow') {
        split.value = createSplitState()
        persistSplitState(sidAtReset)
      }
      nextRow = null
      nextCol = null
      // reset 分支（切会话 / 清 buffer）不触发 onScroll，这里兜底同步悬浮球状态
      syncAtBottom()
      writePending(() => {
        if (unmounted) return
        if (keepBrowsing) {
          // 重排：视口停在同一段历史上（距底部的行数不变），由 reanchorViewport 定位
          reanchorViewport()
        } else {
          // 换会话 / 清缓冲：重建后一律贴底（不再还原原位置），必须等全量重写完成再钉
          stickToBottom()
        }
        rebuilding = false
      })
    })
    return
  }
  const droppedDelta = dropped - lastDropped
  // written 是「相对当前 cache 的已写下标」，最小为 0：挂载前 store 就已裁剪时
  // 不能再减，否则 slice(负数) 靠负索引巧合取对，但绝对序号会算错。
  written = Math.max(0, written - droppedDelta)
  lastDropped = dropped
  // 缓存头部裁掉几条，锚点（数组下标）就跟着回退几条 —— 否则同一个下标
  // 会指向更新的消息，上半屏随新数据一路前滑（§5.3）。
  if (droppedDelta > 0) {
    split.value = shiftSplit(split.value, droppedDelta)
    persistSplitState(sid)
  }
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
  const from = written
  const newTexts = ls.slice(from)
  const newSrc = sources.value.slice(from)
  const newSegments = segmentsList.value.slice(from)
  const tabstop = session?.tabstop ?? 8
  // 只保留每条消息的**行跨度**：绝对行号在 scrollback 饱和后不再随 ybase 增长，
  // 与真实光标越差越远；跨度是相对量，不受饱和影响。
  const rows = [S]
  const renderedChunks = []
  let predictedRow = S
  for (let i = 0; i < newTexts.length; i++) {
    const text = newTexts[i]
    // advance() 只能看纯文本（不含 OSC 8/映射后 ANSI）——链接/BLINK 映射只用于渲染。
    ;[predictedRow, col] = advance(text, predictedRow, col, term.cols, tabstop)
    rows.push(predictedRow)
    const linked = renderSegmentsToTerminal(newSegments[i])
    const rendered = linked != null ? linked : text
    renderedChunks.push(blinkMapper(rendered))
  }
  // 立即推进游标：write 是排队的，下一次 flush 可能在本批回调之前发生
  nextRow = predictedRow
  nextCol = col
  written = ls.length
  const dropped = session?.droppedLines ?? 0
  term.write(renderedChunks.join(''), () => {
    const E = cursorRow()
    // marker 偏移从真实光标往回按跨度累加：饱和后 registerMarker 落在
    // ybase + y + offset，用真实 E 作基准才不会把 marker 推到缓冲外（垃圾 line
    // 会让 trimMeta 失效、initialAnchorIndex 定位错条目）。
    const offsets = new Array(newTexts.length)
    let acc = 0
    for (let i = newTexts.length - 1; i >= 0; i--) {
      // 先累加本条跨度：末条若带尾换行，真实光标已在下一行，起点要回退一整条跨度。
      acc += rows[i + 1] - rows[i]
      offsets[i] = -acc
    }
    for (let i = 0; i < newTexts.length; i++) {
      lineMeta.push({
        seq: newSrc[i]?.seq ?? null,
        raw: newSrc[i]?.raw ?? null,
        triggered: newSrc[i]?.triggered ?? [],
        // 写入时的绝对序号（下标 + 已丢弃数）：缓存裁剪后仍能定位同一条消息。
        absIndex: from + i + dropped,
        marker: term.registerMarker(offsets[i]),
        endsNL: /\r?\n$/.test(newTexts[i]),
      })
    }
    // 本批是最后一批排队写入时用真实光标重新对齐：预测值与 E 的偏差不再跨批累积。
    // 若后面还有批次，它们的预测起点已经沿用本批终点，不能在这里覆盖。
    if (nextRow === predictedRow) {
      nextRow = E
      nextCol = term.buffer.active.cursorX
    }
    trimMeta()
    if (!metrics) measureMetrics()
    updateTriggerMarks()
    onWritten?.()
    // 写入完成后的视口定位（两种模式语义不同）：
    //   - 分屏模式：下半屏恒为实时尾部 → 视口由应用层钉底（reanchorViewport）；
    //   - 连续模式：视口默认交给 xterm 原生（锁存器），增量写入后不按「距底部行数」
    //     重定位（那会把视口主动下推，见 docs/design/terminal-split.md §6.10.2）。
    //     这里只刷新「当前浏览位置距底多少行」（重建后定位用）。
    //     例外：用户意图仍是跟随（followBottom=true，没有用户上滚事件），但视口实际
    //     不在底部 —— 说明 xterm 的 isUserScrolling 锁存器误置。此时纠正回底部，
    //     只修这一种异常，不把“用户正在浏览历史”误拉回底。
    if (config.scrollMode === 'split') {
      reanchorViewport()
    } else {
      const intendedFollow = followBottom.value
      updateFollowState()
      if (intendedFollow) {
        const buf = term.buffer.active
        if (Number.isFinite(buf.viewportY) && Number.isFinite(buf.baseY) && buf.viewportY < buf.baseY) {
          stickToBottom()
        }
      }
    }
  })
}

/** 选区覆盖的整行，按每条的 [start,end] 取回原始 server_text。 */
async function copyANSI() {
  // 上半屏（分屏历史窗）有选区 → 由它按整条消息取 raw（与终端同一粒度）
  const pane = paneCopyApi()
  if (pane?.hasSelection?.()) {
    const r = await pane.copyANSI()
    if (!r?.ok) return r || { ok: false, reason: 'no-selection' }
    return { ok: true, chars: r.text.length, messages: r.count, text: r.text }
  }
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
  const pane = paneCopyApi()
  if (pane?.hasSelection?.()) return pane.copyText()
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
  hasSelection: () => selectionInPane() || !!term?.getSelectionPosition(),
  // Home 的 Ctrl+C：选区在上半屏时不拦截，交给浏览器原生 copy（HistoryPane 会写 text/html）
  selectionInPane,
  // 分屏：Home 的「视图 → 取消分屏」/ Ctrl+Z 从注册表取当前会话的这一个
  isSplitExpanded,
  collapseSplit,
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
 * 视口行号兜底：xterm 把 ydisp 写成 NaN 时把它复位。
 *
 * 缺陷背景（xterm 5.5）：Viewport._handleScroll（browser/Viewport.ts:185）用
 * `Math.round(scrollTop / _currentRowHeight)` 从 DOM 滚动位置反推行号；
 * 行高未就绪时 _currentRowHeight = 0（Viewport.reset() 会清零，
 * browser/Viewport.ts:91-101；字体没量好时同样是 0）→ 0/0 = NaN →
 * scrollLines(NaN) → BufferService.scrollLines 的
 * `Math.max(Math.min(ydisp + disp, ybase), 0)` 把 ydisp 写成 NaN
 * （common/services/BufferService.ts:140）。
 *
 * 后果：viewportY 恒为 NaN —— 贴底 / 重锚 / 悬浮球全部失效，
 * xterm 也画不出内容（renderer 按 ydisp 取行）。
 *
 * 公开 API 修不了：scrollToBottom 会算成 ybase - NaN = NaN。
 * 只有内部 buffer 的 ydisp 是可写字段（common/buffer/Buffer.ts:30；
 * 公共 IBuffer 类型里也是可写的：common/buffer/Types.d.ts:15）。
 *
 * 复位到哪：按应用自己的跟随意图（followBottom / historyOffset）回到用户
 * 原本在看的位置；意图不可用时退而贴底 —— 绝不落到最顶端
 * （与「显示开关重建缓冲」的兜底策略一致）。
 *
 * @returns {boolean} 是否发生了复位
 */
function repairViewportNaN() {
  const view = term?.buffer?.active
  if (!view || Number.isFinite(view.viewportY)) return false
  // 内部 buffer（公开视图的底层对象）：ydisp 是可写字段（common/buffer/Buffer.ts:30）
  const inner = term?._core?.buffers?.active
  if (!inner) return false
  const target = targetViewportLine({
    follow: followBottom.value,
    baseY: view.baseY,
    offset: historyOffset.value,
  })
  inner.ydisp = target === null ? view.baseY : target
  // DOM 的 scrollTop 由 xterm 自己算（ydisp * 行高）：让它重新同步一次滚动区，
  // 不动缓冲内容（scrollback ±1 那套会把最旧的一行裁掉，不该在这里用）。
  term?._core?.viewport?.syncScrollArea?.()
  syncAtBottom()
  return true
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

/**
 * 同步「跟随意图」：用户是否希望新内容自动跟随到底部。
 *
 * 与 atBottom 分开的原因：atBottom 是**瞬时位置**（现在在哪），followBottom 是
 * **意图**（要不要跟着走）。位置由 xterm 的私有锁存器 BufferService.isUserScrolling
 * 决定，应用读不到也改不了 —— 只能自己记一份意图。
 *
 * 分屏模式下视口位置由应用层接管（按这份意图定位）；连续模式下视口交给 xterm 原生，
 * 这里只刷新「当前浏览位置距底多少行」（重建后定位用），**不移动视口**。
 *
 * 推导规则见 utils/terminalScroll.js（纯函数，含重建期与脏值的处理）。
 */
function updateFollowState() {
  if (!term) return
  const buf = term.buffer.active
  const next = nextFollowState({
    rebuilding,
    viewportY: buf.viewportY,
    baseY: buf.baseY,
    current: { follow: followBottom.value, offset: historyOffset.value },
  })
  followBottom.value = next.follow
  historyOffset.value = next.offset
  if (!rebuilding) persistViewportIntent()
}

/**
 * DOM 侧是否真的贴在底部。
 *
 * xterm 的 DOM scrollTop 与 buffer 状态是两套状态：viewport 的滚动条位置由
 * _innerRefresh 用 `ydisp * 行高` 重算，行高还没量好时会算成 0 → 画面停在首行，
 * 而 buffer 仍认为在底部。
 *
 * 量不出布局时（happy-dom / 元素不可见）返回 true —— 判定不出就交给 buffer 状态，
 * 不让悬浮球凭空出现。
 */
function domAtBottom() {
  const vp = viewportEl
  if (!vp) return true
  if (!vp.clientHeight || !vp.scrollHeight) return true
  return vp.scrollTop + vp.clientHeight >= vp.scrollHeight - 1
}

/**
 * 把视口拉回它该在的位置。
 *
 * 只在两种场景调用：
 *   1) 分屏模式：下半屏恒为实时尾部 → 视口由应用层钉底；
 *   2) buffer 重建后（切会话 / 清缓冲 / 重排 / 纯样式变化）：xterm 的锁存器被
 *      reset() 清零、原生无从恢复重建前的浏览位置 → 由这里按应用记下的浏览偏移
 *      把它摆回去。
 *
 * **连续模式的增量写入不走这里**：视口交给 xterm 原生（见 writePending 的分流注释）。
 * 原生语义是「用户正在看的那一段内容不动」，而这里按「距底部多少行」定位 ——
 * 底部长一行、目标行也跟着长一行 → 视口被主动下推 → 用户看的内容随新内容一起滚动。
 *
 * 锁存器被误置时（xterm 认为用户在浏览、实际想跟随底部）：这里读不到锁存器的值，
 * 只能在视口被拽偏之后按应用自己的意图重新定位：
 *   - 跟随意图 true  → 视口必须贴着底部（偏离就拉回，等于清掉 xterm 的锁存器）；
 *   - 跟随意图 false → 视口必须停在用户浏览的那一段（距底部的行数不变）。
 *
 * 浏览位置**不可达**时（内容变短了，浏览的那一段已不在新内容里）：退而贴底。
 * 绝不落到最顶端 —— 那是几千行前的旧内容，用户完全迷失（用户实测：切换
 * 「视图 → 显示」里的开关后终端跳到最顶端）。
 */
function reanchorViewport() {
  if (!term) return
  // 视口行号可能是 NaN（xterm 在行高未就绪时算出来的）→ 先复位再定位
  repairViewportNaN()
  const buf = term.buffer.active
  // offset（距底部的行数）到达/超出内容高度 → 目标行会被夹到 0（最顶端）→ 改为贴底
  if (!followBottom.value && historyOffset.value >= buf.baseY) {
    stickToBottom()
    return
  }
  const target = targetViewportLine({
    follow: followBottom.value,
    baseY: buf.baseY,
    offset: historyOffset.value,
  })
  if (target === null) return
  if (buf.viewportY === target) return
  if (followBottom.value) term.scrollToBottom()
  else term.scrollToLine(target)
}

// 强制贴底：**只动 buffer 状态**，DOM 交给 xterm 自己同步。
//
// 为什么不能自己写 DOM 的 scrollTop：
// xterm 只有在自己的 _innerRefresh() 里改 scrollTop 时才会置 _ignoreNextScrollEvent
// （Viewport.ts:135-140），应用手动赋值不会置这个标志 → 随后的 scroll 事件被
// Viewport._handleScroll 当成「用户滚动」：按 scrollTop 反推 ydisp，scrollTop 偏小
// 就把视口拽上去，并把 BufferService.isUserScrolling 置位 —— 之后新内容再也不
// 跟随底部（用户实测：偶发「新内容上不来」）。
//
// 而 xterm 自己的同步是可靠的：reset / 写入 / 尺寸变化都会触发 syncScrollArea →
// _innerRefresh 用 `ydisp * 行高` 重算 scrollTop，并置 _ignoreNextScrollEvent
// 保护自己那次赋值不被当成用户滚动。
//
// 行高还没量好时 _innerRefresh 会把 scrollTop 算成 0（画面停在首行），所以贴底后
// 校验一次 DOM：没跟上就借 xterm 自己监听的公开事件强制同步滚动区，再下一帧复查。
function stickToBottom(attempt = 0) {
  term.scrollToBottom()
  followBottom.value = true
  historyOffset.value = 0
  persistViewportIntent()
  syncAtBottom()
  if (attempt >= 3 || domAtBottom() !== false) return
  // 已在底部时 scrollToBottom() 是 no-op（scrollLines(0) 不发事件 → 不触发
  // syncScrollArea）。Viewport 监听 scrollback 变化（xterm 5.5 Viewport.ts:81），
  // 同值不 fire，所以 +1 再改回，走 xterm 自己的同步而不是手写 scrollTop。
  const limit = store.bufferLimit
  term.options.scrollback = limit + 1
  term.options.scrollback = limit
  requestAnimationFrame(() => {
    if (unmounted) return
    stickToBottom(attempt + 1)
  })
}

/** 悬浮球单击：直接到底（并把跟随意图恢复成「跟随」）。 */
function scrollToBottom() {
  if (!term) return
  followBottom.value = true
  historyOffset.value = 0
  persistViewportIntent()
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
  // reset 后重新确认一次滚轮监听（幂等，见 bindViewportScroll 注释）
  bindViewportScroll()
  disposeMeta()
  written = 0
  writtenSid = null
  writtenEpoch = -1
  lastDropped = 0
  nextRow = null
  nextCol = null
  // 清屏后视口是空的，跟随意图回到「跟随」，分屏收起
  followBottom.value = true
  historyOffset.value = 0
  persistViewportIntent()
  split.value = createSplitState()
  persistSplitState()
  syncAtBottom()
}

watch(
  () => props.sessionId,
  (sid, old) => {
    if (old) {
      persistViewportIntent(old)
      persistSplitState(old)
      unregisterTerminal(old, api)
    }
    if (sid) registerTerminal(sid, api)
    // 换会话 → 恢复目标会话自己的分屏快照（未分屏会话则收起）；
    // 放在 watcher 里而不是只靠 flush 的 reset 分支，是因为新会话可能还没内容可写
    // （flush 不触发），此时若等 flush 会残留上一个会话的历史窗。
    if (sid !== old) {
      restoreSplitState(sid)
      wheelCarry = 0
    }
    // 切会话时把当前列数写给新会话的 store 项（immediate 首跑时 term 还没建）
    if (sid && term) store.setTerminalCols(sid, term.cols)
    if (!sid) {
      // 关掉最后一个标签：清空显示
      clearTerminal()
    } else if (term) {
      // 分屏模式下下半屏恒为实时尾部；连续模式恢复该会话自己的视口意图（需求 2b）。
      // 真正定位在 flush() 的 reset 分支里 —— scroll/定位跑在 term.reset()
      // 之前会被 reset 抵消，所以那里重写完全量后再按意图定位。
      if (config.scrollMode === 'split') {
        followBottom.value = true
        historyOffset.value = 0
        persistViewportIntent(sid)
      } else {
        restoreViewportIntent(sid)
      }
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
    // scrollback 必须与「每会话消息缓存上限」同源（后端 client.buffer_lines）：
    // 固定值会让连续模式的上翻深度、以及分屏时「视口顶行 → 初始锚点」的定位都对不上
    // （见 pymud/docs/design/terminal-split.md §6.8）。
    scrollback: store.bufferLimit,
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
    theme: { ...(config.terminalTheme || TERMINAL_THEME) },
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
  // 注意：这里**不**刷新 followBottom/historyOffset —— 它们是「用户意图」，
  // 只该由用户操作（DOM scroll / 悬浮球 / 清屏 / 切会话）改变。
  // 程序性滚动（scrollToLine / scrollLines）也会 fire onScroll，若在这里按位置
  // 反推意图，程序性滚动就会被误当成「用户想浏览历史」—— 重建路径的
  // keepBrowsing 判定随之走偏（切会话/重排后该不该保留浏览位置）。
  term.onScroll(() => { repairViewportNaN(); syncAtBottom(); updateTriggerMarks() })
  fit = new FitAddon()
  term.loadAddon(fit)
  // emoji 等非 BMP 字符的列宽：xterm 默认只带 Unicode 6.0 表，UnicodeV6.wcwidth()
  // 对非 BMP 只认 0x20000-0x3FFFD 两段 CJK 扩展区，emoji 整段 0x1F000-0x1FFFF 落到
  // `return 1` —— 👍 被判 1 格，而字形本身 2 格宽，TextureAtlas 按 chWidth 裁剪
  // 绘制 → 右半被裁，且 buffer 里只占 1 列 → 后续字符整体错位。Unicode 11 表判 2 格。
  term.loadAddon(new Unicode11Addon())
  term.unicode.activeVersion = '11'
  term.open(host.value)
  // 上限跟随后端配置异步到达：xterm 允许运行期改 scrollback（BufferSet 会按新值
  // 重排/裁剪，见 xterm 源码 browser/services/BufferSet.ts），不必重建终端。
  // 构造时已按 store.bufferLimit 设过一次，这里只处理「配置晚于挂载到达」。
  // 见 pymud/docs/design/terminal-split.md §6.8。
  stopScrollbackSync = watch(
    () => store.bufferLimit,
    (limit) => {
      if (term && term.options.scrollback !== limit) term.options.scrollback = limit
    },
  )
  watch(() => config.blinkStyle, (styles) => {
    const list = Array.isArray(styles) ? styles : []
    const changed = appliedBlinkStyle.join('|') !== list.join('|')
    appliedBlinkStyle = list
    blinkMapper = createBlinkMapper(list, 'xterm')
    // 样式真的变了 → 已渲染的内容要按新映射重画（回放终端走 rewrite('reflow')，
    // 实时终端这里走 styleEpoch → flush() 的 reset + 全量重写）。
    // 只换样式不换内容：浏览位置与上半屏历史窗都保持不动。
    if (!changed) return
    styleEpoch += 1
    flush()
  }, { immediate: true, deep: true })
  watch(() => config.terminalTheme, (theme) => {
    if (term) applyTheme(term, theme || TERMINAL_THEME)
  }, { immediate: true, deep: true })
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
  bindViewportScroll()
  // 分屏滚轮的唯一入口（官方钩子，见 onWheel 注释）。幂等：重复注册只是覆盖回调。
  term.attachCustomWheelEventHandler(onWheel)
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
      // 贴底保持：用「跟随意图」而不是瞬时位置 —— 用户在翻历史时（位置不在底部，
      // 但意图仍是跟随之外的浏览）不能因为 resize 被拽回底部。
      const stick = followBottom.value
      fit.fit()
      measureMetrics()
      if (stick) term.scrollToBottom()
      else reanchorViewport()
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

// 模式切换 §4.2：
//   → split：先把视口拉回底部（下半屏恒为实时尾部，否则「锁底跟随」的前提不成立），
//            用户随后第一次上滚才分裂；
//   → continuous：上半屏立即收起，滚轮立刻交还 xterm。
watch(
  () => config.scrollMode,
  (mode) => {
    if (mode !== 'split') {
      split.value = createSplitState()
      store.clearAllSplitStates()
      wheelCarry = 0
      return
    }
    wheelCarry = 0
    split.value = createSplitState()
    persistSplitState()
    followBottom.value = true
    historyOffset.value = 0
    persistViewportIntent()
    stickToBottom()
  },
)

// 配置里的比例变化（别处写入 / 配置页改动）→ 同步本地值（拖动期间不打断）
watch(
  () => config.splitRatio,
  (value) => {
    if (!draggingSplit.value) splitRatioLocal.value = value
  },
  { immediate: true },
)

// 「视图 → 终端字体 / 终端字号」改的是全局选择：同步进本分栏的 xterm 并重新量格宽。
// 字体没加载成就不切（量到回退字体会把中文画到错列），保持当前显示。
watch([termFont, termFontSize], async ([font]) => {
  const usable = font ? await ensureTermFontLoaded(font) : true
  if (!term || unmounted) return
  // 跟随意图（不是瞬时位置）：用户在翻历史时改字号不能被拽回底部
  const stick = followBottom.value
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
  if (stick) term.scrollToBottom()
  else reanchorViewport()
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
  if (stopScrollbackSync) stopScrollbackSync()
  stopScrollbackSync = null
  window.removeEventListener('resize', measureMetrics)
  // 滚轮的 DOM scroll 监听挂在 viewport 上，term.dispose() 前先摘掉，避免残留引用
  viewportEl?.removeEventListener('scroll', onViewportScroll)
  viewportEl = null
  if (term) {
    disposeMeta()
    term.dispose()
  }
})

defineExpose({
  copyText,
  copyANSI,
  hasSelection: api.hasSelection,
  getTerminal: () => term,
  getLineMeta: () => lineMeta,
  getTriggerMarks,
  // 供测试与父组件观测 / 操作分屏状态（展开与否、锚点下标、取消分屏）
  getSplitState: () => split.value,
  isSplitExpanded,
  collapseSplit,
})
</script>

<template>
  <div ref="root" class="relative flex h-full w-full flex-col" @contextmenu="onContextMenu">
    <!-- 上半屏（历史窗）：只在分屏态渲染。独立 DOM 读客户端缓存，不是第二个 xterm -->
    <HistoryPane
      v-if="split.expanded"
      ref="historyPane"
      :messages="splitMessages"
      :ratio="splitRatio"
      @link-activate="onHistoryLink"
      @wheel="onPaneWheel"
    />
    <Splitter
      v-if="split.expanded"
      orientation="h"
      @start="startSplitResize"
      @delta="resizeSplit"
      @end="endSplitResize"
    />
    <!-- 终端区：markLayer / 提示 / 悬浮球都以它为定位基准（不再含上半屏高度） -->
    <div class="relative min-h-0 flex-1">
      <div ref="host" class="h-full w-full overflow-hidden bg-[var(--pymud-window-bg)] p-1" />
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
      class="absolute bottom-3 left-1/2 z-10 flex h-7 w-7 -translate-x-1/2 items-center justify-center rounded-full border border-[var(--pymud-ui-border)] bg-[var(--pymud-ui-surface-2)] text-[12px] text-[var(--pymud-ui-fg)] shadow-lg hover:bg-[var(--pymud-ui-surface-2)]"
      @click="scrollToBottom"
    >▼</button>
    <div
      v-if="menu.open"
      ref="menuEl"
      class="fixed z-[1100] min-w-36 border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] py-1 shadow-lg"
      data-testid="xterm-ctx-menu"
      :style="{ left: menu.x + 'px', top: menu.y + 'px' }"
      @click.stop
    >
      <button
        class="flex w-full items-center gap-6 px-3 py-1 text-left hover:bg-[var(--pymud-window-hover)]"
        data-testid="xterm-ctx-copy-text"
        @click="pickCopy('text')"
      >复制文本</button>
      <button
        class="flex w-full items-center gap-6 px-3 py-1 text-left hover:bg-[var(--pymud-window-hover)]"
        data-testid="xterm-ctx-copy-ansi"
        @click="pickCopy('ansi')"
      >复制ANSI</button>
      </div>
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
  color: var(--pymud-ui-warning);
  line-height: 1;
  pointer-events: auto;
  user-select: none;
  cursor: default;
}
/* .trigger-tip* 系列已提到全局 style.css（回放终端共用同一份提示框样式）。 */
</style>
