<script setup>
// 回放终端：**新引擎宿主**（v2）—— 只读、无 WS、静态回看。
//
// 与实时终端（`components/terminal/TerminalView.vue`）的差别只有三处：
//   · **不接 WS**：内容全部来自 REST（`stores/replay.js` 的 items）；
//   · **每次整体重写**：回放是静态回看 → 改筛选 / 改时间戳档位都要 RIS 复位
//     后整段重写（与实时终端的 `rebuild()` 同一条路）；
//   · **无分屏 / 无光标 / 不画命令型链接**。
//
// **渲染口径与实时终端同源**（M6 / 专文 §7.6）：
//   · 宽度裁决第一层（`width/replace.ts` 的 1:1 码位替换）在**写入引擎前**做；
//   · 物理行 / 折行由**行来源层**（`terminal/source/replaySource.ts`）按引擎口径算；
//   · 渲染时替身码位由渲染层反查回原字符（`view/renderOps.ts`）。
//   → 同一段日志，回放里与实时里**逐行对齐**。
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useReplayStore } from '../stores/replay.js'
import { useConfigStore } from '../stores/config.js'
import { mountTerminal } from '../terminal/view/mount.ts'
import { createViewportController } from '../terminal/view/viewport.ts'
import { createReplaySource } from '../terminal/source/replaySource.ts'
import { cellAtPoint } from '../terminal/view/selectionHit.ts'
import { defaultReplacer } from '../terminal/width/replace.ts'
import { createWheelScrollReader } from '../terminal/view/scroll.ts'
import {
  alignCellHeightToDevicePixels,
  alignCellWidthToDevicePixels,
  cellHeightFor,
  cellWidthFor,
  fitGridWithPadding,
  lineBoxHeightOf,
  measureCellWidth,
  measureFontMetrics,
} from '../terminal/view/canvas2d/geometry.ts'
import { buildTooltipRows, TRIGGER_TIP_HIDE_DELAY_MS } from '../utils/triggerMarks.js'
import { writeClipboard } from '../utils/clipboard.js'
import { copyWithFeedback } from '../composables/copyFeedback.js'
import { useContextMenu, COPY_MENU_ITEMS_NO_VT } from '../composables/useContextMenu.js'
import CopyContextMenu from './terminal/CopyContextMenu.vue'
import TriggerTip from './terminal/TriggerTip.vue'
import { markColumn, replayTriggerMarks } from '../terminal/view/triggerMark.ts'
import {
  ensureDefaultFontLoaded,
  ensureTermFontLoaded,
  termFont,
  termFontSize,
  termFontStack,
  wideFallbackReady,
} from '../termFont.js'
import { MONO_FONT_STACK } from '../fonts.js'

const store = useReplayStore()
const config = useConfigStore()

const hostEl = ref(null)
const canvasEl = ref(null)
/** 画布相对宿主的偏移（由 padding + 纵向余量分摊决定；响应式供模板定位）。 */
const canvasOffset = ref({ left: 0, top: 0 })

/** 终端宿主（`terminal/view/mount.ts`）。 */
let terminal = null
/** 视口控制器（引擎的原生滚动）。 */
let viewport = null
/** 回放源（引擎输入 + 客户端行映射）。 */
let replaySource = null
/** 几何量。 */
let geometry = { cols: 80, rows: 24, cellWidth: 8, cellHeight: 16, leftOffset: 0, topOffset: 0 }
/** 待画帧的句柄。 */
let frameHandle = null
/** 已卸载（异步回调里要判）。 */
let disposed = false
/** 高亮的 seq（行级高亮；null = 不高亮）。 */
let highlightedSeq = null
/** 上一次滚动后是否已经在顶部 / 底部（避免重复触发翻页）。 */
let atTopEdge = true
let atBottomEdge = true
/** 拖选中。 */
let dragging = false
/** 最近一帧的触发标记（悬停命中用）。 */
let lastMarks = []
/** 滚轮读取器（**跨事件复用** —— 像素模式的余量要累积）。 */
let wheelReader = null

/**
 * 悬停提示框的状态（`visible = false` = 不显示）。
 *
 * ⚠️ **与实时终端同一份组件**（`components/terminal/TriggerTip.vue`）→
 *   格式与内容**结构上**一致，不是「抄一份模板」。
 */
const triggerTip = ref({ visible: false, anchorX: 0, anchorY: 0, rows: [] })

/** 收起提示框的延时器（null = 没有待收起的）。 */
let triggerTipHideTimer = null

