<script setup>
// 状态面板（docs/status-panel.md §5–§12）：按后端下发的 layout + data 渲染 widget 行。
//
// 协议要点：
// - layout 只在「首次 / 布局变了 / 订阅补发」时出现；只收到 data 时只更新绑定值，不重建元素；
// - 八类 widget：text / progress / indicator / link / button / break / list / spacer；
//   未知类型留占位标记（§12.7）；
// - break 表示后续 widget 另起一行（§6.9）——面板按 break 切成多行，每行一个 flex 容器；
// - list 是一组重复渲染的子项（§6.10），模板里的绑定先查当前元素属性、再回落顶层 data（§5.5）；
// - 行内没有任何自动间距（§12.4）——间隔只由 spacer 表达（§6.11）；
// - col 是起始字符列位（§6.12）——像素由本组件量，算法在 utils/statusColumns.js；
// - 颜色一律走 CSS 变量（§12.2），协议里没有色值；禁止 HTML（§6.3），
//   所以这里不用 innerHTML 直插，span 文本一律走 textContent。
//
// sessionId 不传时回落到全局活动会话（向后兼容）；多栏并行时状态面板在分栏内部，
// 要显示的是「该栏当前标签」的会话，不是全局活动会话。
//
// 这块按列看，所以整块用等宽字体（.font-mono-stack 来自 src/fonts.css）：
// 三个标签长度不一（last_event_seq 13 字符 / state 5 / buffer_lines 12），
// 比例字体下值列会参差。字体/字号跟随终端选择（2026-11-30）：内联 font-family 走
// termFontStack()（未选字体时 = MONO_FONT_STACK，与 .font-mono-stack 同一份定义，默认显示不变），
// 内联 font-size 走 termFontSize（原写死 12px）。
// 标签列宽用 min-w-[13ch] 而非固定 w-32：ch 随字号缩放（128px 是按 12px 算的，
// 字号 20 时放不下 last_event_seq 会与值列重叠）；三行同一个类 → 标签列仍等宽、
// 值列对齐（shrink-0 防止空间不够时被压窄）。
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { useSessionStore } from '../stores/session.js'
import { useMudSocket } from '../composables/useMudSocket.js'
import { termFontSize, termFontStack } from '../termFont.js'
import { buildStatusWidgets, splitStatusRows, TRACK_BORDER } from '../utils/statusPanel.js'
import { computeColumnOffsets } from '../utils/statusColumns.js'

const props = defineProps({
  sessionId: { type: String, default: null },
})

const store = useSessionStore()
const { sendLinkClick } = useMudSocket()

const targetId = computed(() => props.sessionId || store.activeSessionId)

const rows = computed(() => {
  const s = targetId.value ? store.eachSession[targetId.value] : null
  return [
    { label: 'last_event_seq', value: s ? s.lastSeq : 0 },
    { label: 'state', value: s ? s.status : '—' },
    { label: 'buffer_lines', value: s ? s.bufferLines.length : 0 },
  ]
})

// 状态内容：{ layout: [widget], data: {} }；null = 没有状态 → 显示三行指标。
const statusContent = computed(() => {
  const s = targetId.value ? store.eachSession[targetId.value] : null
  return s?.statusContent || null
})

// 视图模型：协议语义 → 组件要画的东西（算法在 utils/statusPanel.js，可单独测）。
const widgets = computed(() => buildStatusWidgets(
  statusContent.value?.layout || [],
  statusContent.value?.data || {},
))

// 行：按 break 切分（§6.9）——每行是独立的 flex 容器，行与行纵向堆叠。
const widgetRows = computed(() => splitStatusRows(widgets.value))

// ── 列对齐（§6.12 / §12.5）────────────────────────────────────
// 协议只声明「起始字符列位」，像素由客户端量：这里量出每个 widget 的实际渲染宽度
// 与 1 个标准字符宽，交给纯函数（utils/statusColumns.js）算左偏移，再套成 margin-left。
// 行内没有任何自动间距（§12.4），这里补的是列位空白，不是 widget 之间的间隔。
const widgetEls = new Map()
const refSetters = new Map()
const widths = reactive({})
const charWidth = ref(0)
const charEl = ref(null)

/** 每个 widget 一个稳定的 ref 回调：内联箭头每次渲染都是新函数，会让 Vue 反复重设 ref。 */
function refSetter(key) {
  let setter = refSetters.get(key)
  if (!setter) {
    setter = (el) => {
      if (el) widgetEls.set(key, el)
      else widgetEls.delete(key)
    }
    refSetters.set(key, setter)
  }
  return setter
}

/** 量一遍：标准字符宽 + 每个 widget 的实际宽度（量不到就当 0 → 不做对齐）。 */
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
}

