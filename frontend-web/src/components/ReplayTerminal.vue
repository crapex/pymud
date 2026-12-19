<script setup>
// 回放终端：只读 xterm，数据来自 stores/replay.js。
//
// 与实时 XtermView 共用终端宿主（useXtermHost.buildTerminal：同字体/主题/Unicode11/Canvas），
// 差别：disableStdin、不接 WS、每次整体重写（静态回看）。
//
// 触发标记：画在**行文本内**（行首标记槽，见 utils/replayRender.js），
// 因此天然绑定行 —— 上下左右滚动都跟着行走；悬停触发行显示触发器详情。
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { SearchAddon } from '@xterm/addon-search'
import { useReplayStore, REPLAY_SCROLLBACK } from '../stores/replay.js'
import { buildTerminal, remeasureTerminal, waitForMonoFont } from '../composables/useXtermHost.js'
import { advance } from '../utils/terminalAdvance.js'
import { writeClipboard } from '../utils/clipboard.js'
import { copyWithFeedback } from '../composables/copyFeedback.js'
import { buildTooltipRows } from '../utils/triggerMarks.js'
import { stripTriggerGutter } from '../utils/replayRender.js'
import { MONO_FONT_STACK } from '../fonts.js'
import { createBlinkMapper } from '../utils/blinkStyle.js'
import { applyTheme } from '../terminalTheme.js'
import { useConfigStore } from '../stores/config.js'
import {
  ensureTermFontLoaded,
  readStoredTermFont,
  termFont,
  termFontSize,
  termFontStack,
} from '../termFont.js'

const FONT_WAIT_TIMEOUT = 2500

const store = useReplayStore()
const config = useConfigStore()
let blinkMapper = createBlinkMapper(config.blinkStyle, 'xterm')
const root = ref(null)
const host = ref(null)
const atBottom = ref(true)
const highlightedSeq = ref(null)
const metrics = ref(null)
const metricsTick = ref(0)
const menu = ref({ open: false, x: 0, y: 0 })
const tip = ref({ visible: false, left: 0, top: 0, rows: [], seq: null })
const tipEl = ref(null)

let term = null
let fit = null
let ro = null
let searchAddon = null
let lineMeta = []
let unmounted = false
let written = false
//: 重写中（reset + 全量回写）：期间禁止自动向前翻页
let rewriting = false
//: 上一次滚动位置（判断滚动方向）
let lastViewportY = 0
//: 上一次 DOM 视口 scrollTop（判断滚动方向）
let lastScrollTop = 0
//: 触控板兜底检查的限流状态
let wheelCheckTimer = null
let lastWheelCheck = 0
//: 触控板检查的最小间隔（ms）
const WHEEL_CHECK_INTERVAL = 150
//: 加载后的静默期（ms）：期间忽略滚动触发，避免「内容变多 → 视口到底 → 连锁加载」
let loadGuardUntil = 0
//: 加载静默期长度
const LOAD_GUARD = 400

function cursorRow() {
  const buffer = term.buffer.active
  return buffer.baseY + buffer.cursorY
}

function disposeMeta() {
  for (const meta of lineMeta) meta.marker?.dispose?.()
  lineMeta = []
  hideTip()
}

function measureMetrics() {
  const screenEl = term?.element?.querySelector('.xterm-screen')
  if (!screenEl || !root.value || !term?.cols || !term?.rows) {
    metrics.value = null
    return
  }
  const screenRect = screenEl.getBoundingClientRect?.()
  const rootRect = root.value.getBoundingClientRect?.()
  if (!screenRect || !rootRect || !screenRect.width || !screenRect.height) {
    metrics.value = null
    return
  }
  metrics.value = {
    cellW: screenRect.width / term.cols,
    cellH: screenRect.height / term.rows,
    originX: screenRect.left - rootRect.left,
    originY: screenRect.top - rootRect.top,
    cols: term.cols,
    rows: term.rows,
    screenWidth: screenRect.width,
  }
  syncViewport()
}