/** 设备像素比。 */
function devicePixelRatio() {
  return (typeof window !== 'undefined' && window.devicePixelRatio) || 1
}

/** 量一次格宽（换字体 / 换字号后要重量）。量不到就退回口径兜底值。 */
function measuredCellWidth() {
  try {
    return measureCellWidth(termFontStack(), termFontSize.value)
  } catch {
    return null
  }
}

/** 量字体的行框高（格高下限）。量不到 → 0 → 不设下限。 */
function measureLineBoxHeight() {
  try {
    return lineBoxHeightOf(measureFontMetrics(termFontStack(), termFontSize.value))
  } catch {
    return 0
  }
}

/** 几何口径（与实时终端同一条：`terminal-render-layer-spec.md` §9 R1/R4/R8）。 */
function cellMetrics() {
  const fontSize = termFontSize.value
  const baseCellWidth = measuredCellWidth() ?? fontSize * 0.5
  return {
    cellWidth: alignCellWidthToDevicePixels(cellWidthFor(baseCellWidth, 1), devicePixelRatio()),
    // 格高也做设备像素对齐（D20，与实时终端同一条口径）。
    cellHeight: alignCellHeightToDevicePixels(
      cellHeightFor(fontSize, 1, measureLineBoxHeight()),
      devicePixelRatio(),
    ),
  }
}

/** 按容器尺寸算列数 / 行数（扣除四边 padding，并记录网格原点）。 */
function fitGeometry() {
  const host = hostEl.value
  const { cellWidth, cellHeight } = cellMetrics()
  const fit = fitGridWithPadding(
    host?.clientWidth ?? 0,
    host?.clientHeight ?? 0,
    config.terminalPadding,
    cellWidth,
    cellHeight,
    devicePixelRatio(),
  )
  geometry = {
    cols: fit.cols,
    rows: fit.rows,
    cellWidth,
    cellHeight,
    leftOffset: fit.leftOffset,
    topOffset: fit.topOffset,
  }
  canvasOffset.value = { left: fit.leftOffset, top: fit.topOffset }
  // 几何变了 → 滚轮读取器的环境量也变了 → 重建（否则按旧行高换算行数）。
  wheelReader = null
  return geometry
}

/** 当前生效的字体族（用户选的字体没就位 → 退回等宽栈）。 */
function fontFamily() {
  return termFont.value ? termFontStack() : MONO_FONT_STACK
}

/**
 * 触发器标记的计算器（D31）—— 与实时终端**同一条路径**。
 *
 * **标记不再写进文本**（行首的「标记槽」已移除）→ 改成**渲染层装饰**：
 * 画在**最后一列**、**消息的首行**（`terminal/view/triggerMark.ts` 的
 * `replayTriggerMarks`）。
 *
 * **行号空间**：回放的内容**整段**写进引擎 → 客户端行号**就是**引擎的绝对行号
 * → 视口行号 = 绝对行号 − 视口偏移。
 */
function triggerMarkProvider() {
  if (!terminal || !replaySource) {
    lastMarks = []
    return []
  }
  // 回放页独立开关（默认开；不进 Settings，仅本次回放页打开期间生效）：
  // 关闭 → 不产出标记（悬停提示一起消失）。
  if (!store.showTriggerMarks) {
    lastMarks = []
    return []
  }
  const info = terminal.engine.viewportInfo()
  const marks = replayTriggerMarks({
    messages: replaySource.source.messages(),
    triggeredAt: (index) => store.lineSources[index]?.triggered ?? [],
    offset: info.offset,
    rows: geometry.rows,
    column: markColumn(geometry.cols),
  })
  lastMarks = marks
  return marks
}

/** 排一帧（重画 + 画行级高亮）。 */
function drawFrame() {
  frameHandle = null
  if (!terminal || disposed) return
  terminal.render(triggerMarkProvider)
  drawHighlight()
}

/** 排一帧（合并到下一帧动画）。 */
function scheduleRender() {
  if (frameHandle !== null) return
  frameHandle = requestAnimationFrame(drawFrame)
}

/** 行级高亮（定位到的 seq 那一行）。 */
function drawHighlight() {
  const canvas = canvasEl.value
  if (!canvas || highlightedSeq == null || !replaySource) return
  const row = clientRowOfSeq(highlightedSeq)
  if (row == null) return
  const info = terminal.engine.viewportInfo()
  const viewportRow = row - info.offset
  const offset = terminal.displayRowOffset?.() ?? 0
  const displayRow = viewportRow - offset
  if (displayRow < 0 || displayRow >= geometry.rows) return
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  const dpr = devicePixelRatio()
  ctx.save()
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  ctx.strokeStyle = '#d18616'
  ctx.lineWidth = 1
  ctx.strokeRect(
    0.5,
    displayRow * geometry.cellHeight + 0.5,
    geometry.cols * geometry.cellWidth - 1,
    geometry.cellHeight - 1,
  )
  ctx.restore()
}

