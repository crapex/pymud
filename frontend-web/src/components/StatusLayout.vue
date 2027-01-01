<script setup>
// 状态面板布局渲染（协议 v2，docs/design/status-panel.md §6–§12）：
// - 按 layout + data 构建视图模型，按 break 切成行；
// - panel 容器按 direction（row/column）渲染为分栏，每栏递归渲染自己的
//   layout（独立测量与 col 列对齐）；
// - 所有文本 run 同时渲染前景色与背景色（ANSI 旁路 16 色 / span 配置背景）；
// - 颜色一律走 CSS 变量，禁止 HTML / innerHTML。
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { useSessionStore } from '../stores/session.js'
import { useMudSocket } from '../composables/useMudSocket.js'
import { termFontSize } from '../termFont.js'
import {
  buildStatusWidgets,
  splitStatusRows,
  TRACK_BORDER,
  INNER_VALUE_FG,
  INNER_VALUE_PADDING,
  heightToPx,
} from '../utils/statusPanel.js'
import { computeColumnOffsets } from '../utils/statusColumns.js'

const props = defineProps({
  layout: { type: Array, default: () => [] },
  data: { type: Object, default: () => ({}) },
  sessionId: { type: String, default: null },
  depth: { type: Number, default: 0 },
})

const store = useSessionStore()
const { sendLinkClick } = useMudSocket()

const targetId = computed(() => props.sessionId || store.activeSessionId)

// 视图模型：协议语义 → 组件要画的东西（算法在 utils/statusPanel.js，可单独测）。
const widgets = computed(() => buildStatusWidgets(
  props.layout || [],
  props.data || {},
  props.depth,
))

// 行：按 break 切分（§6.8）——每行是独立的 flex 容器，行与行纵向堆叠。
// panel 独占一行（block 级容器），前后相邻 widget 各起一行（§6.13）。
const widgetRows = computed(() => splitStatusRows(widgets.value))

// ── 列对齐（§6.11 / §12.5）────────────────────────────────────
// 每个 StatusLayout 实例（顶层 / 每个 panel 子栏）独立测量并维护列游标：
// col 的相对 1 列 = 本栏内容区左缘。
const widgetEls = new Map()
const barEls = new Map()
const innerValueEls = new Map()
const refSetters = new Map()
const widths = reactive({})
const innerFits = reactive({})
const charWidth = ref(0)
const charEl = ref(null)

function refSetter(ns, key) {
  const id = `${ns}:${key}`
  let setter = refSetters.get(id)
  if (!setter) {
    setter = (el) => {
      const map = ns === 'bar' ? barEls : ns === 'inner' ? innerValueEls : widgetEls
      if (el) map.set(key, el)
      else map.delete(key)
    }
    refSetters.set(id, setter)
  }
  return setter
}

function measure() {
  const probe = charEl.value
  const cw = probe ? probe.getBoundingClientRect().width : 0
  charWidth.value = cw > 0 ? cw : 0
  const next = {}
  for (const [key, el] of widgetEls) {
    next[key] = el.getBoundingClientRect().width
  }
  for (const key of Object.keys(widths)) {
    if (!(key in next)) delete widths[key]
  }
  Object.assign(widths, next)
  measureInnerValues()
}

function measureInnerValues() {
  const next = {}
  for (const [key, valueEl] of innerValueEls) {
    const barEl = barEls.get(key)
    const barWidth = barEl ? barEl.getBoundingClientRect().width : 0
    const valueWidth = valueEl.getBoundingClientRect().width
    next[key] = barWidth > 0 ? valueWidth + INNER_VALUE_PADDING <= barWidth : true
  }
  for (const key of Object.keys(innerFits)) {
    if (!(key in next)) delete innerFits[key]
  }
  Object.assign(innerFits, next)
}

function scheduleMeasure() {
  nextTick(measure)
}

onMounted(scheduleMeasure)
watch(widgetRows, scheduleMeasure)
watch(termFontSize, scheduleMeasure)
watch(innerFits, scheduleMeasure)

const rowOffsets = computed(() => widgetRows.value.map(
  (row) => computeColumnOffsets(row, widths, charWidth.value),
))

function widgetStyle(ri, wi, extra) {
  const row = rowOffsets.value[ri]
  const offset = row ? row[wi] : 0
  return { marginLeft: `${offset}px`, ...(extra || {}) }
}

function runStyle(run) {
  const style = { color: run.color }
  if (run && run.background) style.backgroundColor = run.background
  return style
}

function barHeightPx(w) {
  return heightToPx(w.heightFactor, termFontSize.value)
}

function barStyle(w) {
  return {
    ...w.widthStyle,
    height: `${barHeightPx(w)}px`,
    borderWidth: '1px',
    borderStyle: 'solid',
    borderColor: TRACK_BORDER,
    borderRadius: '2px',
    background: 'transparent',
    boxSizing: 'border-box',
  }
}

