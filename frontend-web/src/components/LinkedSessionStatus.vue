<script setup>
// 状态面板（docs/design/status-panel.md §5–§12）：按后端下发的 layout + data 渲染 widget 行。
//
// 协议要点：
// - layout 只在「首次 / 布局变了 / 订阅补发」时出现；只收到 data 时只更新绑定值，不重建元素；
// - 七类 widget：text / progress / link / button / break / list / spacer；
//   未知类型留占位标记（§12.7）；
// - break 表示后续 widget 另起一行（§6.8）——面板按 break 切成多行，每行一个 flex 容器；
// - list 是一组重复渲染的子项（§6.9），模板里的绑定先查当前元素属性、再回落顶层 data（§5.5）；
// - 行内没有任何自动间距（§12.4）——间隔只由 spacer 表达（§6.10）；
// - col 是起始字符列位（§6.11）——像素由本组件量，算法在 utils/statusColumns.js；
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
import { statusPanelLineHeightEm } from '../termMetrics.js'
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
  sessionId: { type: String, default: null },
})

const store = useSessionStore()
const { sendLinkClick } = useMudSocket()

const targetId = computed(() => props.sessionId || store.activeSessionId)

/**
 * 状态面板的行高（em）—— 与终端的格高口径**同源**（D-R7）。
 *
 * 格高 = max(字号 × 行高倍数, 字体行框高)（D-R4）→ 面板行高取同一个式子
 * （字号那项在 HTML 里是「1 倍」→ 行高倍数直接就是系数）。
 *
 * ⚠️ 口径本体在 `termMetrics.js` 的 `statusPanelLineHeightEm()`（纯函数）——
 *   放这里是为了能**直接断言口径**而不必读 DOM 的 inline style（M7 / S7.1）。
 */
const statusLineHeight = computed(() => statusPanelLineHeightEm())

/** 族名 / 字号（同样与终端同源；一并 expose 出来供测试断言「同源」而非读 DOM）。 */
const statusFontFamily = computed(() => termFontStack())
const statusFontSize = computed(() => termFontSize.value)