/** 记录 → 它的首行（客户端行号）。 */
function clientRowOfSeq(seq) {
  if (!replaySource) return null
  const target = Number(seq)
  if (!Number.isFinite(target)) return null
  const units = replaySource.source.messages()
  for (const unit of units) {
    const source = store.lineSources[unit.index]
    if (source && Number(source.seq) === target) return unit.rowRange.start
  }
  return null
}

/** 整体重写：RIS 复位 + 整段写入 + 贴底。 */
function rewrite() {
  if (!terminal) return
  const lines = store.bufferLines ?? []
  // 宽度裁决第一层：**写入引擎前**做 1:1 码位替换（与实时终端同一条路径）。
  const replaced = lines.map((line) => defaultReplacer.replaceText(line))
  replaySource = createReplaySource(replaced, {
    cols: geometry.cols,
    widthOf: (cp) => terminal.widthOf(cp),
    tabstop: store.tabstop > 0 ? store.tabstop : 8,
  })
  // RIS 复位（引擎的官方复位序列：清屏 + 清 scrollback）+ 整段重写。
  terminal.writeText('\x1bc' + replaySource.text)
  terminal.invalidateAll()
  highlightedSeq = null
  scheduleRender()
  // 整体重写后贴底（回放是静态回看：新内容在下面）。
  viewport?.jumpToBottom()
  syncEdges()
}

/** 视口是否在顶部 / 底部（引擎的原生视口位置）。 */
function syncEdges() {
  if (!terminal) return
  const info = terminal.engine.viewportInfo()
  atTopEdge = info.offset <= 0
  atBottomEdge = info.offset + info.len >= info.total
}

/** 滚到顶部 → 载更早；滚到底 → 载更新。 */
function maybeLoadEdges() {
  if (!terminal || !store.session || store.loading) return
  if (atTopEdge && store.hasMore) {
    store.loadOlder()
    return
  }
  if (atBottomEdge && store.hasNewer) {
    store.loadNewer()
  }
}

/**
 * 滚轮 → 行数 → 引擎的原生滚动。
 *
 * ⚠️ **三条与实时终端同源的规矩**（D32）：
 *   ① **滚完必须重绘** —— 引擎的视口是「状态」，画布是「快照」：
 *      `scrollViewport()` 只改状态、不碰画布 → 必须紧接着 `render()`
 *      （实时终端 2026-12-22 人工验收事故的同一根因：「滚轮能翻、内容纹丝不动」）。
 *   ② **方向不取反** —— `viewport.scrollBy()` 的语义是「delta < 0 上翻、> 0 下翻」
 *      （`terminal/view/viewport.ts` 的接口注释）→ 向下滚就传正的 `lines`。
 *   ③ **滚轮读取器跨事件复用** —— 像素模式下「不足一行的余量」要累积
 *      （`terminal/view/scroll.ts` 的 `_wheelPartialScroll` 同款口径）；
 *      每次事件都新建 → 余量全丢 → 慢滚永远滚不动。
 */
function onWheel(event) {
  if (!terminal || !viewport) return
  if (!wheelReader) {
    wheelReader = createWheelScrollReader({
      rowHeight: geometry.cellHeight,
      rows: geometry.rows,
    })
  }
  const lines = wheelReader.linesFor(event)
  if (!lines) return
  event.preventDefault()
  viewport.scrollBy(lines)
  // 重绘必须紧跟在滚动**之后**：先画后滚 = 画面停在旧视口。
  scheduleRender()
  // 引擎的滚动是异步生效的 → 下一帧再判边缘。
  requestAnimationFrame(() => {
    syncEdges()
    maybeLoadEdges()
  })
}

/** 指针 → 网格格（视口坐标）。 */
function cellAt(event) {
  const host = hostEl.value
  if (!host || !terminal) return null
  const rect = host.getBoundingClientRect()
  const cell = cellAtPoint({
    pointX: event.clientX - rect.left,
    pointY: event.clientY - rect.top,
    originX: geometry.leftOffset,
    originY: geometry.topOffset,
    cellWidth: geometry.cellWidth,
    cellHeight: geometry.cellHeight,
    cols: geometry.cols,
    rows: geometry.rows,
  })
  if (!cell) return null
  // 连续模式末尾空行隐藏时显示行 → 引擎视口行要加 offset（-1）
  const offset = terminal.displayRowOffset?.() ?? 0
  return offset ? { col: cell.col, row: cell.row + offset } : cell
}