function innerValueStyle(w) {
  const barPx = barHeightPx(w)
  const fontSize = Math.max(1, Math.min(barPx - 2, termFontSize.value))
  return {
    color: INNER_VALUE_FG,
    fontSize: `${fontSize}px`,
    lineHeight: 1,
    visibility: innerFits[w.key] === false ? 'hidden' : 'visible',
  }
}

function panelStyle(panel) {
  const style = {
    gap: `${panel.gap}ch`,
  }
  if (panel.background) style.background = panel.background
  if (panel.direction === 'row') {
    style.flexDirection = 'row'
    style.alignItems = 'flex-start'
    style.flexWrap = panel.wrap ? 'wrap' : 'nowrap'
  } else {
    style.flexDirection = 'column'
    style.alignItems = 'stretch'
    style.flexWrap = 'nowrap'
  }
  return style
}

function onAction(action) {
  if (!action) return
  if (action.kind === 'command') {
    if (!targetId.value) return
    sendLinkClick(targetId.value, action.command)
    return
  }
  if (action.kind === 'url') {
    window.open(action.url, '_blank', 'noopener,noreferrer')
  }
}
</script>

<template>
  <div
    :data-testid="depth === 0 ? 'status-content' : 'status-layout'"
    class="flex flex-col"
    :style="{ whiteSpace: 'pre-wrap' }"
  >
    <template v-for="(row, ri) in widgetRows" :key="`row${ri}`">
      <div
        v-if="row.length === 1 && row[0].type === 'panel'"
        :data-testid="row[0].direction === 'row' ? 'status-panel-row' : 'status-panel-column'"
        class="status-panel"
        :class="{
          'status-panel--row': row[0].direction === 'row',
          'status-panel--column': row[0].direction === 'column',
          'status-panel--wrap': row[0].direction === 'row' && row[0].wrap,
          'status-panel--divider': row[0].divider,
        }"
        :style="panelStyle(row[0])"
      >
        <div
          v-for="pane in row[0].panes"
          :key="pane.key"
          data-testid="status-panel-pane"
          class="status-panel-pane min-w-0"
          :style="pane.style"
        >
          <StatusLayout
            :layout="pane.layout"
            :data="data"
            :session-id="sessionId"
            :depth="depth + 1"
          />
        </div>
      </div>
      <div
        v-else
        data-testid="status-row"
        class="flex flex-wrap items-center gap-0"
      >
        <template v-for="(w, wi) in row" :key="w.key">
          <span
            v-if="w.type === 'text'"
            :ref="refSetter('widget', w.key)"
            :style="widgetStyle(ri, wi)"
            data-testid="status-widget-text"
            class="inline-flex items-center"
          >
            <span
              v-for="(s, sIdx) in w.spans"
              :key="sIdx"
              data-testid="status-text-span"
              :style="{ color: s.color }"
            >
              <span
                v-for="(r, rIdx) in s.runs"
                :key="rIdx"
                data-testid="status-text-run"
                :style="runStyle(r)"
              >{{ r.text }}</span>
            </span>
          </span>

          <span
            v-else-if="w.type === 'separator'"
            :ref="refSetter('widget', w.key)"
            :style="widgetStyle(ri, wi)"
            data-testid="status-widget-separator"
            class="inline-flex items-center"
          >
            <span
              v-for="(r, rIdx) in w.runs"
              :key="rIdx"
              data-testid="status-separator-run"
              :style="runStyle(r)"
            >{{ r.text }}</span>
          </span>

          <span
            v-else-if="w.type === 'placeholder'"
            :ref="refSetter('widget', w.key)"
            :style="widgetStyle(ri, wi)"
            data-testid="status-widget-placeholder"
            class="inline-flex items-center"
          >{{ w.text }}</span>

          <span
            v-else-if="w.type === 'progress'"
            :ref="refSetter('widget', w.key)"
            :style="widgetStyle(ri, wi)"
            data-testid="status-widget-progress"
            class="inline-flex items-center gap-1"
          >
            <span v-if="w.label" data-testid="status-progress-label" class="inline-flex items-center">
              <span
                v-for="(r, rIdx) in w.labelRuns"
                :key="rIdx"
                data-testid="status-progress-label-run"
                :style="runStyle(r)"
              >{{ r.text }}</span>
            </span>
            <span
              :ref="refSetter('bar', w.key)"
              data-testid="status-progress-bar"
              class="status-progress-bar inline-flex overflow-hidden"
              :style="barStyle(w)"
            >
              <span data-testid="status-progress-segments" class="status-progress-segments">
                <span
                  v-for="(seg, si) in w.segments"
                  :key="si"
                  data-testid="status-progress-segment"
                  :data-role="seg.role"
                  class="inline-block h-full"
                  :style="{ flex: `0 0 ${seg.percent}%`, background: seg.color }"
                ></span>
              </span>
              <span
                v-if="w.showValue && w.valuePosition === 'inside'"
                data-testid="status-progress-inner-value"
                class="status-progress-inner-value"
                :style="innerValueStyle(w)"
              >
                <span
                  :ref="refSetter('inner', w.key)"
                  data-testid="status-progress-inner-text"
                  class="status-progress-inner-text"
                >{{ w.valueText }}</span>
              </span>
            </span>
            <span
              v-if="w.showValue && (w.valuePosition !== 'inside' || innerFits[w.key] === false)"
              data-testid="status-progress-value"
            >{{ w.valueText }}</span>
          </span>

          <a
            v-else-if="w.type === 'link' && w.action"
            :ref="refSetter('widget', w.key)"
            :style="widgetStyle(ri, wi)"
            data-testid="status-widget-link"
            class="status-link"
            href="#"
            @click.prevent="onAction(w.action)"
          >
            <span
              v-for="(r, rIdx) in w.runs"
              :key="rIdx"
              data-testid="status-link-run"
              :style="runStyle(r)"
            >{{ r.text }}</span>
          </a>
          <span
            v-else-if="w.type === 'link'"
            :ref="refSetter('widget', w.key)"
            :style="widgetStyle(ri, wi)"
            data-testid="status-widget-link"
            class="status-link"
            aria-disabled="true"
          >
            <span
              v-for="(r, rIdx) in w.runs"
              :key="rIdx"
              data-testid="status-link-run"
              :style="runStyle(r)"
            >{{ r.text }}</span>
          </span>

          <button
            v-else-if="w.type === 'button' && w.action"
            :ref="refSetter('widget', w.key)"
            :style="widgetStyle(ri, wi)"
            data-testid="status-widget-button"
            class="status-button"
            type="button"
            @click="onAction(w.action)"
          >
            <span
              v-for="(r, rIdx) in w.runs"
              :key="rIdx"
              data-testid="status-button-run"
              :style="runStyle(r)"
            >{{ r.text }}</span>
          </button>
          <span
            v-else-if="w.type === 'button'"
            :ref="refSetter('widget', w.key)"
            :style="widgetStyle(ri, wi)"
            data-testid="status-widget-button"
            class="status-button"
            aria-disabled="true"
          >
            <span
              v-for="(r, rIdx) in w.runs"
              :key="rIdx"
              data-testid="status-button-run"
              :style="runStyle(r)"
            >{{ r.text }}</span>
          </span>

          <span
            v-else-if="w.type === 'spacer'"
            :ref="refSetter('widget', w.key)"
            :style="widgetStyle(ri, wi, { width: `${w.width}ch` })"
            data-testid="status-widget-spacer"
            class="inline-block"
          ></span>

          <span
            v-else
            :ref="refSetter('widget', w.key)"
            :style="widgetStyle(ri, wi)"
            data-testid="status-widget-unknown"
            class="status-unknown"
            :title="w.title"
            :aria-label="w.title"
          ></span>
        </template>
      </div>
    </template>
    <span ref="charEl" data-testid="status-char-width" aria-hidden="true" class="status-char-probe">0</span>
  </div>