/** 视口变化后刷新依赖视口的派生 UI（行级高亮 / 悬停提示）。 */
function syncViewport() {
  metricsTick.value += 1
}

function syncAtBottom() {
  if (!term) {
    atBottom.value = true
    return
  }
  const buffer = term.buffer.active
  atBottom.value = buffer.viewportY >= buffer.baseY
}

/** 整体重写已载入内容；kind='clear' 贴底，'reflow' 保持原视口顶部锚点。 */
function rewrite(kind = 'reflow') {
  if (!term) return
  let anchorSeq = null
  let anchorDelta = 0
  if (kind === 'reflow' && lineMeta.length) {
    const row = term.buffer.active.viewportY
    const top = [...lineMeta].reverse().find((item) => item.marker?.line >= 0 && item.marker.line <= row)
    if (top) {
      anchorSeq = top.seq
      anchorDelta = row - top.marker.line
    }
  }
  // 重写期间不许自动翻页：term.reset() 会把视口打到顶部，onScroll 会把它误判成
  // 「用户滚到了顶」→ 连锁触发 loadOlder，一次上翻变成连拉好几页（2026-12-16 修）。
  rewriting = true
  blinkMapper.reset?.()
  term.reset()
  disposeMeta()
  metrics.value = null
  written = false
  const lines = store.bufferLines || []
  const sources = store.lineSources || []
  if (!lines.length) {
    rewriting = false
    syncAtBottom()
    return
  }
  const tabstop = store.tabstop > 0 ? store.tabstop : 8
  let row = 0
  let col = 0
  const starts = []
  const rendered = []
  for (let i = 0; i < lines.length; i++) {
    starts.push(row)
    ;[row, col] = advance(lines[i], row, col, term.cols, tabstop)
    rendered.push(blinkMapper(lines[i]))
  }
  written = true
  term.write(rendered.join(''), () => {
    if (unmounted) {
      rewriting = false
      return
    }
    const actual = cursorRow()
    for (let i = 0; i < lines.length; i++) {
      const src = sources[i] || {}
      lineMeta.push({
        seq: src.seq ?? null,
        raw: src.raw ?? null,
        ts: src.ts ?? null,
        triggered: Array.isArray(src.triggered) ? src.triggered : [],
        marker: term.registerMarker(starts[i] - actual),
        endsNL: /\r?\n$/.test(lines[i]),
      })
    }
    if (!metrics.value) measureMetrics()
    if (anchorSeq != null) {
      const hit = lineMeta.find((item) => item.seq === anchorSeq)
      if (hit && hit.marker?.line >= 0) {
        term.scrollToLine(Math.max(0, hit.marker.line + anchorDelta))
      } else {
        term.scrollToBottom()
      }
    } else {
      term.scrollToBottom()
    }
    syncAtBottom()
    syncViewport()
    lastViewportY = term.buffer.active.viewportY
    lastScrollTop = viewportEl()?.scrollTop ?? 0
    rewriting = false
  })
}

/**
 * 滚到顶部时自动向前翻一页。
 *
 * 只有「视口真的停在顶部」才触发：内容重写（reset）同样会把视口打到顶部，
 * 由 rewriting 标志挡住，避免一次上翻连锁拉多页。
 */
// ── 滚动检测（以浏览器 DOM 滚动事实为准）─────────────────────

/**
 * xterm 的滚动视口元素（DOM 事实来源）。
 *
 * 「视口在不在顶部」用它的 scrollTop 判断，而不是 buffer 坐标：
 * Firefox + macOS 触控板实测，xterm 自己的滚动事件转发并不可靠
 * （回放页的触发标记此前就因此「滚不动」），而浏览器的 DOM scroll 事件始终可靠。
 */
function viewportEl() {
  return term?.element?.querySelector('.xterm-viewport') || null
}

