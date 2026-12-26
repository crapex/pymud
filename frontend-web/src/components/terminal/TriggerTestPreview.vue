<script setup>
// 触发器测试窗口的「终端预览」：用自研 Canvas2D + libghostty-vt 引擎渲染。
//
// 只读预览：不接 WS、不进 session store、不做选区/链接命中；
// 文本变更用 RIS 复位后整体重写（与回放终端同一条口径），并复用终端的：
//   · ANSI 解析 / 宽度裁决第一层（defaultReplacer）
//   · 主题色板 / 闪烁 / 粗体 / 斜体显示形态
//   · 终端字体与字号（并随视图设置变化）
// 高度按文本行数在 36–132px 间自适应；内容超出上限时可用滚轮在预览内滚动，
// 组件卸载或切到匹配测试页签时释放引擎实例。
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useConfigStore } from '../../stores/config.js'
import { mountTerminal } from '../../terminal/view/mount.ts'
import { createViewportController } from '../../terminal/view/viewport.ts'
import { createWheelScrollReader } from '../../terminal/view/scroll.ts'
import { defaultReplacer } from '../../terminal/width/replace.ts'
import {
  alignCellHeightToDevicePixels,
  alignCellWidthToDevicePixels,
  cellHeightFor,
  cellWidthFor,
  fitGridWithPadding,
  lineBoxHeightOf,
  measureCellWidth,
  measureFontMetrics,
} from '../../terminal/view/canvas2d/geometry.ts'
import {
  ensureDefaultFontLoaded,
  ensureTermFontLoaded,
  termFont,
  termFontSize,
  termFontStack,
  wideFallbackReady,
} from '../../termFont.js'
import { MONO_FONT_STACK } from '../../fonts.js'

const props = defineProps({
  text: { type: String, default: '' },
})

const config = useConfigStore()

const MIN_ROWS = 2
const MAX_HEIGHT = 132
const MIN_HEIGHT = 36
const PADDING = { left: 6, right: 6, top: 4, bottom: 4 }
// 预览只用于观察一小段文本，不需要主终端的 5000 行 scrollback。
const SCROLLBACK_LINES = 300

const hostEl = ref(null)
const canvasEl = ref(null)
const canvasOffset = ref({ left: PADDING.left, top: PADDING.top })
const cellHeight = ref(cellHeightFor(termFontSize.value, 1, 0))

function devicePixelRatio() {
  return (typeof window !== 'undefined' && window.devicePixelRatio) || 1
}

function measureCellHeight() {
  try {
    const metrics = measureFontMetrics(termFontStack(), termFontSize.value)
    return alignCellHeightToDevicePixels(
      cellHeightFor(termFontSize.value, 1, lineBoxHeightOf(metrics)),
      devicePixelRatio(),
    )
  } catch {
    return cellHeightFor(termFontSize.value, 1, 0)
  }
}

function refreshCellHeight() {
  const next = measureCellHeight()
  if (Number.isFinite(next) && next > 0) cellHeight.value = next
}

// 高度按文本行数自适应（最小 2 行，最大受 132px 上限约束）。
const maxRows = computed(() => {
  const h = Number(cellHeight.value) || 0
  if (!(h > 0)) return 4
  return Math.max(MIN_ROWS, Math.floor((MAX_HEIGHT - PADDING.top - PADDING.bottom) / h))
})
const textRows = computed(() => {
  const count = String(props.text ?? '').split(/\r\n|\r|\n/).length
  return Math.max(MIN_ROWS, Math.min(maxRows.value, count))
})
const hostHeight = computed(() => {
  const h = Number(cellHeight.value) || 0
  const raw = textRows.value * h + PADDING.top + PADDING.bottom
  return Math.round(Math.max(MIN_HEIGHT, Math.min(MAX_HEIGHT, raw)))
})

/** 当前字体族（用户选的字体没就位 → 退回默认等宽栈）。 */
function fontFamily() {
  return termFont.value ? termFontStack() : MONO_FONT_STACK
}

let terminal = null
let viewport = null
let resizeObserver = null
let geometry = null
let wheelReader = null
let disposed = false
let lastHostWidth = 0
let frameHandle = null
/** 待处理帧类型：'update' = 重新布局+重写文本+重绘；'render' = 只重绘。 */
let pendingFrame = null

function fitGeometry() {
  refreshCellHeight()
  const dpr = devicePixelRatio()
  const fontSize = termFontSize.value
  let baseCellWidth
  try {
    baseCellWidth = measureCellWidth(termFontStack(), fontSize)
  } catch {
    baseCellWidth = fontSize * 0.5
  }
  const cellWidth = alignCellWidthToDevicePixels(cellWidthFor(baseCellWidth, 1), dpr)
  const fit = fitGridWithPadding(
    hostEl.value?.clientWidth || 0,
    hostHeight.value,
    PADDING,
    cellWidth,
    cellHeight.value,
    dpr,
    { minCols: 20, minRows: MIN_ROWS, fallbackCols: 40, fallbackRows: MIN_ROWS },
  )
  canvasOffset.value = { left: fit.leftOffset, top: fit.topOffset }
  return {
    cols: fit.cols,
    rows: fit.rows,
    cellWidth,
    cellHeight: cellHeight.value,
    dpr,
  }
}

function geometryChanged(next) {
  return (
    !geometry ||
    geometry.cols !== next.cols ||
    geometry.rows !== next.rows ||
    geometry.cellWidth !== next.cellWidth ||
    geometry.cellHeight !== next.cellHeight ||
    geometry.dpr !== next.dpr
  )
}