function scheduleMeasure() {
  nextTick(measure)
}

onMounted(scheduleMeasure)
// 布局 / 数据变了 → 内容宽度变了 → 重量；字号变了同理。
watch(widgetRows, scheduleMeasure)
watch(termFontSize, scheduleMeasure)

// 每行的左偏移（px）：break 之后每行独立，游标重置。
const rowOffsets = computed(() => widgetRows.value.map(
  (row) => computeColumnOffsets(row, widths, charWidth.value),
))

/** widget 根元素的内联样式：左偏移用 margin-left 表达（协议里没有别的间距字段）。 */
function widgetStyle(ri, wi, extra) {
  const row = rowOffsets.value[ri]
  const offset = row ? row[wi] : 0
  return { marginLeft: `${offset}px`, ...(extra || {}) }
}

// 轨道：只有边框没有颜色（§12.5「空管」的视觉定义）。
function barStyle(w) {
  return {
    ...w.widthStyle,
    height: `${w.heightPx}px`,
    borderWidth: '1px',
    borderStyle: 'solid',
    borderColor: TRACK_BORDER,
    borderRadius: '2px',
    background: 'transparent',
    boxSizing: 'border-box',
  }
}

// 色点：成立 → 实心 tone 色；alwaysShow 但不成立 → 实心 muted；
// 占位态（绑定缺失）→ 空心 muted（§12.6）。
function dotStyle(w) {
  return {
    width: '8px',
    height: '8px',
    borderRadius: '50%',
    background: w.active ? w.color : (w.placeholder ? 'transparent' : w.color),
    borderWidth: w.active || !w.placeholder ? '0' : '1px',
    borderStyle: 'solid',
    borderColor: w.color,
    boxSizing: 'border-box',
    flexShrink: 0,
  }
}

// 动作分发（§9）：命令型发 mud.session.link.click；URL 型本地开新标签。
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
    class="bg-[var(--pymud-panel-bg)] px-3 py-1 font-mono-stack"
    :style="{
      fontFamily: termFontStack(),
      fontSize: `${termFontSize}px`,
      color: 'var(--pymud-text-primary)',
    }"
  >
    <template v-if="!statusContent">
      <div v-for="r in rows" :key="r.label" class="flex gap-2">
        <span
          data-testid="status-metric-label"
          class="min-w-[13ch] shrink-0"
          :style="{ color: 'var(--pymud-text-muted)' }"
        >{{ r.label }}</span>
        <span data-testid="status-metric-value">{{ r.value }}</span>
      </div>
    </template>
    <div
      v-else
      data-testid="status-content"
      class="flex flex-col"
      :style="{ whiteSpace: 'pre-wrap' }"
    >
      <div
        v-for="(row, ri) in widgetRows"
        :key="`row${ri}`"
        data-testid="status-row"
        class="flex flex-wrap items-center gap-0"
      >
        <template v-for="(w, wi) in row" :key="w.key">
          <span
            v-if="w.type === 'text'"
            :ref="refSetter(w.key)"
            :style="widgetStyle(ri, wi)"
            data-testid="status-widget-text"
            class="inline-flex items-center"
          >
            <span
              v-for="(s, si) in w.spans"
              :key="si"
              data-testid="status-text-span"
              :style="{ color: s.color }"
            >{{ s.text }}</span>
          </span>

          <span
            v-else-if="w.type === 'separator'"
            :ref="refSetter(w.key)"
            :style="widgetStyle(ri, wi)"
            data-testid="status-widget-separator"
            class="inline-flex items-center"
          >{{ w.text }}</span>

          <span
            v-else-if="w.type === 'placeholder'"
            :ref="refSetter(w.key)"
            :style="widgetStyle(ri, wi)"
            data-testid="status-widget-placeholder"
            class="inline-flex items-center"
          >{{ w.text }}</span>

          <span
            v-else-if="w.type === 'progress'"
            :ref="refSetter(w.key)"
            :style="widgetStyle(ri, wi)"
            data-testid="status-widget-progress"
            class="inline-flex items-center gap-1"
          >
            <span v-if="w.label" data-testid="status-progress-label">{{ w.label }}</span>
            <span data-testid="status-progress-bar" class="inline-flex overflow-hidden" :style="barStyle(w)">
              <span
                v-for="(seg, si) in w.segments"
                :key="si"
                data-testid="status-progress-segment"
                :data-role="seg.role"
                class="inline-block h-full"
                :style="{ flex: `0 0 ${seg.percent}%`, background: seg.color }"
              ></span>
            </span>
            <span v-if="w.showValue" data-testid="status-progress-value">{{ w.valueText }}</span>
          </span>

          <button
            v-else-if="w.type === 'indicator' && w.action"
            :ref="refSetter(w.key)"
            :style="widgetStyle(ri, wi)"
            data-testid="status-widget-indicator"
            class="status-indicator"
            type="button"
            :aria-label="w.ariaLabel"
            @click="onAction(w.action)"
          >
            <span data-testid="status-indicator-dot" class="inline-block" :style="dotStyle(w)"></span>
            <span v-if="w.label">{{ w.label }}</span>
          </button>
          <span
            v-else-if="w.type === 'indicator'"
            :ref="refSetter(w.key)"
            :style="widgetStyle(ri, wi)"
            data-testid="status-widget-indicator"
            class="status-indicator"
            :aria-label="w.ariaLabel"
          >
            <span data-testid="status-indicator-dot" class="inline-block" :style="dotStyle(w)"></span>
            <span v-if="w.label">{{ w.label }}</span>
          </span>

          <a
            v-else-if="w.type === 'link' && w.action"
            :ref="refSetter(w.key)"
            :style="widgetStyle(ri, wi)"
            data-testid="status-widget-link"
            class="status-link"
            href="#"
            @click.prevent="onAction(w.action)"
          >{{ w.text }}</a>
          <span
            v-else-if="w.type === 'link'"
            :ref="refSetter(w.key)"
            :style="widgetStyle(ri, wi)"
            data-testid="status-widget-link"
            class="status-link"
            aria-disabled="true"
          >{{ w.text }}</span>

          <button
            v-else-if="w.type === 'button' && w.action"
            :ref="refSetter(w.key)"
            :style="widgetStyle(ri, wi)"
            data-testid="status-widget-button"
            class="status-button"
            type="button"
            @click="onAction(w.action)"
          >{{ w.text }}</button>
          <span
            v-else-if="w.type === 'button'"
            :ref="refSetter(w.key)"
            :style="widgetStyle(ri, wi)"
            data-testid="status-widget-button"
            class="status-button"
            aria-disabled="true"
          >{{ w.text }}</span>

          <!-- spacer：纯间隔，宽度以标准字符宽为单位（§6.11 / §12.5）。 -->
          <span
            v-else-if="w.type === 'spacer'"
            :ref="refSetter(w.key)"
            :style="widgetStyle(ri, wi, { width: `${w.width}ch` })"
            data-testid="status-widget-spacer"
            class="inline-block"
          ></span>

          <span
            v-else
            :ref="refSetter(w.key)"
            :style="widgetStyle(ri, wi)"
            data-testid="status-widget-unknown"
            class="status-unknown"
            :title="w.title"
            :aria-label="w.title"
          ></span>
        </template>
      </div>
    </div>
    <!-- 标准字符宽的探针：等宽字体下 '0' 的宽度 = 1 个字符宽（§12.4 / §12.5）。 -->
    <span ref="charEl" data-testid="status-char-width" aria-hidden="true" class="status-char-probe">0</span>
  </div>