</template>

<style scoped>
.status-panel {
  display: flex;
  min-width: 0;
}

.status-panel--row > .status-panel-pane {
  padding-left: 8px;
  padding-right: 8px;
}
.status-panel--row > .status-panel-pane:first-child {
  padding-left: 0;
}
.status-panel--row > .status-panel-pane:last-child {
  padding-right: 0;
}
.status-panel--divider.status-panel--row > .status-panel-pane + .status-panel-pane {
  border-left: 1px solid var(--pymud-panel-border);
}

.status-panel--column > .status-panel-pane + .status-panel-pane {
  padding-top: 4px;
}
.status-panel--divider.status-panel--column > .status-panel-pane + .status-panel-pane {
  border-top: 1px solid var(--pymud-panel-border);
}

.status-progress-bar {
  position: relative;
}

.status-progress-segments {
  display: inline-flex;
  width: 100%;
  height: 100%;
}

.status-progress-inner-value {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  mix-blend-mode: difference;
  pointer-events: none;
}

.status-progress-inner-text {
  flex: none;
  white-space: nowrap;
}

.status-link {
  color: var(--pymud-tone-accent);
  text-decoration: underline;
  cursor: pointer;
}
.status-link:hover { opacity: 0.85; }
.status-link:active { opacity: 0.7; }

.status-button {
  height: 20px;
  padding: 0 8px;
  border-width: 1px;
  border-style: solid;
  border-color: var(--pymud-panel-border);
  border-radius: 2px;
  background: transparent;
  color: var(--pymud-ui-fg);
  cursor: pointer;
}
.status-button:hover { background: var(--pymud-panel-border); }

.status-link:focus-visible,
.status-button:focus-visible {
  outline: 1px solid var(--pymud-focus-ring);
}

.status-unknown {
  display: inline-block;
  width: 12px;
  height: 12px;
  border-width: 1px;
  border-style: dashed;
  border-color: var(--pymud-text-muted);
}

.status-char-probe {
  position: absolute;
  visibility: hidden;
  white-space: pre;
  pointer-events: none;
}
</style>