/** 重新计算网格；几何变化时才调用 terminal.resize。 */
function applyGeometry() {
  if (!terminal) return
  const next = fitGeometry()
  if (!geometryChanged(next)) return
  terminal.resize({
    cols: next.cols,
    rows: next.rows,
    cellWidth: next.cellWidth,
    cellHeight: next.cellHeight,
  })
  geometry = next
  wheelReader = null
}

/** RIS 复位 + 整段重写（与回放终端同一套写法）。 */
function rewrite() {
  if (!terminal) return
  const text = defaultReplacer.replaceText(String(props.text ?? ''))
  terminal.writeText('\x1bc' + text)
  terminal.invalidateAll()
  viewport?.jumpToTop()
}

function cancelFrame() {
  if (frameHandle === null) return
  if (typeof cancelAnimationFrame === 'function') cancelAnimationFrame(frameHandle)
  else clearTimeout(frameHandle)
  frameHandle = null
}

function scheduleFrame(kind = 'render') {
  if (!terminal || disposed) return
  // update 优先级高于 render
  pendingFrame = kind === 'update' || pendingFrame === 'update' || !pendingFrame ? kind : pendingFrame
  if (frameHandle !== null) return
  const raf =
    typeof requestAnimationFrame === 'function'
      ? requestAnimationFrame
      : (cb) => setTimeout(cb, 0)
  frameHandle = raf(() => {
    frameHandle = null
    const current = pendingFrame
    pendingFrame = null
    if (!terminal || disposed) return
    if (current === 'update') {
      applyGeometry()
      rewrite()
    }
    terminal.render()
  })
}

function onWheel(event) {
  if (!terminal || !viewport || !geometry) return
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
  scheduleFrame('render')
}

async function loadUsableFont() {
  // 按当前 backendBase() 动态注册默认字体三个 face（与实时终端同源）。
  void ensureDefaultFontLoaded()
  try {
    return await ensureTermFontLoaded(termFont.value)
  } catch {
    return false
  }
}

onMounted(async () => {
  const canvas = canvasEl.value
  if (!canvas) return
  await loadUsableFont()
  if (disposed) return
  refreshCellHeight()
  await nextTick()
  const initial = fitGeometry()
  try {
    terminal = await mountTerminal(canvas, {
      cols: initial.cols,
      rows: initial.rows,
      cellWidth: initial.cellWidth,
      cellHeight: initial.cellHeight,
      fontFamily: fontFamily(),
      fontSize: termFontSize.value,
      dpr: initial.dpr,
      theme: config.terminalTheme,
      blinkMode: config.blinkMode,
      boldMode: config.boldMode,
      italicMode: config.italicMode,
      scrollbackLines: SCROLLBACK_LINES,
    })
  } catch (error) {
    console.error('触发器测试预览终端挂载失败', error)
    return
  }
  if (disposed) {
    terminal.dispose()
    terminal = null
    return
  }
  geometry = initial
  viewport = createViewportController(terminal.engine)
  scheduleFrame('update')

  const el = hostEl.value
  if (el && typeof ResizeObserver !== 'undefined') {
    lastHostWidth = el.clientWidth
    resizeObserver = new ResizeObserver((entries) => {
      const width = Number(entries[0]?.contentRect?.width ?? el.clientWidth)
      const nextWidth = Number.isFinite(width) ? width : el.clientWidth
      if (nextWidth === lastHostWidth) return
      lastHostWidth = nextWidth
      scheduleFrame('update')
    })
    resizeObserver.observe(el)
  }
})

watch(
  () => props.text,
  () => scheduleFrame('update'),
  { flush: 'post' },
)

watch([termFont, termFontSize], async ([font]) => {
  const usable = font ? await loadUsableFont() : true
  if (!terminal || disposed) return
  terminal.setFont(usable ? termFontStack() : MONO_FONT_STACK, termFontSize.value)
  refreshCellHeight()
  await nextTick()
  scheduleFrame('update')
})

// 默认字体（PymudMono SC 三个 face）迟到就位 / 切换后端后重载完成：
// 重测格高与格宽 → 下一帧重新布局（可能 resize）→ 重写文本并重绘。
watch(wideFallbackReady, (ready) => {
  if (!ready || !terminal || disposed) return
  terminal.setFont(termFontStack(), termFontSize.value)
  refreshCellHeight()
  scheduleFrame('update')
})

watch(
  () => config.terminalTheme,
  (theme) => {
    terminal?.setTheme(theme)
    scheduleFrame('render')
  },
  { deep: true },
)
watch(
  () => config.blinkMode,
  (mode) => {
    terminal?.setBlinkMode(mode)
    scheduleFrame('render')
  },
)
watch(
  () => config.boldMode,
  (mode) => {
    terminal?.setBoldMode(mode)
    scheduleFrame('render')
  },
)
watch(
  () => config.italicMode,
  (mode) => {
    terminal?.setItalicMode(mode)
    scheduleFrame('render')
  },
)

onBeforeUnmount(() => {
  disposed = true
  cancelFrame()
  pendingFrame = null
  resizeObserver?.disconnect()
  resizeObserver = null
  terminal?.dispose()
  terminal = null
  viewport = null
  wheelReader = null
})
</script>

<template>
  <div
    ref="hostEl"
    class="relative w-full overflow-hidden"
    data-testid="trigger-test-preview-terminal"
    :style="{ height: `${hostHeight}px` }"
    @wheel="onWheel"
  >
    <canvas
      ref="canvasEl"
      class="absolute block"
      data-testid="trigger-test-preview-canvas"
      :style="{ left: `${canvasOffset.left}px`, top: `${canvasOffset.top}px` }"
    />
  </div>
</template>