/**
 * 视口是否算「到了顶端」。
 *
 * 容差 2 行：触控板惯性滚动未必停在精确 0（Firefox 还有分数像素），
 * 差两行就当到了 —— 提前触发无副作用：前插后视口按锚点保位，用户看到的仍是同一段内容。
 */
function atTop() {
  const el = viewportEl()
  if (el) {
    const tolerance = Math.max(1, (metrics.value?.cellH || 0) * 2)
    return el.scrollTop <= tolerance
  }
  return !!term && term.buffer.active.viewportY <= 0
}

/** 视口是否算「到了底端」（容差 2 行，同 atTop）。 */
function atBottomEdge() {
  const el = viewportEl()
  if (el) {
    const tolerance = Math.max(1, (metrics.value?.cellH || 0) * 2)
    return el.scrollTop >= el.scrollHeight - el.clientHeight - tolerance
  }
  if (!term) return false
  const buffer = term.buffer.active
  return buffer.viewportY >= buffer.baseY
}

/**
 * 滚到顶部时自动向前翻一页。
 *
 * 只有「视口真的停在顶部」才触发：内容重写（reset）同样会把视口打到顶部，
 * 由 rewriting 标志挡住，避免一次上翻连锁拉多页。
 */
function maybeLoadOlder() {
  if (rewriting || !term || !store.session) return
  if (Date.now() < loadGuardUntil) return
  if (!atTop()) return
  if (!store.hasMore || store.loading) return
  loadGuardUntil = Date.now() + LOAD_GUARD
  store.loadOlder()
}

/**
 * 滚到底端时自动加载更新的记录。
 *
 * 只在「窗口停在某个旧 seq 上」（工具栏跳转到旧 seq 之后）才有更新的记录可载；
 * 首屏取的是最新一页，那一路恒为 false。
 */
function maybeLoadNewer() {
  if (rewriting || !term || !store.session) return
  if (Date.now() < loadGuardUntil) return
  if (!atBottomEdge()) return
  if (!store.hasNewer || store.loading) return
  loadGuardUntil = Date.now() + LOAD_GUARD
  store.loadNewer()
}

/**
 * DOM scroll 事件：浏览器的滚动事实。
 *
 * 向上（scrollTop 变小）且在顶端 → 载更早；向下（变大）且在底端 → 载更新。
 * 「内容变多导致视口移动」这类误触发由 rewriting 标志 + 加载后的静默期挡住。
 * xterm 的 onScroll 只作为补充通路 —— 有些浏览器下它不转发，多条路都留着。
 */
function onViewportScroll() {
  const el = viewportEl()
  if (!el) return
  const top = el.scrollTop
  const dir = top < lastScrollTop ? -1 : top > lastScrollTop ? 1 : 0
  lastScrollTop = top
  if (dir < 0) maybeLoadOlder()
  else if (dir > 0) maybeLoadNewer()
  else maybeLoadOlder()
}

/**
 * 触控板 / 滚轮兜底：DOM scroll 事件万一也不触发，用 wheel 方向再判一次。
 *
 * 限流 150ms：一次连贯手势最多触发一次检查，不会把整库都拉下来。
 */
function onWheel(event) {
  const dir = event.deltaY < 0 ? -1 : event.deltaY > 0 ? 1 : 0
  if (!dir) return
  scheduleDirectionCheck(dir)
}

function scheduleDirectionCheck(dir) {
  if (wheelCheckTimer) return
  const delay = Math.max(0, WHEEL_CHECK_INTERVAL - (Date.now() - lastWheelCheck))
  wheelCheckTimer = setTimeout(() => {
    wheelCheckTimer = null
    lastWheelCheck = Date.now()
    if (dir < 0) maybeLoadOlder()
    else maybeLoadNewer()
  }, delay)
}

// ── 搜索 / 定位 ─────────────────────────────────────────────

function searchNext(query, options = {}) {
  if (!searchAddon || !query) return false
  try {
    return searchAddon.findNext(String(query), {
      caseSensitive: !!options.caseSensitive,
      regex: !!options.regex,
      decorations: SEARCH_DECORATIONS,
    })
  } catch (e) {
    return false
  }
}