/** 单调时钟的纳秒时间戳（选区连击判定用）。 */
function monotonicNowNs() {
  return Math.round((typeof performance !== 'undefined' ? performance.now() : 0) * 1e6)
}

function onPointerDown(event) {
  if (!terminal) return
  // 右键留给 contextmenu（与实时终端同口径：不能先清选区）。
  if (typeof event.button === 'number' && event.button !== 0) return
  const cell = cellAt(event)
  dragging = !!cell
  terminal.selection.pointerDown(cell, monotonicNowNs())
}

function onPointerMove(event) {
  if (!terminal) return
  if (dragging) {
    terminal.selection.pointerMove(cellAt(event))
    scheduleRender()
  }
  // ⚠️ 触发器标记的悬停提示（D31）：与实时终端同一条命中规则（标记所在的那一格）。
  updateTriggerTip(event)
}

function onPointerUp(event) {
  if (!terminal) return
  terminal.selection.pointerUp(cellAt(event))
  dragging = false
  scheduleRender()
}

/**
 * 指针位置 → 命中的触发器标记（null = 没命中）。
 *
 * ⚠️ **与实时终端同一条命中规则**（D16 / D31）：只有指针落在**标记所在的那一格**
 *   （最后一列）才命中 → 提示框不会在划过正文时冒出来。
 */
function triggerMarkAt(event) {
  const host = hostEl.value
  if (!host || !lastMarks.length) return null
  const rect = host.getBoundingClientRect()
  const localX = event.clientX - rect.left - geometry.leftOffset
  const localY = event.clientY - rect.top - geometry.topOffset
  if (localX < 0 || localY < 0) return null
  const column = markColumn(geometry.cols)
  const col = Math.floor(localX / geometry.cellWidth)
  const row = Math.floor(localY / geometry.cellHeight)
  if (col !== column) return null
  if (row < 0 || row >= geometry.rows) return null
  const offset = terminal?.displayRowOffset?.() ?? 0
  const viewportRow = row + offset
  return lastMarks.find((mark) => mark.row === viewportRow) ?? null
}

/** 打开提示框（命中标记时）。 */
function openTriggerTip(mark) {
  cancelTriggerTipHide()
  const offset = terminal?.displayRowOffset?.() ?? 0
  triggerTip.value = {
    visible: true,
    anchorX: geometry.leftOffset + mark.column * geometry.cellWidth,
    anchorY: geometry.topOffset + (mark.row - offset) * geometry.cellHeight,
    rows: buildTooltipRows(mark.triggers ?? [], null),
  }
}

/** 取消「收起提示框」的延时（指针进到提示框上时）。 */
function cancelTriggerTipHide() {
  if (triggerTipHideTimer === null) return
  clearTimeout(triggerTipHideTimer)
  triggerTipHideTimer = null
}

/** 延时收起提示框（指针移开时；延时让指针能移进提示框而不闪）。 */
function scheduleHideTriggerTip() {
  cancelTriggerTipHide()
  triggerTipHideTimer = setTimeout(() => {
    triggerTipHideTimer = null
    triggerTip.value = { ...triggerTip.value, visible: false, rows: [] }
  }, TRIGGER_TIP_HIDE_DELAY_MS)
}

/** 指针移动 → 更新悬停提示。 */
function updateTriggerTip(event) {
  const mark = triggerMarkAt(event)
  if (mark) {
    openTriggerTip(mark)
    return
  }
  scheduleHideTriggerTip()
}

// ── 复制 ─────────────────────────────────────────────────────

/** 当前选区（引擎视口坐标）。 */
function activeSelection() {
  return terminal?.selection.current() ?? null
}

/** 复制纯文本（引擎 formatter；替身码位由导出层还原成原字符）。 */
async function copyText() {
  if (!terminal) return { ok: false, reason: 'no-selection' }
  const selection = activeSelection()
  if (!selection) return { ok: false, reason: 'no-selection' }
  const raw = terminal.format({
    emit: 'plain',
    selection: { start: selection.start, end: selection.end },
  })
  if (!raw) return { ok: false, reason: 'no-selection' }
  // ⚠️ **D31**：行首不再有「标记槽」→ 复制出来**就是**干净正文（不再需要剥离）。
  const text = defaultReplacer.restoreText(raw)
  if (!text) return { ok: false, reason: 'no-selection' }
  const ok = await writeClipboard(text)
  if (!ok) return { ok: false, reason: 'clipboard' }
  return { ok: true, chars: text.length, text }
}