const rows = computed(() => {
  const s = targetId.value ? store.eachSession[targetId.value] : null
  // bufferLines 是原始数组（markRaw，不参与 Vue 代理）→ 显式依赖版本号，
  // 追加 / 裁剪 / 重建 / 清空后 buffer_lines 仍实时刷新。
  void s?.bufferRevision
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

// 行：按 break 切分（§6.8）——每行是独立的 flex 容器，行与行纵向堆叠。
const widgetRows = computed(() => splitStatusRows(widgets.value))

// ── 列对齐（§6.11 / §12.5）────────────────────────────────────
// 协议只声明「起始字符列位」，像素由客户端量：这里量出每个 widget 的实际渲染宽度
// 与 1 个标准字符宽，交给纯函数（utils/statusColumns.js）算左偏移，再套成 margin-left。
// 行内没有任何自动间距（§12.4），这里补的是列位空白，不是 widget 之间的间隔。
const widgetEls = new Map()
// progress 的轨道与内嵌数值：量宽度用（判断数值能不能塞进条里，§8.9）
const barEls = new Map()
const innerValueEls = new Map()
const refSetters = new Map()
const widths = reactive({})
// 内嵌数值是否放得下：放不下就退回条外（数值必须始终可见，§12.8）
const innerFits = reactive({})
const charWidth = ref(0)
const charEl = ref(null)

/**
 * 每个元素一个稳定的 ref 回调：内联箭头每次渲染都是新函数，会让 Vue 反复重设 ref。
 *
 * @param {string} ns 命名空间（widget / bar / inner）—— 同一 widget 有多个待测元素
 */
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
  measureInnerValues()
}

/**
 * 内嵌数值能不能塞进条里（§8.9）。
 *
 * 塞不下时**不是隐藏数值**，而是把它挪到条右侧：数值必须始终可见
 * （§12.8「颜色不能是唯一的信息载体」），位置变了，数值还在。
 *
 * 量不到宽度（0：测试环境或尚未布局）→ 假定放得下 —— 宁可让文字被条裁掉，
 * 也不能凭空多出一个条外数值。
 */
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
// 布局 / 数据变了 → 内容宽度变了 → 重量；字号变了同理。
watch(widgetRows, scheduleMeasure)
watch(termFontSize, scheduleMeasure)
// 内嵌数值放不下 → 数值挪到条外 → 宽度变了 → 再量一次（收敛：挪出去后条更窄，只会更放不下）。
watch(innerFits, scheduleMeasure)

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

/**
 * 条的实际像素高（§12.3）：协议给的是**字高倍数**，这里按当前字号换算。
 *
 * 面板字号跟随终端（12–20px 可调），条高用倍数表达才能一直跟着字走 ——
 * 固定像素的条在 20px 字号下只有字高的一半。
 */
function barHeightPx(w) {
  return heightToPx(w.heightFactor, termFontSize.value)
}

// 轨道：只有边框没有颜色（§12.5「空管」的视觉定义）。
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

/**
 * 内嵌数值的行内样式（§8.9）。
 *
 * 前景色是**反色**：白字 + CSS difference 混合 = 背后背景色逐通道取反，
 * 落在填充段上是填充色反色、落在空轨道上是面板底色反色 —— 自动跟随主题，
 * 不必为每个档位色再配一个「压字色」。
 *
 * 字号：跟着条高走，但**不超过正文**——数值是面板文字的一部分，
 * 比周围正文还大反而突兀；同时要扣掉边框才放得下。
 *
 * 放不下时用 visibility 隐藏而不是移除：元素留在 DOM 里才能量出宽度，
 * 布局变化后可能又放得下。
 */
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
/**
 * 暴露面板的排版口径（族名 / 字号 / 行高）—— **组件契约**。
 *
 * 用途：让测试能断言「面板排版与终端同源」**而不必读 DOM 的 inline style** ——
 * inline style 是**视觉断言**（改一次样式就红，与行为无关），已被 M7 / S7.1
 * 的出口判据「没有一条断言 DOM 结构」排除。
 */
defineExpose({ statusFontFamily, statusFontSize, statusLineHeight })
</script>

<template>
  <div
    class="bg-[var(--pymud-window-bg)] px-3 py-1 font-mono-stack"
    :style="{
      fontFamily: statusFontFamily,
      fontSize: `${statusFontSize}px`,
      // ⚠️ **行高显式声明**（D-R7）：不写 → 落到 Tailwind preflight 的 1.5em
      //   → 面板行高与终端格高**不同源**。口径 = max(行高倍数, 行框下限)
      //   （与终端的格高口径 D-R4 同源）。
      lineHeight: `${statusLineHeight}em`,
      color: 'var(--pymud-ui-fg)',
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
                :style="{ color: r.color }"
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
              :style="{ color: r.color }"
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
                :style="{ color: r.color }"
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
              <!-- 内嵌数值（§8.9）：压在条上，颜色用背景色反色。
                   外层负责定位与混合，内层是文字本体（量宽度用：外层被 inset 拉伸，量不到文字宽）。 -->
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
              :style="{ color: r.color }"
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
              :style="{ color: r.color }"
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
              :style="{ color: r.color }"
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
              :style="{ color: r.color }"
            >{{ r.text }}</span>
          </span>

          <!-- spacer：纯间隔，宽度以标准字符宽为单位（§6.10 / §12.5）。 -->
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
    </div>
    <!-- 标准字符宽的探针：等宽字体下 '0' 的宽度 = 1 个字符宽（§12.4 / §12.5）。 -->
    <span ref="charEl" data-testid="status-char-width" aria-hidden="true" class="status-char-probe">0</span>
  </div>
</template>

<style scoped>
/* 进度条：内嵌数值的容器（§8.9）。
   position: relative 是内嵌数值绝对定位的参照系。 */
.status-progress-bar {
  position: relative;
}

/* 轨道内的分段容器：铺满轨道，段宽百分比以它为基准。 */
.status-progress-segments {
  display: inline-flex;
  width: 100%;
  height: 100%;
}

/* 内嵌数值：压在条上居中（§8.9）。
 *
 * 反色的做法是「白字 + difference 混合」：混合结果 = |前景 − 背景|，
 * 白字即等于背景色逐通道取反 —— 落在填充段上是填充色反色，
 * 落在空轨道上是面板底色反色，且**自动跟随主题**（不必为每个档位色
 * 另配一个「压字色」变量）。
 *
 * 代价：混合组不能被 isolation / filter / transform / opacity<1 隔断 ——
 * 面板容器刻意不加这些属性；将来若加了，内嵌数值的可读性要重新评估。
 */
.status-progress-inner-value {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  mix-blend-mode: difference;
  pointer-events: none;
}

/* 内嵌数值的文字本体：flex: none —— 不被压缩，量到的就是文字的自然宽度
   （外层被 inset 拉伸成条宽，量它会永远得出「放得下」的结论）。 */
.status-progress-inner-text {
  flex: none;
  white-space: nowrap;
}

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
  color: var(--pymud-ui-fg);
  cursor: pointer;
}
.status-button:hover { background: var(--pymud-panel-border); }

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