function searchPrevious(query, options = {}) {
  if (!searchAddon || !query) return false
  try {
    return searchAddon.findPrevious(String(query), {
      caseSensitive: !!options.caseSensitive,
      regex: !!options.regex,
      decorations: SEARCH_DECORATIONS,
    })
  } catch (e) {
    return false
  }
}

function clearSearch() {
  try {
    searchAddon?.clearDecorations?.()
  } catch (e) {
    // addon 未加载时忽略
  }
  highlightedSeq.value = null
  metricsTick.value += 1
}

function highlightSeq(seq) {
  highlightedSeq.value = seq ?? null
  metricsTick.value += 1
}

/** 滚动到指定 seq 所在行；返回是否找到。 */
function scrollToSeq(seq) {
  if (!term) return false
  const target = Number(seq)
  const hit = lineMeta.find((item) => item.seq === target)
    || lineMeta.find((item) => item.seq != null && item.seq >= target)
  if (!hit || hit.marker?.line < 0) return false
  term.scrollToLine(Math.max(0, hit.marker.line))
  syncAtBottom()
  syncViewport()
  return true
}

function scrollToTop() {
  if (!term) return
  term.scrollToTop()
  syncAtBottom()
  syncViewport()
}

function scrollToBottom() {
  if (!term) return
  term.scrollToBottom()
  syncAtBottom()
  syncViewport()
}

// ── 触发标记悬停详情 ───────────────────────────────────────

/**
 * 二分查找绝对行号对应的行记录。
 *
 * lineMeta 按写入顺序排列，marker.line 单调递增（buffer 回收时整体平移，
 * 相对顺序不变）；被回收的 marker.line < 0，只可能出现在头部。
 */
function findMetaByLine(line) {
  let lo = 0
  let hi = lineMeta.length - 1
  let best = null
  while (lo <= hi) {
    const mid = (lo + hi) >> 1
    const markerLine = lineMeta[mid]?.marker?.line ?? -1
    if (markerLine < 0) {
      hi = mid - 1
      continue
    }
    if (markerLine <= line) {
      best = lineMeta[mid]
      lo = mid + 1
    } else {
      hi = mid - 1
    }
  }
  return best && best.marker.line === line ? best : null
}

function hideTip() {
  if (tip.value.visible) {
    tip.value = { ...tip.value, visible: false, rows: [], seq: null }
  }
}

/**
 * 悬停在触发行上 → 显示该行命中的触发器快照。
 *
 * 只用库内快照（id / 分组 / 模式 / 捕获）：回放的是历史会话，
 * 当时的触发器可能已被改或删除，实时接口拿不到也没有意义。
 */
function onMouseMove(event) {
  if (!term || !metrics.value) return
  const screenEl = term.element?.querySelector('.xterm-screen')
  const rect = screenEl?.getBoundingClientRect?.()
  if (!rect || !rect.width || !rect.height) {
    hideTip()
    return
  }
  const row = Math.floor((event.clientY - rect.top) / metrics.value.cellH)
  const col = Math.floor((event.clientX - rect.left) / metrics.value.cellW)
  if (row < 0 || row >= metrics.value.rows || col < 0 || col >= metrics.value.cols) {
    hideTip()
    return
  }
  const meta = findMetaByLine(term.buffer.active.viewportY + row)
  const rows = meta?.triggered?.length ? buildTooltipRows(meta.triggered, null) : []
  if (!rows.length) {
    hideTip()
    return
  }
  tip.value = { visible: true, left: 0, top: 0, rows, seq: meta.seq }
  positionTip(event)
  // 首次显示时提示框还没渲染，量不到尺寸 → 渲染完再摆一次
  nextTick(() => positionTip(event))
}