/** 复制源 raw（选区覆盖到的那些记录的**服务端原文**，逐字节原样）。 */
async function copyANSI() {
  if (!terminal || !replaySource) return { ok: false, reason: 'no-selection' }
  const selection = activeSelection()
  if (!selection) return { ok: false, reason: 'no-selection' }
  const info = terminal.engine.viewportInfo()
  const first = Math.min(selection.start.y, selection.end.y) + info.offset
  const last = Math.max(selection.start.y, selection.end.y) + info.offset
  const raws = []
  for (const unit of replaySource.source.messages()) {
    const source = store.lineSources[unit.index]
    if (!source || source.raw == null) continue
    const end = unit.rowRange.end - 1
    if (end < first || unit.rowRange.start > last) continue
    raws.push(source.raw)
  }
  if (!raws.length) return { ok: false, reason: 'no-selection' }
  const text = raws.join('')
  const ok = await writeClipboard(text)
  if (!ok) return { ok: false, reason: 'clipboard' }
  return { ok: true, chars: text.length, messages: raws.length, text }
}

// ── 复制的右键菜单（D17）─────────────────────────────────────────
//
// **口径与实时终端一致**（v1 `XtermView.vue`）：**有选区**才拦下右键；
// **没有选区**保留浏览器原生菜单。
//
// ⚠️ 回放页**没有 VT 口径**（`copyVT` 不存在 —— v1 的回放终端也没有）→
//   菜单只有「复制文本 / 复制 ANSI」两项。

/** 右键菜单的开合状态。 */
const { menu: contextMenu, open: openContextMenu, close: closeContextMenu } = useContextMenu()

/** 右键 → 有选区才弹菜单。 */
function onContextMenu(event) {
  if (!activeSelection()) return
  event.preventDefault()
  openContextMenu(event.clientX, event.clientY)
}

/** 菜单项 → 复制（走统一的提示口径）。 */
async function pickCopy(kind) {
  closeContextMenu()
  // 回放页无实时会话 WS 连接：不传 sessionId，只记录本地剪贴板、不上报 %copy。
  await copyWithFeedback(kind, { copyText, copyANSI })
}

// ── 定位 ─────────────────────────────────────────────────────

/** 滚动到指定 seq 所在行。 */
function scrollToSeq(seq) {
  if (!terminal || !viewport || !replaySource) return false
  const row = clientRowOfSeq(seq)
  if (row == null) return false
  viewport.scrollToRow(row)
  highlightedSeq = Number(seq)
  syncEdges()
  scheduleRender()
  return true
}

/** 高亮指定 seq 所在行（不滚动）。 */
function highlightSeq(seq) {
  highlightedSeq = seq == null ? null : Number(seq)
  scheduleRender()
}

function jumpToBottom() {
  viewport?.jumpToBottom()
  syncEdges()
  scheduleRender()
}

function clearSearch() {
  highlightedSeq = null
  scheduleRender()
}

// ── 生命周期 ─────────────────────────────────────────────────

/** 内容变化（筛选 / 时间戳 / 原始视图 / 翻页）→ 整体重写。 */
watch(
  () => store.renderEpoch,
  () => {
    nextTick(() => rewrite())
  },
)

watch(() => store.session, () => {
  highlightedSeq = null
  cancelTriggerTipHide()
  triggerTip.value = { ...triggerTip.value, visible: false, rows: [] }
})

// 回放页触发标记开关变了 → 重排一帧（标记是渲染层装饰，不用重写文本）。
watch(
  () => store.showTriggerMarks,
  () => {
    cancelTriggerTipHide()
    triggerTip.value = { ...triggerTip.value, visible: false, rows: [] }
    scheduleRender()
  },
)

watch([termFont, termFontSize], async ([font]) => {
  const usable = font ? await ensureTermFontLoaded(font) : true
  if (!terminal || disposed) return
  terminal.setFont(usable ? termFontStack() : MONO_FONT_STACK, termFontSize.value)
  const next = fitGeometry()
  terminal.resize(next)
  rewrite()
})