</template>

<style scoped>
/* 链接：accent 色 + 常显下划线（§12.5 / §12.9）。 */
.status-link {
  color: var(--pymud-tone-accent);
  text-decoration: underline;
  cursor: pointer;
}
.status-link:hover { opacity: 0.85; }
.status-link:active { opacity: 0.7; }

/* 按钮：平台原生外观 + 主题化（§12.5）。 */
.status-button {
  height: 20px;
  padding: 0 8px;
  border-width: 1px;
  border-style: solid;
  border-color: var(--pymud-panel-border);
  border-radius: 2px;
  background: transparent;
  color: var(--pymud-text-primary);
  cursor: pointer;
}
.status-button:hover { background: var(--pymud-panel-border); }

/* indicator：色点 + 标签；可点击时用原生 button（键盘可达，§12.8）。 */
.status-indicator {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 0;
  border: none;
  background: transparent;
  color: inherit;
  cursor: default;
}
button.status-indicator { cursor: pointer; }
button.status-indicator:focus-visible {
  outline: 1px solid var(--pymud-focus-ring);
}

/* 键盘可达（§12.8）：焦点环用主题变量。 */
.status-link:focus-visible,
.status-button:focus-visible {
  outline: 1px solid var(--pymud-focus-ring);
}

/* 未知 widget 的占位标记（§12.7）：12px 虚线方块。 */
.status-unknown {
  display: inline-block;
  width: 12px;
  height: 12px;
  border-width: 1px;
  border-style: dashed;
  border-color: var(--pymud-text-muted);
}

/* 标准字符宽的探针（§12.4）：等宽字体下 '0' 的宽度 = 1 个字符宽。
   绝对定位脱流 + 不可见 —— 不占面板空间，只用来量。 */
.status-char-probe {
  position: absolute;
  visibility: hidden;
  white-space: pre;
  pointer-events: none;
}
</style>