/** 提示框摆在鼠标旁，靠近终端边缘时向内收。 */
function positionTip(event) {
  const rootRect = root.value?.getBoundingClientRect?.()
  if (!rootRect) return
  const width = tipEl.value?.offsetWidth || 260
  const height = tipEl.value?.offsetHeight || 120
  const maxX = metrics.value?.screenWidth || 400
  const maxY = (metrics.value?.rows || 0) * (metrics.value?.cellH || 0)
  let left = event.clientX - rootRect.left + 14
  let top = event.clientY - rootRect.top + 18
  if (left + width > maxX) left = Math.max(0, left - width - 28)
  if (top + height > maxY) top = Math.max(0, top - height - 28)
  tip.value = { ...tip.value, left, top }
}

function onMouseLeave() {
  hideTip()
}

// ── 复制 ─────────────────────────────────────────────────────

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
    const s = meta.marker?.line ?? -1
    const next = i < lineMeta.length - 1 ? lineMeta[i + 1].marker?.line ?? cursor : cursor
    const e = next - (meta.endsNL ? 1 : 0)
    if (e < 0 || s > endY || e < startY) continue
    if (meta.raw !== null && meta.raw !== undefined) raws.push(meta.raw)
  }
  if (!raws.length) return { ok: false, reason: 'no-selection' }
  const text = raws.join('')
  const ok = await writeClipboard(text)
  if (!ok) return { ok: false, reason: 'clipboard' }
  return { ok: true, chars: text.length, messages: raws.length, text }
}

async function copyText() {
  if (!term) return { ok: false, reason: 'no-selection' }
  const pos = term.getSelectionPosition()
  if (!pos) return { ok: false, reason: 'no-selection' }
  const text = stripTriggerGutter(term.getSelection(), pos)
  if (!text) return { ok: false, reason: 'no-selection' }
  const ok = await writeClipboard(text)
  if (!ok) return { ok: false, reason: 'clipboard' }
  return { ok: true, chars: text.length, text }
}

const api = {
  copyText,
  copyANSI,
  hasSelection: () => !!term?.getSelectionPosition(),
}

// ── 右键菜单 ─────────────────────────────────────────────────

function closeMenu() {
  menu.value.open = false
  window.removeEventListener('click', closeMenu)
}

function onContextMenu(event) {
  if (!term || !term.hasSelection()) return
  event.preventDefault()
  menu.value = { open: true, x: event.clientX || 0, y: event.clientY || 0 }
  window.addEventListener('click', closeMenu)
}

async function pickCopy(kind) {
  closeMenu()
  await copyWithFeedback(kind, api)
}

const SEARCH_DECORATIONS = {
  matchBackground: '#515c6a',
  matchBorder: '#d18616',
  matchOverviewRuler: '#d18616',
  activeMatchBackground: '#515c6a',
  activeMatchBorder: '#d18616',
  activeMatchColorOverviewRuler: '#d18616',
}

const highlightStyle = computed(() => {
  void metricsTick.value
  if (!metrics.value || !term || highlightedSeq.value == null) return null
  const meta = lineMeta.find((item) => item.seq === highlightedSeq.value)
  if (!meta || !metrics.value || meta.marker?.line < 0) return null
  const row = meta.marker.line - term.buffer.active.viewportY
  if (row < 0 || row >= metrics.value.rows) return null
  return {
    top: `${metrics.value.originY + row * metrics.value.cellH}px`,
    height: `${metrics.value.cellH}px`,
  }
})

// ── 生命周期 ─────────────────────────────────────────────────

watch(
  () => store.renderEpoch,
  () => {
    nextTick(() => rewrite(store.epochKind))
  },
)

watch(() => store.session, () => {
  highlightedSeq.value = null
  clearSearch()
})

watch([termFont, termFontSize], async ([font]) => {
  const usable = font ? await ensureTermFontLoaded(font) : true
  if (!term || unmounted) return
  term.options.fontFamily = usable ? termFontStack(font) : MONO_FONT_STACK
  term.options.fontSize = termFontSize.value
  remeasureTerminal(term)
  await nextTick()
  try {
    fit?.fit()
  } catch (e) {
    // 元素还没布局时忽略
  }
  measureMetrics()
  syncViewport()
})