// 默认字体（PymudMono SC 三个 face）迟到就位 / 切换后端后重载完成：
// 按回退字体量得的格宽作废 → 重算几何（可能改列数/行数）→ 整屏重写重绘。
watch(wideFallbackReady, (ready) => {
  if (!ready || !terminal || disposed) return
  terminal.setFont(termFontStack(), termFontSize.value)
  const next = fitGeometry()
  terminal.resize(next)
  rewrite()
})

watch(
  () => config.terminalTheme,
  (theme) => {
    if (terminal) terminal.setTheme(theme)
  },
  { deep: true },
)

watch(
  () => config.blinkMode,
  (mode) => {
    terminal?.setBlinkMode?.(mode)
    scheduleRender()
  },
)
watch(
  () => config.boldMode,
  (mode) => {
    terminal?.setBoldMode?.(mode)
    scheduleRender()
  },
)
watch(
  () => config.italicMode,
  (mode) => {
    terminal?.setItalicMode?.(mode)
    scheduleRender()
  },
)

// padding 变了 → 重新计算可用尺寸 / 网格原点，重排并重画。
watch(
  () => {
    const p = config.terminalPadding
    return `${p.left},${p.right},${p.top},${p.bottom}`
  },
  () => {
    if (!terminal || disposed) return
    const next = fitGeometry()
    terminal.resize({
      cols: next.cols,
      rows: next.rows,
      cellWidth: next.cellWidth,
      cellHeight: next.cellHeight,
    })
    rewrite()
  },
)

onMounted(async () => {
  const canvas = canvasEl.value
  if (!canvas) return
  // 按当前 backendBase() 动态注册默认字体三个 face（与实时终端同源）。
  void ensureDefaultFontLoaded()
  try {
    await ensureTermFontLoaded(termFont.value)
  } catch {
    // 拉不到就用当前字体兜底
  }
  const metrics = fitGeometry()
  try {
    terminal = await mountTerminal(canvas, {
      cols: metrics.cols,
      rows: metrics.rows,
      cellWidth: metrics.cellWidth,
      cellHeight: metrics.cellHeight,
      fontFamily: fontFamily(),
      fontSize: termFontSize.value,
      dpr: devicePixelRatio(),
      theme: config.terminalTheme,
      blinkMode: config.blinkMode,
      boldMode: config.boldMode,
      italicMode: config.italicMode,
      scrollbackLines: 5000,
    })
  } catch (error) {
    console.error('回放终端挂载失败', error)
    return
  }
  viewport = createViewportController(terminal.engine)
  // 列数变了 → 折行位置变了 → 记录的行区间要重算。
  if (store.cols !== metrics.cols) store.setCols(metrics.cols)
  rewrite()
})

onBeforeUnmount(() => {
  disposed = true
  if (frameHandle !== null) {
    cancelAnimationFrame(frameHandle)
    frameHandle = null
  }
  terminal?.dispose()
  terminal = null
  viewport = null
})

defineExpose({
  copyText,
  copyANSI,
  hasSelection: () => activeSelection() !== null,
  scrollToSeq,
  highlightSeq,
  clearSearch,
  jumpToBottom,
})
</script>

<template>
  <div
    ref="hostEl"
    class="relative h-full w-full overflow-hidden"
    @wheel="onWheel"
    @pointerdown="onPointerDown"
    @pointermove="onPointerMove"
    @pointerup="onPointerUp"
    @pointercancel="onPointerUp"
    @pointerleave="scheduleHideTriggerTip"
    @contextmenu="onContextMenu"
  >
    <canvas
      ref="canvasEl"
      class="absolute block"
      :style="{ left: `${canvasOffset.left}px`, top: `${canvasOffset.top}px` }"
    />
    <!--
      复制的**右键菜单**（D17）—— 与实时终端同款（只有文本 / ANSI 两种口径）。
    -->
    <CopyContextMenu
      v-if="contextMenu.open"
      :x="contextMenu.x"
      :y="contextMenu.y"
      :items="COPY_MENU_ITEMS_NO_VT"
      @pick="pickCopy"
    />
    <!--
      触发器标记的**悬停提示框**（D31）—— 与实时终端**共用同一份组件**
      （`components/terminal/TriggerTip.vue`）→ 格式与内容结构上一致。
    -->
    <TriggerTip
      v-if="triggerTip.visible"
      :rows="triggerTip.rows"
      :anchor-x="triggerTip.anchorX"
      :anchor-y="triggerTip.anchorY"
      :host="hostEl"
      @mouseenter="cancelTriggerTipHide"
      @mouseleave="scheduleHideTriggerTip"
    />
  </div>
</template>