watch(() => config.terminalTheme, (theme) => {
  if (term) applyTheme(term, theme)
}, { deep: true })

// 上一次生效的 BLINK 样式（比对用）：配置重载会换掉 values 里的数组对象，
// 不比对内容就会把「内容没变」误判成「样式变了」→ 白白重画一遍回放。
let appliedBlinkStyle = Array.isArray(config.blinkStyle) ? [...config.blinkStyle] : []
watch(() => config.blinkStyle, (styles) => {
  const list = Array.isArray(styles) ? styles : []
  const changed = appliedBlinkStyle.join('|') !== list.join('|')
  appliedBlinkStyle = list
  blinkMapper = createBlinkMapper(list, 'xterm')
  if (!changed) return
  if (term) nextTick(() => rewrite('reflow'))
}, { deep: true })
onMounted(async () => {
  readStoredTermFont()
  const fontPromise = (async () => {
    const mono = await waitForMonoFont()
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

  const built = buildTerminal({
    scrollback: REPLAY_SCROLLBACK,
    disableStdin: true,
    logPrefix: '[ReplayTerminal]',
  })
  term = built.term
  fit = built.fit
  applyTheme(term, config.terminalTheme)
  try {
    searchAddon = new SearchAddon()
    term.loadAddon(searchAddon)
  } catch (e) {
    searchAddon = null
    console.warn('[ReplayTerminal] search addon 不可用：', e?.message || e)
  }
  term.open(host.value)
  term.onScroll(() => {
    syncAtBottom()
    syncViewport()
    hideTip()
    // 兜底通路：xterm 的滚动事件转发在部分浏览器不可靠，方向自己比
    const y = term.buffer.active.viewportY
    if (y < lastViewportY) maybeLoadOlder()
    else if (y > lastViewportY) maybeLoadNewer()
    lastViewportY = y
  })
  term.onResize(({ cols }) => {
    store.setCols(cols)
    measureMetrics()
  })
  fit.fit()
  store.setCols(term.cols)
  rewrite('clear')
  measureMetrics()
  if (!fontReady) {
    fontPromise.then((ok) => {
      if (!ok || unmounted) return
      remeasureTerminal(term)
      measureMetrics()
    })
  }
  if (typeof ResizeObserver !== 'undefined') {
    ro = new ResizeObserver(() => {
      const stick = atBottom.value
      fit.fit()
      measureMetrics()
      if (stick) term.scrollToBottom()
      syncAtBottom()
    })
    ro.observe(host.value)
  }
  window.addEventListener('resize', measureMetrics)
  // 悬停触发行 → 显示触发器详情（标记本身画在行文本里，不依赖 overlay）
  host.value.addEventListener('mousemove', onMouseMove)
  host.value.addEventListener('mouseleave', onMouseLeave)
  // 触控板 / 滚轮兜底：浏览器差异下 xterm 的滚动事件可能不触发
  host.value.addEventListener('wheel', onWheel, { passive: true })
  // DOM scroll 是滚动事实来源（xterm 的 onScroll 只作补充）
  viewportEl()?.addEventListener('scroll', onViewportScroll)
})

onBeforeUnmount(() => {
  closeMenu()
  unmounted = true
  if (ro) ro.disconnect()
  window.removeEventListener('resize', measureMetrics)
  host.value?.removeEventListener('mousemove', onMouseMove)
  host.value?.removeEventListener('mouseleave', onMouseLeave)
  host.value?.removeEventListener('wheel', onWheel)
  viewportEl()?.removeEventListener('scroll', onViewportScroll)
  if (wheelCheckTimer) {
    clearTimeout(wheelCheckTimer)
    wheelCheckTimer = null
  }
  if (term) {
    disposeMeta()
    term.dispose()
  }
})

defineExpose({
  getTerminal: () => term,
  getLineMeta: () => lineMeta,
  rewrite,
  searchNext,
  searchPrevious,
  clearSearch,
  highlightSeq,
  scrollToSeq,
  scrollToTop,
  scrollToBottom,
  copyText,
  copyANSI,
  hasSelection: api.hasSelection,
})
</script>

<template>
  <div ref="root" class="relative flex h-full w-full flex-col bg-[var(--pymud-window-bg)]" @contextmenu="onContextMenu">
    <div class="relative min-h-0 flex-1">
      <div ref="host" class="h-full w-full overflow-hidden bg-[var(--pymud-window-bg)] p-1" data-testid="replay-terminal-host" />
      <!-- ANSI 模式搜索命中的行级高亮 -->
      <div
        v-if="highlightStyle"
        class="pointer-events-none absolute left-0 right-0 z-10 bg-[var(--pymud-ui-warning-soft)]"
        data-testid="replay-line-highlight"
        :style="highlightStyle"
      />
      <!-- 触发行悬停详情：触发器 id / 分组 / 模式 / 捕获（库内快照） -->
      <div
        v-if="tip.visible"
        ref="tipEl"
        class="trigger-tip pointer-events-none"
        data-testid="replay-trigger-tip"
        :style="{
          left: `${tip.left}px`,
          top: `${tip.top}px`,
          maxWidth: `${Math.min(380, metrics?.screenWidth || 380)}px`,
          // 不吃鼠标事件：否则鼠标移到提示框上会让宿主触发 mouseleave → 提示闪没
          pointerEvents: 'none',
        }"
      >
        <div class="trigger-tip-title">触发 {{ tip.rows.length }} 个</div>
        <div v-for="row in tip.rows" :key="row.id" class="trigger-tip-trigger">
          <div class="trigger-tip-id">
            {{ ['①', '②', '③', '④', '⑤', '⑥', '⑦', '⑧', '⑨', '⑩'][row.index] || `${row.index + 1}.` }} {{ row.id }}
          </div>
          <div class="trigger-tip-field"><span>组</span><span>{{ row.group || '（无）' }}</span></div>
          <div class="trigger-tip-field"><span>模式</span><span>{{ row.patterns }}</span></div>
          <div class="trigger-tip-field">
            <span>通配</span><span>{{ row.wildcards.map((value) => `⟨${value}⟩`).join(' ') }}</span>
          </div>
        </div>
      </div>
      <button
        v-if="!atBottom"
        type="button"
        data-testid="replay-scroll-bottom"
        aria-label="滚动到底部"
        class="absolute bottom-3 left-1/2 z-10 flex h-7 w-7 -translate-x-1/2 items-center justify-center rounded-full border border-[var(--pymud-ui-border)] bg-[var(--pymud-ui-surface-2)] text-[12px] text-[var(--pymud-ui-fg)] shadow-lg hover:bg-[var(--pymud-ui-surface-2)]"
        @click="scrollToBottom"
      >▼</button>
      <div
        v-if="menu.open"
        class="fixed z-[1100] min-w-32 border border-[var(--pymud-ui-border)] bg-[var(--pymud-ui-surface)] py-1 shadow-lg"
        data-testid="replay-ctx-menu"
        :style="{ left: menu.x + 'px', top: menu.y + 'px' }"
        @click.stop
      >
        <button
          class="flex w-full items-center gap-4 px-3 py-1 text-left text-[var(--pymud-ui-fg)] hover:bg-[var(--pymud-window-selected)]"
          data-testid="replay-ctx-copy-text"
          @click="pickCopy('text')"
        >复制文本</button>
        <button
          class="flex w-full items-center gap-4 px-3 py-1 text-left text-[var(--pymud-ui-fg)] hover:bg-[var(--pymud-window-selected)]"
          data-testid="replay-ctx-copy-ansi"
          @click="pickCopy('ansi')"
        >复制ANSI</button>
      </div>
    </div>
  </div>
</template>
