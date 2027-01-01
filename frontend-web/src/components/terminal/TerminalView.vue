<script setup>
// 自研终端组件（M3 起顶替旧的 xterm.js 宿主）。
//
// 它只做三件事（专文 §5.3 / §5.8）：
//   ① 把**会话的行缓冲**（由 TracePayload 分派而来）写进引擎；
//   ② 把容器尺寸变化告知宿主（列数 / 行数）；
//   ③ 滚动：只把**用户主动滚动**转成引擎的原生视口调用，写入时不干预
//      （专文 §6.1）。
//
// ⚠️ **输入与键盘暂未实现**（M3/S3.4，用户裁定 2026-12-21）：pymud 的终端当前是
// **只读显示面** —— 输入走独立的命令输入框（`mud.session.command.send` 帧的
// payload 是**命令文本**，不是终端字节流），协议里没有承载原始按键字节的帧。
// 引擎侧其实有全套按键编码（`ghostty_key_encoder_*`），等协议侧定下承载方式
// 再接。现状由 tests/m3/input.test.ts 钉住。
//
// 写入前必过**宽度裁决第一层**（码位 1:1 替换，专文 §7.2.4）：服务端按
// EAW=A → 2 列排版，引擎固定按 1 格判 → 不替换则框线错位、块元素破格。
// 替换是 1:1 的 → 字符数不变 → 选区 / 复制 / 搜索命中的原文不被污染。
//
// 宽度替换**始终开启**（`client.beautify` 配置已移除）；替换层的内部调试开关
// 仅供内核测试使用，不再暴露为配置项。
//
// 组件只依赖终端内核（src/terminal/），终端内核**不依赖 Vue** —— 方向是单向的。
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useSessionStore } from '../../stores/session.js'
import { useConfigStore } from '../../stores/config.js'
import { termFont, termFontPrimaryFamily, termFontStack, termFontSize, ensureDefaultFontLoaded, wideFallbackReady } from '../../termFont.js'
import { termCellWidth, termLineHeight } from '../../termMetrics.js'
import { themeSignature } from '../../terminalTheme.js'
import { mountTerminal } from '../../terminal/view/mount.ts'
import { waitForFontReady } from '../../terminal/view/fontReady.ts'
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
import { clearGlyphMeasureCache } from '../../terminal/view/canvas2d/measure.ts'
import { defaultReplacer } from '../../terminal/width/replace.ts'
import { createExporter } from '../../terminal/width/export.ts'
import { createViewportController } from '../../terminal/view/viewport.ts'
import { cellAtPoint, engineCellAtPoint } from '../../terminal/view/selectionHit.ts'
import {
  applyPaneSelection,
  lineSelectionAt,
  normalizePaneSelection,
  paneSelectionText,
  wordSelectionAt,
} from '../../terminal/view/paneSelection.ts'
import {
  bottomSelectionForCross,
  crossSpansPanes,
  joinSelectionText,
  topSelectionForCross,
} from '../../terminal/view/crossSelection.ts'
import { createWheelScrollReader } from '../../terminal/view/scroll.ts'
import { createMessageSourceCache } from '../../terminal/source/messageSourceCache.ts'
import { DEFAULT_TABSTOP } from '../../terminal/source/rowsource.ts'
import { toEngineRows } from '../../terminal/source/messageCells.ts'
import {
  clampSplitRatioSetting,
  nextSplitRatio,
  splitLayout,
  splitPageRows,
  ratioFromPointer,
} from '../../terminal/view/splitLayout.ts'
import { createSplitInteraction, WHEEL_STEP_PX } from '../../terminal/view/splitInteraction.ts'
import { FORMATTER_EXTRAS } from '../../terminal/core/formatter.ts'
import { linkFromUri } from '../../terminal/view/linkHit.ts'
import { messageLinkSpans } from '../../terminal/view/messageLinks.ts'
import { markColumn, paneTriggerMarks, viewportTriggerMarks } from '../../terminal/view/triggerMark.ts'
import { clientRowOfMessage, gotoAbsoluteRow } from '../../terminal/view/goto.ts'
import { renderSegmentsToTerminal } from '../../utils/linkRender.js'
import { useMudSocket } from '../../composables/useMudSocket.js'
import {
  activeAreaOffset,
  mergeCoveredMessages,
  messagesInRows,
  rawBytesOf,
  selectedClientRows,
} from '../../terminal/view/copySelection.ts'
import { registerTerminal, unregisterTerminal } from '../../composables/terminalRegistry.js'
import { copyWithFeedback } from '../../composables/copyFeedback.js'
import { useContextMenu, COPY_MENU_ITEMS } from '../../composables/useContextMenu.js'
import { writeClipboard } from '../../utils/clipboard.js'
import { buildTooltipRows, TRIGGER_TIP_HIDE_DELAY_MS } from '../../utils/triggerMarks.js'
import { fetchSessionTriggers } from '../../api/sessions.js'
import Splitter from '../Splitter.vue'
import SelectionOverlay from './SelectionOverlay.vue'
import CopyContextMenu from './CopyContextMenu.vue'
import TriggerTip from './TriggerTip.vue'

const props = defineProps({
  sessionId: { type: String, default: '' },
})

const store = useSessionStore()
const config = useConfigStore()
// 命令型链接点击的上行帧（D7：`mud.session.link.click`）。
const { sendLinkClick } = useMudSocket()

const canvasEl = ref(null)
const hostEl = ref(null)
/** 引擎装配失败时的错误信息（null = 正常）。 */
const mountError = ref(null)
/** 连续滚动模式下视口离开底部时，是否显示底部中央的回底悬浮按钮。 */
const showJumpBottom = ref(false)

/** 本会话的行缓冲（v1 的同一套 store —— 宽度裁决在写入前做，行缓冲仍是原文）。 */
const lines = computed(() => store.eachSession[props.sessionId]?.bufferLines ?? [])

let terminal = null
/**
 * 已经写进引擎的**绝对条数**（从当前缓存代数的起点算起；只写增量）。
 *
 * ⚠️ **必须是绝对序号**，不能是「当前缓存数组里的下标」：缓存满了以后
 * `dropHead()` 从**头部**裁掉最旧的消息 → 数组下标整体前移 → 用下标记账
 * 会指向一个已经写过、甚至越过末尾的位置 → `flush()` 每一次都早退 →
 * **终端在缓存满后永久冻结**（known-defects.md D1）。
 */
let written = 0
let disposed = false
let resizeObserver = null
/** 视口控制器（客户端只发「用户主动滚动」，写入时不干预）。 */
/** @type {import('../../terminal/view/viewport.ts').ViewportController | null} */
let viewport = null
/** 滚轮 → 行数的换算器（口径与 xterm.js 一致）。 */
/** @type {import('../../terminal/view/scroll.ts').WheelScrollReader | null} */
let wheelReader = null
/** 分屏交互（分屏模式下接管滚轮；连续模式完全不拦）。 */
/** @type {import('../../terminal/view/splitInteraction.ts').SplitInteraction | null} */
let splitInteraction = null

/**
 * 上半屏的行来源缓存（分屏期间主区冻结 → 行来源不变 → 不该每帧重建）。
 *
 * @type {import('../../terminal/source/messageSourceCache.ts').MessageSourceCache | null}
 */
let sourceCache = null

/**
 * **复制**用的消息级行来源缓存（覆盖**全部**缓存行，不只是分屏的主区）。
 *
 * ⚠️ 与上半屏的行来源**分开缓存** —— 两者的「条数」不同（主区 vs 全部），
 *   共用一个缓存会互相顶掉 → 每帧重建（就是那个「一行行跳出来」的根因）。
 *
 * @type {import('../../terminal/source/messageSourceCache.ts').MessageSourceCache | null}
 */
let copySourceCache = null

/**
 * **导出层**（宽度裁决第三层）—— 把替身码位还原成原字符。
 *
 * ⚠️ **为什么复制必须还原**：宽度裁决第一层在**写入引擎前**把 A 类字符
 *   （框线 / 块元素）**1:1** 换成「引擎判 2 格」的替身码位 → **引擎网格里存
 *   的是替身** → 引擎 formatter 的纯文本 / VT 输出**也是替身** → 不还原的
 *   话，用户复制出去的是一串替身码位（画面上是框线、复制出去是豆腐块）。
 *
 *   反查表与替换表**同一份数据**（`width/replace.ts` 的 `defaultReplacer`）
 *   → 画出来的字与复制出去的字永远是同一个字符（专文 §7.2.4(5)）。
 */
const exporter = createExporter(defaultReplacer)

/**
 * 待画帧的句柄（null = 没有待画帧）。
 *
 * 绘制走**动画帧**：一帧内到达多少条数据都只画一次（2026-12-23 实测：
 * 「新行密集进来时渲染刷新非常缓慢，能看到一行行跳出来」）。
 */
let frameHandle = null

/**
 * 实测格宽（'M' 的 advance，D-R1）。
 *
 * null = 还没量（字体没就位）→ 退回口径兜底值 0.5em。
 */
const measuredCellWidth = ref(null)

/**
 * 最近一次的几何量（分屏切矩形时要用）。
 *
 * ⚠️ `topOffset` = **余量分摊**的上边界偏移（D-R12）：宿主高 − 网格高 的余量
 *   分摊到上下两端 → 画布整体下移这么多 → 网格居中。
 */
const geometry = ref({ cols: 80, rows: 24, cellWidth: 0, cellHeight: 0, leftOffset: 0, topOffset: 0 })

/** 分屏是否展开（会话级状态机，专文 §4.3）。 */
const splitExpanded = computed(() => {
  const session = store.eachSession[props.sessionId]
  return session?.splitState?.expanded === true
})

/**
 * 分屏**当前是否生效** = 滚动模式是分屏 **且** 状态机已展开。
 *
 * 两个条件缺一不可（专文 §6.1：「同一时刻只有一种模式生效」）：
 * 模式切成连续 → 立刻收起（见下面的 watcher）。
 */
const splitActive = computed(() => config.scrollMode === 'split' && splitExpanded.value)

/**
 * 拖动分隔线中的**本地比例**（null = 用配置值）。
 *
 * 拖动**立即生效**（本地值），松手才落盘 `terminal.split_ratio`（§6.7）。
 */
const localRatio = ref(null)

/** 键盘调比例：本地立即生效；连按合并，防抖后只落盘最终比例。 */
const SPLIT_RATIO_PERSIST_DELAY_MS = 160
let ratioPersistTimer = null
let ratioPersistBusy = false
let ratioPersistQueued = null

/** 上半屏比例（本地值优先，否则用配置）。 */
const splitRatio = computed(() =>
  localRatio.value === null ? config.splitRatio : clampSplitRatioSetting(localRatio.value),
)

/**
 * 分隔线在终端区域里的纵坐标（像素）。
 *
 * 上半屏矩形的高度就是分隔线的位置 —— 两个视口的矩形**紧邻**（专文 §6.7）。
 */
const splitDividerLineY = computed(() => splitGeometry().dividerLineY)

/**
 * 暴露分隔线的位置（宿主坐标系）—— **组件契约**。
 *
 * 用途：让测试能断言「分隔线相对两屏上下对称」而不必去读 DOM 的
 * `parentElement.style.top`（那是**视觉断言** + DOM 层级耦合，见 M7 / S7.1
 * 的出口判据「没有一条断言 DOM 结构」）。
 */
defineExpose({ splitDividerLineY })

/** 正在拖分隔线。 */
const draggingDivider = ref(false)

/** 拖动起始时的比例与累计位移（Splitter 只给「相对上一次的位移」）。 */
const dragOrigin = { ratio: 0, delta: 0 }

/**
 * 等字体**真的就位**（不等就量 → 量到的是系统回退字体 → 格宽全错）。
 *
 * ⚠️ **绝不能抛**：字体只是影响格宽的精度，不该决定终端有没有内容
 * （2026-12-22「完全看不到任何渲染」事故：字体相关的异常中断了整个挂载流程）。
 */
async function ensureFontReady() {
  try {
    // 先触发默认字体三个 face 的动态注册（按当前 backendBase()）——
    // 同步段会把 face add 进 document.fonts，随后 waitForFontReady 才能等到它们。
    void ensureDefaultFontLoaded()
    const family = termFontPrimaryFamily()
    await waitForFontReady(family, termFontSize.value)
  } catch {
    // 量不到就用兜底值
  }
  // 失败 / 超时也允许后续重试（幂等）；字体迟到时由下面的 watcher 重算格宽并重绘。
  try {
    void ensureDefaultFontLoaded()
  } catch {
    // 拉不到就用当前字体兜底（框线退成居中，不影响其它功能）
  }
}

/** 重新量一次格宽（换字体 / 换字号后要重量）。量不到就退回口径兜底值。 */
function remeasureCellWidth() {
  try {
    measuredCellWidth.value = measureCellWidth(termFontStack(), termFontSize.value)
  } catch {
    measuredCellWidth.value = null
  }
}

/**
 * 量字体的**行框高**（D-R4 的格高下限）。
 *
 * ⚠️ **必须实测**：写死 1.25em 会在换字体后失准（行框高随字体变）。
 * ⚠️ 量不到（字体没就位 / 画布不可用）→ 返回 0 → **不设下限**（退回旧口径），
 *   不能因此让整个终端挂掉（字体相关的异常中断过挂载流程）。
 */
function measureLineBoxHeight() {
  try {
    return lineBoxHeightOf(measureFontMetrics(termFontStack(), termFontSize.value))
  } catch {
    return 0
  }
}

/**
 * 设备像素比（与挂载宿主用的是**同一个**值 —— D-R8 的格宽对齐要用它）。
 */
function devicePixelRatio() {
  return (typeof window !== 'undefined' && window.devicePixelRatio) || 1
}

/**
 * 几何口径（D-R1 + 行高/格宽倍数 + **D-R4 的行框下限** + **D-R8 的设备像素对齐**）：
 *   · **格宽 = 'M' 的实测 advance × 格宽倍数**，再**对齐到整数设备像素**
 *     （D-R8：格宽 × dpr 必须是整数 → 列边界不落在分数设备像素上）；
 *   · **格高 = max(字号 × 行高倍数, 字体行框高)**（D-R4：格高必须装得下
 *     字体的行框，否则行内墨迹挤在一起）。
 * 倍数只放大**格子**，不放大字形 —— 放大的是格与格之间的留白。
 */
function cellMetrics() {
  const fontSize = termFontSize.value
  const baseCellWidth = measuredCellWidth.value ?? fontSize * 0.5
  return {
    cellWidth: alignCellWidthToDevicePixels(
      cellWidthFor(baseCellWidth, termCellWidth.value),
      devicePixelRatio(),
    ),
    // ⚠️ **格高也要设备像素对齐**（D20）：行顶 = 行号 × 格高 → 格高 × dpr 不是
    //   整数时，每一行的顶边都落在分数设备像素上 → 画布把这一行摊到两个设备像素
    //   → 横线发虚、上下行边界错开（dpr=1.25 时 18 × 1.25 = 22.5）。
    //   格宽的对齐见 D-R8；格高此前漏了 —— known-defects.md D20 的可证缺口。
    cellHeight: alignCellHeightToDevicePixels(
      cellHeightFor(fontSize, termLineHeight.value, measureLineBoxHeight()),
      devicePixelRatio(),
    ),
  }
}

/** 按容器尺寸算列数 / 行数（扣除四边 padding，顺带记进 geometry，供分屏切矩形用）。 */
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
  const result = {
    cols: fit.cols,
    rows: fit.rows,
    cellWidth,
    cellHeight,
    leftOffset: fit.leftOffset,
    topOffset: fit.topOffset,
  }
  geometry.value = result
  return result
}

/**
 * 分屏的**屏幕布局**：两个视口的矩形 + 各自能显示多少行。
 *
 * 下半屏的行数是**初始锚点**的基准（专文 §4.3）：上半屏的窗口必须结束在
 * 「下半屏顶行之上」→ 两块紧挨着 → 进分屏那一刻没有断层。
 */
function splitGeometry() {
  const { cols, rows, cellWidth, cellHeight, leftOffset, topOffset } = geometry.value
  // ⚠️ **按行切分**（D-R12 / D-R13）：比例的语义是「**行数比例**」→
  //   拖动天然吸附到行边界；**分隔线占一整行** → 上下两块合计少 1 行；
  //   行坐标对齐（每行仍在原来的行坐标处）。
  return splitLayout({
    width: cols * cellWidth,
    cellHeight,
    rows,
    ratio: splitRatio.value,
    topOffset,
    originX: leftOffset,
  })
}

/** 会话级制表位（`terminal.tabstop`，缺省 8）。 */
function sessionTabstop() {
  const value = Number(store.eachSession[props.sessionId]?.tabstop)
  return Number.isFinite(value) && value > 0 ? Math.floor(value) : DEFAULT_TABSTOP
}

/**
 * 取上半屏的消息级行来源（**带缓存**）。
 *
 * 缓存键覆盖「影响结果的一切」：会话 / 主区条数 / 列数 / 制表位 / 美模式 /
 * 已丢弃条数。分屏期间主区冻结 → 键不变 → 零排版开销（每帧重建行来源是
 * 「一行行跳出来」的第二个根因）。
 */
function messageSource() {
  const session = store.eachSession[props.sessionId]
  const mainCount = session?.splitCache?.mainCount ?? 0
  const { cols } = geometry.value
  const tabstop = sessionTabstop()
  const key = [
    props.sessionId,
    mainCount,
    cols,
    tabstop,
    session?.droppedLines ?? 0,
  ].join('|')
  if (!sourceCache) sourceCache = createMessageSourceCache()
  const replace = (text) => defaultReplacer.replaceText(text)
  // 上半屏的链接区间（D35）：从消息级 segments 算字符区间（宽度替换后坐标）。
  // 下半屏的链接由引擎 OSC 8 承载；上半屏不在引擎里 → 必须自己算。
  const links = messageLinkSpans(session?.lineSegments, mainCount, replace)
  return sourceCache.resolve({
    lines: session?.bufferLines ?? [],
    count: mainCount,
    // 宽度裁决第一层先行（1:1 码位替换）→ 排版按**引擎口径**量宽 →
    // 渲染时反查回原字符（与下半屏同一条路径，专文 §7.2.4）
    replace,
    links,
    options: { cols, widthOf: (codepoint) => terminal?.widthOf(codepoint) ?? 1, tabstop },
    key,
  })
}

// ── 触发器标记的悬停提示（D16）──────────────────────────────────────
//
// **为什么要有这一层**：标记本身只是**画布上的一个三角**（渲染层的装饰）→
// 用户看不出「这条消息是被哪个触发器命中的」→ v1 有悬停提示框，v2 没移植。
//
// **数据从哪来**：标记是**渲染时**算出来的（`triggerMarkProvider`）→ 悬停时
// 不必重算，把**最近一帧的标记**留着查（`lastMarks`）。
//
// **内容从哪来**：标记里带着**触发明细**（`RowMark.triggers`：id / 组 / 模式 /
// 通配）→ 直接喂给 `buildTooltipRows`（与 v1 同一份渲染函数）。

/** 最近一帧的标记（悬停命中用）。 */
let lastMarks = []

/**
 * **本帧的上半屏标记**（D18）—— 分屏的历史窗也有触发标记。
 *
 * ⚠️ **为什么单独放一个变量**：上半屏的行来自**消息缓存**（客户端行号空间）
 *   → 它的局部行号与引擎视口的行号**不是一套** → 标记必须分开算、分开标
 *   归属（`viewport: 'top'`）→ 渲染器再按归属分派到各自的视口。
 */
let pendingPaneMarks = []

/** 悬停提示框的状态（`visible=false` = 不显示）。 */
const triggerTip = ref({
  visible: false,
  /** 标记的宿主坐标（提示框贴着它摆）。 */
  anchorX: 0,
  anchorY: 0,
  /** 提示框的每一行（`buildTooltipRows` 的产物）。 */
  rows: [],
})

/** 收起提示框的延时器（null = 没有待收起的）。 */
let triggerTipHideTimer = null

/**
 * 触发器标记的计算器（M5 S5.4）。
 *
 * **链路**：触发器命中是**消息级**的事（后端判定，随 `session_text` 的
 * `triggered` 字段下发）→ 引擎的视口是**行级**的 → 中间要换算
 * 「消息 → 客户端行 → 视口行」（`terminal/view/triggerMark.ts`）。
 *
 * ⚠️ **锚定偏移**用的是「客户端最后一行内容在活动区里的行号」→ 靠**引擎
 *   光标行**推出（与 S5.3 的复制是同一套口径，见 `view/copySelection.ts`）。
 *
 * ⚠️ **光标由宿主在读完行之后回调给这里** → 拿到的是**本帧**的光标，
 *   不是上一帧的（新数据刚到时不会差一行）。
 *
 * ⚠️ **用户上滚时光标不在视口内**（引擎给 `NO_VALUE`）→ 用「活动区末行」
 *   推（光标停在活动区底部）—— 近似口径，标记的行号会有偏差。
 *
 * ⚠️ **开关**（D16）：`config.showTriggerMarks`（后端配置项
 *   `terminal.show_trigger_marks`，**后端默认 false**）→ 关闭时
 *   **不产出标记**。这与 v1 的 `updateTriggerMarks()` 同一口径
 *   （v1 此前就有这个开关，v2 一直没读它 → 开关形同虚设）。
 */
function triggerMarkProvider(cursor) {
  if (!terminal) return []
  // ⚠️ **开关关闭 → 没有标记**（连同悬停提示一起消失）。
  if (!config.showTriggerMarks) {
    lastMarks = []
    return []
  }
  const session = store.eachSession[props.sessionId]
  const sources = session?.lineSources ?? []
  const lines = session?.bufferLines ?? []
  if (!lines.length) {
    lastMarks = []
    return []
  }
  const { cols, rows } = geometry.value
  const lastLine = lines[lines.length - 1] ?? ''
  const endsWithBreak = /\r?\n$/.test(lastLine)
  // 光标不在视口内（用户上滚了）→ 用「活动区末行」推（光标停在活动区底部）。
  const cursorRow = cursor?.y ?? rows - 1
  const contentLastActiveRow = Math.min(cursorRow, rows - 1) - (endsWithBreak ? 1 : 0)
  const engineMarks = viewportTriggerMarks({
    lines,
    triggeredAt: (index) => sources[index]?.triggered ?? [],
    options: {
      cols,
      widthOf: (codepoint) => terminal?.widthOf(codepoint) ?? 1,
      tabstop: sessionTabstop(),
    },
    // 宽度替换与写入引擎同一层（1:1 码位替换）→ 折行位置与引擎一致。
    replace: (text) => defaultReplacer.replaceText(text),
    contentLastActiveRow,
    depth: engineScrollDepth(),
    rows,
    column: markColumn(cols),
  })
  // ⚠️ **最近一帧的标记**（D16 的悬停命中要用）：标记是渲染时的产物 →
  //   悬停时不必重算，直接查这一份。
  // ⚠️ **上半屏的标记**（D18）也在这里合并 → 悬停命中两边的标记。
  const marks = pendingPaneMarks.length ? [...engineMarks, ...pendingPaneMarks] : engineMarks
  lastMarks = marks
  return marks
}

// ── 触发器标记的悬停提示（D16）· 行为 ───────────────────────────────

/**
 * 收起提示框的延时（毫秒）—— 与 v1 一致：指针扫过标记时不至于闪。
 *
 * ⚠️ **两个页面共用一份常量**（`utils/triggerMarks.js`）→ 同一份手感。
 */

/**
 * 悬停令牌 —— 每次开 / 关提示框都 +1。
 *
 * ⚠️ **为什么**：拉「触发器实时状态」是**异步**的 → 用户可能已经移开指针 →
 *   迟到的响应不该把已经收起的提示框又撑出来（v1 的 `hoverToken` 同款）。
 */
let triggerTipToken = 0

/**
 * 指针位置 → 命中的触发器标记（null = 没命中）。
 *
 * **命中口径**：指针落在**标记所在的那一格**（最后一列 + 标记的行）。
 *
 * ⚠️ **两套行号空间**（D18）：上半屏的标记用**局部行号**、下半屏的用
 *   **引擎视口行号** → 两边分别查（`viewport` 标出归属）。
 */
function triggerMarkAt(event) {
  const column = markColumn(geometry.value.cols)
  // 上半屏（分屏的历史窗）：局部格坐标（`topCellAt`）。
  const top = topCellAt(event)
  if (top && top.col === column) {
    const found = lastMarks.find((mark) => mark.viewport === 'top' && mark.row === top.row)
    if (found) return found
  }
  const cell = engineCellAt(event)
  if (!cell || cell.col !== column) return null
  return lastMarks.find((mark) => mark.viewport === undefined && mark.row === cell.row) ?? null
}

/**
 * 标记在**宿主**里的像素位置（null = 算不出来）。
 *
 * ⚠️ 连续模式：画布在宿主里位于 `top: topOffset` → 宿主角 = 格坐标 + topOffset；
 *   分屏：视口矩形带宿主坐标（`splitGeometry()`）→ 直接用。
 */
function triggerMarkPosition(mark) {
  const { cellWidth, cellHeight, rows, leftOffset, topOffset } = geometry.value
  const x = mark.column * cellWidth
  // 上半屏（D18）：局部行号 → 上半屏矩形的顶边往下数。
  if (mark.viewport === 'top') {
    if (!splitActive.value) return null
    const { top } = splitGeometry()
    return { x: top.x + x, y: top.y + mark.row * cellHeight }
  }
  if (!splitActive.value) {
    // 末尾空行被排除时显示窗口上移一格（rowOffset = -1）→ 视觉行 = row − offset
    const offset = terminal?.displayRowOffset?.() ?? 0
    return { x: leftOffset + x, y: topOffset + (mark.row - offset) * cellHeight }
  }
  const { bottom } = splitGeometry()
  // ⚠️ 下半屏的行区间要取**实际渲染**的那份（D23 / D-R11 的末尾空行调整）。
  const rendered = terminal?.viewportRowRange?.('bottom') ?? null
  const start = rendered ? rendered.start : Math.max(0, rows - bottomCapacityOf())
  return { x: bottom.x + x, y: bottom.y + (mark.row - start) * cellHeight }
}

/**
 * 拉一次触发器的**实时状态** → 覆盖提示框里的「组 / 模式」（v1 同款）。
 *
 * ⚠️ 拉不到就**保留快照**（触发时那一刻的组 / 模式）——那是**一定**有的。
 */
async function refreshTriggerTipRows(details) {
  const ids = details.map((item) => item.id).filter((id) => id !== '')
  if (!ids.length) return
  const token = triggerTipToken
  const live = await fetchSessionTriggers(props.sessionId, ids)
  if (!live) return
  // 迟到的响应：提示框已经收起 / 已经指向别的标记 → 丢弃。
  if (token !== triggerTipToken || !triggerTip.value.visible) return
  triggerTip.value = { ...triggerTip.value, rows: buildTooltipRows(details, live) }
}

/** 打开提示框（命中标记时）。 */
function openTriggerTip(mark) {
  const pos = triggerMarkPosition(mark)
  if (!pos) return
  cancelTriggerTipHide()
  triggerTipToken += 1
  const details = mark.triggers ?? []
  triggerTip.value = {
    visible: true,
    anchorX: pos.x,
    anchorY: pos.y,
    rows: buildTooltipRows(details, null),
  }
  void refreshTriggerTipRows(details)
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
    triggerTipToken += 1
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

/**
 * 画一帧：单视口（连续模式）或**双视口**（分屏模式，专文 §5.5）。
 *
 * 上半屏 = 消息缓存的**冻结主区**（消息级行来源 → 引擎形状的格子行）；
 * 下半屏 = 引擎的 ACTIVE 区（永远实时最新）。
 */
function renderFrame() {
  if (!terminal) return
  // 回底悬浮按钮的显隐跟随引擎视口位置（滚动 / 新数据 / 尺寸变化都会走到这里）。
  syncJumpBottom()
  // 选区快照（叠加层的把手要用）—— 只在**触摸叠加层可见时**才读。
  // ⚠️ 桌面端不显示把手 → 不需要快照 → 也不该每帧做一次 WASM 读 + 分配。
  if (touchSelection.value) {
    currentSelection.value = terminal.selection.current()
  }
  if (!splitActive.value) {
    // 回到单视口（连续模式）：上半屏不存在 → 上半屏 / 跨屏选区一并作废。
    const hadCross = crossSelectionState !== null
    topSelectionState = null
    crossSelectionState = null
    crossDragging = false
    selectionDragOrigin = null
    topDragging = false
    topAnchorCell = null
    lastTopRows = []
    lastTopWindow = { start: 0, end: 0 }
    renderedTopKey = ''
    // 连续模式没有上半屏 → 没有上半屏的标记（D18）。
    pendingPaneMarks = []
    terminal.render(triggerMarkProvider)
    return
  }
  const { rows, cols, leftOffset, topOffset } = geometry.value
  const { top, bottom, capacity, bottomCapacity } = splitGeometry()
  // ⚠️ D26：`splitGeometry()` 给出的是**宿主坐标**（含 padding 与 topOffset，供指针 / 选区 /
  //   分隔线 DOM 定位用）；而 canvas 自身以 `left/top` 绝对定位 →
  //   渲染器要的是**画布内坐标**（不含偏移）。不减偏移会让整屏内容双重下移：
  //   分隔线两侧留白不对称 + 下半屏最后一行超出画布高度被裁掉。
  const topInCanvas = { ...top, x: top.x - leftOffset, y: top.y - topOffset }
  const bottomInCanvas = { ...bottom, x: bottom.x - leftOffset, y: bottom.y - topOffset }
  const session = store.eachSession[props.sessionId]
  const state = session?.splitState
  // 方案 A：锚点 = 行锚点（消息下标 + 消息内行偏移）；窗口按物理行切，可切在消息中间
  const anchor = {
    index: state?.anchorIndex ?? -1,
    offset: state?.anchorOffset ?? (state?.anchorIndex !== undefined && state.anchorIndex >= 0 ? 1 : 0),
  }
  const source = messageSource()
  // 上半屏能显示多少行 → 以 seam 行结尾、向前最多取 capacity 行
  const window = source.windowByAnchor(anchor, capacity)
  // 窗口换了内容（锚点平移 / 列数变化 / 裁剪…）→ 旧选区对应的内容已经不在了
  // → 作废（局部行坐标绑的是当前窗口里的内容）。
  const windowKey = topWindowKey(window)
  if (windowKey !== renderedTopKey) {
    const hadCross = crossSelectionState !== null
    topSelectionState = null
    crossSelectionState = null
    if (hadCross) terminal.selection.clear()
    renderedTopKey = windowKey
  }
  const topRowsBase = toEngineRows(
    source.rows().slice(window.start, window.end),
    (codepoint) => terminal.widthOf(codepoint),
  )
  lastTopRows = topRowsBase
  lastTopWindow = { start: window.start, end: window.end }
  // 上半屏选区 → 行内范围（渲染器认 `row.selection` → 画主题高亮色）。
  const topRows = applyPaneSelection(topRowsBase, topSelectionState, cols)
  // 下半屏 = 引擎的 ACTIVE 区：取引擎视口的**最后 N 行** —— 引擎锁底 →
  // 最后 N 行就是最新的那些（专文 §6.2）。
  const engineRows = Math.max(1, rows)
  const bottomStart = Math.max(0, engineRows - bottomCapacity)
  // ⚠️ **上半屏的触发标记**（D18）：上半屏的行是**消息级局部行** → 标记的行号
  //   与引擎那套**不是一回事** → 单独算、单独标归属（`viewport: 'top'`）。
  const sources = session?.lineSources ?? []
  pendingPaneMarks = paneTriggerMarks({
    messages: source.messages(),
    window,
    triggeredAt: (index) => sources[index]?.triggered ?? [],
    column: markColumn(cols),
    viewport: 'top',
  })
  terminal.renderViewports(
    [
      {
        id: 'top',
        rect: topInCanvas,
        rowRange: { start: 0, end: topRows.length },
        rows: topRows,
      },
      // 下半屏没有自带行 → 数据源 = 引擎的行（宿主补）→ 只显示最后 N 行
      { id: 'bottom', rect: bottomInCanvas, rowRange: { start: bottomStart, end: engineRows } },
    ],
    triggerMarkProvider,
  )
}

/** 上半屏窗口的身份键（会话 / 主区 / 布局口径 / 窗口行区间）。 */
function topWindowKey(window) {
  const session = store.eachSession[props.sessionId]
  const mainCount = session?.splitCache?.mainCount ?? 0
  const { cols } = geometry.value
  return [
    props.sessionId,
    mainCount,
    cols,
    sessionTabstop(),
    session?.droppedLines ?? 0,
    window.start,
    window.end,
  ].join('|')
}

/** 清掉上半屏 / 跨屏选区（返回是否确实清过；不碰引擎自身选区）。 */
function clearTopSelection() {
  const had = topSelectionState !== null || crossSelectionState !== null
  topSelectionState = null
  crossSelectionState = null
  crossDragging = false
  return had
}

/** 清掉选区并（若曾跨屏）同时清掉引擎侧下屏选区（窗口/分屏变化时用）。 */
function clearSelectionForViewChange() {
  const hadCross = crossSelectionState !== null
  clearTopSelection()
  selectionDragOrigin = null
  if (hadCross) terminal?.selection.clear()
}

/** 下半屏实际渲染的行区间（与 `engineCellAt` 同一口径：优先实际渲染区间）。 */
function bottomRenderedRange() {
  const rendered = terminal?.viewportRowRange?.('bottom') ?? null
  if (rendered) return rendered
  const { rows } = geometry.value
  const count = bottomCapacityOf()
  const start = Math.max(0, rows - count)
  return { start, end: start + count }
}

/** 下半屏在引擎视口里对应的起始行号（与 `engineCellAt` 同一口径）。 */
function bottomRowStart() {
  return bottomRenderedRange().start
}

/** 下半屏可见行数（优先实际渲染行区间）。 */
function bottomVisibleRows() {
  const range = bottomRenderedRange()
  return Math.max(1, range.end - range.start)
}

/** 指针 → 下半屏可见局部格（`engineCellAt` 的引擎行号减去起始行）；不在下屏返回 null。 */
function bottomLocalCellAt(event) {
  const cell = engineCellAt(event)
  if (!cell) return null
  return { row: cell.row - bottomRowStart(), col: cell.col }
}

/** 把 `crossSelectionState` 同步到上半屏消息行选区 + 下半屏引擎选区。 */
function syncCrossSelection() {
  if (!terminal || !crossSelectionState || !crossSpansPanes(crossSelectionState)) return
  const { cols } = geometry.value
  topSelectionState = topSelectionForCross(
    crossSelectionState,
    lastTopRows.length,
    cols,
  )
  const bottom = bottomSelectionForCross(
    crossSelectionState,
    bottomVisibleRows(),
    cols,
  )
  if (!bottom) return
  const rowStart = bottomRowStart()
  terminal.selection.setRange(
    { col: bottom.start.col, row: rowStart + bottom.start.row },
    { col: bottom.end.col, row: rowStart + bottom.end.row },
  )
}

/**
 * 处理跨分隔符拖动（鼠标/笔）。
 *
 * @returns true = 本次指针移动已被跨屏选区处理（调用方直接返回）；
 *          false = 未跨屏（交给原单屏拖选路径继续处理）
 */
function updateCrossDrag(event) {
  if (!selectionDragOrigin || event.pointerType === 'touch') return false
  if (!topDragging && !terminal?.selection.dragging() && !crossDragging) return false
  const topCell = topCellAt(event)
  const bottomCell = topCell ? null : bottomLocalCellAt(event)
  if (!topCell && !bottomCell) return true // 分隔线带 / 空白：拖动中吞掉，不更新
  const targetPane = topCell ? 'top' : 'bottom'
  if (targetPane === selectionDragOrigin.pane) {
    if (crossSelectionState !== null || crossDragging) {
      const hadCross = crossSelectionState !== null
      crossSelectionState = null
      crossDragging = false
      if (selectionDragOrigin.pane === 'top') {
        topSelectionState = null
        if (hadCross) terminal?.selection.clear()
      } else {
        clearTopSelection()
      }
    }
    return false
  }
  crossDragging = true
  if (selectionDragOrigin.pane === 'top') {
    crossSelectionState = {
      anchor: { pane: 'top', row: selectionDragOrigin.topCell.row, col: selectionDragOrigin.topCell.col },
      focus: { pane: 'bottom', row: bottomCell.row, col: bottomCell.col },
    }
  } else {
    crossSelectionState = {
      anchor: { pane: 'bottom', row: selectionDragOrigin.bottomCell.row, col: selectionDragOrigin.bottomCell.col },
      focus: { pane: 'top', row: topCell.row, col: topCell.col },
    }
  }
  syncCrossSelection()
  scheduleRender()
  return true
}

/**
 * 排一帧（**合并**多次触发）。
 *
 * 一帧内到达多少条新数据都只画一次 —— 密集推送时不再「一行行跳出来」。
 * 写进引擎**不受影响**（数据立即落进引擎，只有「画」被合并）。
 */
function scheduleRender() {
  if (frameHandle !== null) return
  const raf =
    typeof requestAnimationFrame === 'function'
      ? requestAnimationFrame
      : (callback) => setTimeout(() => callback(0), 16)
  frameHandle = raf(() => {
    frameHandle = null
    renderFrame()
  })
}

/** 取消待画帧（组件卸载时用）。 */
function cancelScheduledRender() {
  if (frameHandle === null) return
  if (typeof cancelAnimationFrame === 'function') cancelAnimationFrame(frameHandle)
  frameHandle = null
}

/**
 * 当前缓存代数里**已丢弃**的条数（= 终端里少了多少行）。
 *
 * 缓存头部裁剪时它涨；**整段重建**时归零（重建 = 新的一代，终端被 RIS 复位
 * 后全量重写 → 终端里一条都不少）。两个语义不能混用一个计数器
 * （known-defects.md D1 的两条前置）。
 */
function droppedLineCount() {
  const value = Number(store.eachSession[props.sessionId]?.droppedLines ?? 0)
  return Number.isFinite(value) && value > 0 ? Math.floor(value) : 0
}

/**
 * 一条消息 → 写进引擎的文本（**宽度替换 + 链接包装**）。
 *
 * ⚠️ **有 segments 时以 segments 为准**（协议层：segments 是权威，display 是
 *   派生）→ 链接段包 **OSC 8**（D1：OSC 8 只在前端渲染层用，不进协议）；
 *   没有 segments 时走纯文本路径（零行为变化）。
 *
 * ⚠️ **宽度替换要逐段做** —— 替换是 1:1 的（不改字符数），但 OSC 8 是在段
 *   **外面**包的 → 若先拼好再替换，替身码位会落进 OSC 8 序列里。
 */
function renderMessage(text, segments) {
  const replace = (value) => defaultReplacer.replaceText(value)
  const linked = renderSegmentsToTerminal(segments, replace)
  if (linked !== null) return linked
  return replace(text)
}

/** 把新增的行写进引擎（先过宽度裁决第一层），然后排一帧。 */
function flush() {
  if (!terminal) return
  const current = lines.value
  const dropped = droppedLineCount()
  // 绝对序号 → 当前数组下标（头部裁过 → 下标要往回退）
  const start = written - dropped
  // 记账失配（不该发生）→ 这一轮不写，等重建把游标复位
  if (start < 0) return
  if (current.length <= start) return
  // ⚠️ **逐条渲染**（不是拼成一整块）—— segments 是**逐条消息**的。
  const segmentList = store.eachSession[props.sessionId]?.lineSegments ?? []
  const chunk = current
    .slice(start)
    .map((text, i) => renderMessage(text, segmentList[start + i]))
    .join('')
  // 写回**绝对序号**（不是数组长度）
  written = current.length + dropped
  terminal.writeText(chunk)
  // 客户端**不干预**视口：跟随与否由引擎的 native viewport 决定
  // （专文 §6.1）。这里只是把「新数据到了」这个事件显式化。
  viewport?.notifyData()
  syncJumpBottom()
  scheduleRender()
}

/** 单调时钟的纳秒时间戳（选区的**连击判定**用）。
 *
 * ⚠️ 用 `performance.now()`（毫秒）而不是 `event.timeStamp` ——
 *   后者在部分环境里是 **Unix 纪元毫秒**（≈1.7e12）→ ×1e6 = 1.7e18
 *   → **超出 JS 安全整数**（2^53 ≈ 9e15）→ 纳秒值失真。
 *   `performance.now()` 是「距时间原点的毫秒」→ ×1e6 仍在安全整数内。
 */
function monotonicNowNs() {
  return Math.round((typeof performance !== 'undefined' ? performance.now() : 0) * 1e6)
}

/**
 * 触摸**长按**的阈值（毫秒）—— 超过就选词（`DEEP_PRESS`）。
 *
 * 取 500ms：与双击的连击间隔（`DEFAULT_REPEAT_INTERVAL_NS`）一致，
 * 手指按住的常见时长也在这个量级。
 */
const LONG_PRESS_MS = 500

/**
 * 长按期间允许的**抖动**（像素）—— 手指按住时不可能纹丝不动。
 *
 * 超过这个距离才算「移动」→ 取消长按（那是滚动 / 拖选，不是长按）。
 */
const LONG_PRESS_SLOP_PX = 8

/** 长按计时器（null = 没有待触发的长按）。 */
let longPressTimer = null
/** 长按的起点（宿主坐标）—— 用来判抖动。 */
let longPressOrigin = null
/**
 * 当前触摸手势（null = 无）。触摸与鼠标/触控笔分流：
 *   · 单指竖向拖动 → 滚动（pending → scrolling）；
 *   · 长按不动 → 选词（pending → longpress）；
 *   · 轻点 → 抬手时走点击语义（pending）；
 *   · 横向拖动 → 忽略到抬手（ignored，不滚动也不拖选）。
 */
let touchGesture = null

/** 取消待触发的长按。 */
function cancelLongPress() {
  if (longPressTimer !== null) {
    clearTimeout(longPressTimer)
    longPressTimer = null
  }
  longPressOrigin = null
}

/**
 * 安排一次长按（触摸专用）。
 *
 * @param topCell 分屏上半屏的锚点格（`null` = 下半屏 → 走引擎的 `DEEP_PRESS`）
 */
function startLongPress(clientX, clientY, topCell = null, gesture = null) {
  cancelLongPress()
  longPressOrigin = { x: clientX, y: clientY }
  longPressTimer = setTimeout(() => {
    longPressTimer = null
    longPressOrigin = null
    if (gesture) {
      gesture.longPressed = true
      gesture.mode = 'longpress'
    }
    if (topCell) {
      // 上半屏（消息级行）与引擎选区互斥：选中上半屏前清掉引擎选区。
      clearTopSelection()
      terminal?.selection?.clear?.()
      touchSelection.value = false
      // 分屏上半屏（消息级行）：选词走上半屏选区模型（与双击选词同一套纯函数）
      topSelectionState = wordSelectionAt(lastTopRows, topCell, geometry.value.cols)
      scheduleRender()
      return
    }
    if (!terminal) return
    // 长按 = 选词（引擎的 DEEP_PRESS：按手势锚点所在的词）。
    // 触摸按下时不再立即 PRESS（单指拖动要滚动）→ 这里先建立锚点再选词。
    clearTopSelection()
    if (gesture?.cell) {
      terminal.selection.pointerDown(gesture.cell, monotonicNowNs(), { keepSelection: true })
    }
    terminal.selection.deepPress()
    touchSelection.value = true
    if (terminal.selection.changed()) scheduleRender()
  }, LONG_PRESS_MS)
}

/** 当前指针位置（宿主坐标）—— 放大镜的取景点。 */
const pointerPos = ref(null)

/** 当前选区是否**触摸**产生的（桌面端不显示把手）。 */
const touchSelection = ref(false)

/** 当前选区（叠加层用）—— 每帧同步一次。 */
const currentSelection = ref(null)

// ── 上半屏选区（D22）─────────────────────────────────────────────
//
// 上半屏的行来自消息缓存（不在引擎视口里）→ 引擎选区控制器够不着它 →
// 单独一套「消息行选区」模型（纯函数在 `view/paneSelection.ts`）。
// 坐标 = 上半屏**可见行的局部格子**（行号 0 起 + 列号 0 起）。
// 同一时刻只有一处选区：开始上半屏选择时清掉引擎选区，反之亦然。

/** 当前上半屏选区（null = 没有）。 */
let topSelectionState = null
/** 上半屏拖选是否进行中。 */
let topDragging = false
/** 上半屏拖选的锚点格（按下时的格）。 */
let topAnchorCell = null
/** 跨分隔符选区（null = 当前不是跨屏选区；仅鼠标/笔拖动产生）。 */
let crossSelectionState = null
/** 跨屏拖选是否进行中。 */
let crossDragging = false
/**
 * 本次拖选的起点（桌面鼠标/笔才记录；触摸不参与跨屏选区）。
 * 上屏起点用 `{ pane:'top', topCell }`，下屏起点用 `{ pane:'bottom', bottomCell }`
 * （下屏坐标是下屏可见局部行，不是引擎视口行）。
 */
let selectionDragOrigin = null
/** 最近一次渲染的上半屏行（复制 / 双击选词用）。 */
let lastTopRows = []
/** 最近一次渲染的上半屏窗口在完整客户端缓存里的行区间。 */
let lastTopWindow = { start: 0, end: 0 }
/** 最近一次渲染的上半屏窗口身份键（窗口换内容 → 选区作废）。 */
let renderedTopKey = ''
/** 连击判定（双击选词 / 三击选行）的阈值（纳秒，与引擎的连击阈值一致）。 */
const TOP_CLICK_INTERVAL_NS = 500_000_000
/** 上一次上半屏按下的格与时间（连击计数用）。 */
let lastTopClick = null

/** 叠加层用的网格几何（宿主坐标）。 */
const overlayGeometry = computed(() => ({
  originX: geometry.value.leftOffset,
  originY: geometry.value.topOffset,
  cellWidth: geometry.value.cellWidth,
  cellHeight: geometry.value.cellHeight,
  cols: geometry.value.cols,
  rows: geometry.value.rows,
}))

/**
 * 叠加层用的选区：把引擎**视口行号**换成**显示行号**（连续模式末尾空行隐藏时
 * 显示窗口上移一格 → 显示行 = 视口行 − displayRowOffset）。
 */
const overlaySelection = computed(() => {
  const selection = currentSelection.value
  if (!selection) return null
  const offset = splitActive.value ? 0 : (terminal?.displayRowOffset?.() ?? 0)
  if (!offset) return selection
  return {
    ...selection,
    start: { ...selection.start, row: selection.start.row - offset },
    end: { ...selection.end, row: selection.end.row - offset },
  }
})

/** 正在拖的把手（null = 没在拖）。 */
let handleDrag = null

/**
 * 指针位置 → 引擎的（行, 列）。
 *
 * ⚠️ **用宿主元素的矩形**（不是 canvas 的）：canvas 在宿主里是
 *   `top: topOffset` 绝对定位 → canvas 自身的矩形**已经减掉了** topOffset，
 *   而渲染层画第 i 行用的 y = `topOffset + i × cellHeight`（宿主坐标）→
 *   两边差一个 topOffset。统一用宿主坐标。
 *
 * ⚠️ **分屏模式**：只有**下半屏**是引擎的视口（上半屏是消息级行，没有
 *   引擎选区）→ 落在上半屏 / 分隔线带上的指针不算。
 *
 * ⚠️ **用视口行坐标（`GhosttyPointTag.VIEWPORT`，D19）**：视口上滚后
 *   仍是「当前可见视口的那一行」→ 选区交互层按视口坐标操作引擎，滚动后
 *   照常可选（不再用 `scrollDepth > 0` 拒绝）。
 *
 * @returns 引擎视口的格坐标；没落在网格里返回 `null`
 */
function engineCellAt(event) {
  const host = hostEl.value
  if (!host || !terminal) return null
  const { cellWidth, cellHeight, cols, rows, leftOffset, topOffset } = geometry.value
  if (cellWidth <= 0 || cellHeight <= 0) return null
  const rect = host.getBoundingClientRect()
  const pointX = event.clientX - rect.left
  const pointY = event.clientY - rect.top
  if (splitActive.value) {
    // 分屏：只有**下半屏**是引擎的视口（上半屏是消息级行，走上半屏选区模型）。
    //
    // ⚠️ 行区间必须取宿主**实际渲染**的那份（D23）：末尾只有光标的空行被
    //   排除时（D-R11 / S-B8），下半屏行区间整体上移一行 → 旧公式
    //   `rows − bottomCapacity` 会让指针比画面上看到的行**多 1 行**。
    const { bottom } = splitGeometry()
    const rendered = terminal.viewportRowRange?.('bottom') ?? null
    const bottomRows = rendered ? rendered.end - rendered.start : bottomCapacityOf()
    const rowStart = rendered ? rendered.start : Math.max(0, rows - bottomRows)
    return engineCellAtPoint({
      pointX,
      pointY,
      rect: bottom,
      rowStart,
      rows: bottomRows,
      cellWidth,
      cellHeight,
      cols,
    })
  }
  // 连续模式：整块网格就是引擎视口（画布在宿主里位于 left/top 偏移处）。
  // 末尾空行被排除并补上方 overscan 行时，顶部显示行对应引擎视口 y=-1。
  return engineCellAtPoint({
    pointX,
    pointY,
    rect: { x: leftOffset, y: topOffset, w: cols * cellWidth, h: rows * cellHeight },
    rowStart: terminal?.displayRowOffset?.() ?? 0,
    rows,
    cellWidth,
    cellHeight,
    cols,
  })
}

/** 下半屏的行数（分屏时引擎视口显示的最后 N 行）。 */
function bottomCapacityOf() {
  return splitGeometry().bottomCapacity
}

/**
 * 指针位置 → 上半屏的局部格坐标（D22）。
 *
 * **只在分屏生效且指针落在上半屏矩形内的可见内容行上**才算命中；
 * 连续模式 / 下半屏 / 上半屏内容不足时的空白区 → 返回 `null`。
 *
 * @returns `{ col, row }`（row = 上半屏可见行的局部行号）；没命中返回 `null`
 */
function topCellAt(event) {
  if (!splitActive.value) return null
  const host = hostEl.value
  if (!host || !terminal) return null
  const { cellWidth, cellHeight, cols } = geometry.value
  if (cellWidth <= 0 || cellHeight <= 0) return null
  const { top, capacity } = splitGeometry()
  // 只有实际有内容的上半屏行可选（内容不足一屏时下方是空白）。
  const visibleRows = Math.min(capacity, lastTopRows.length)
  if (visibleRows <= 0) return null
  const rect = host.getBoundingClientRect()
  return cellAtPoint({
    pointX: event.clientX - rect.left,
    pointY: event.clientY - rect.top,
    originX: top.x,
    originY: top.y,
    cellWidth,
    cellHeight,
    cols,
    rows: visibleRows,
  })
}

/** 记一次上半屏按下 → 返回连击次数（1 单击 / 2 双击 / 3 三击，循环）。 */
function nextTopClickCount(cell, timeNs) {
  const same =
    lastTopClick !== null &&
    lastTopClick.row === cell.row &&
    lastTopClick.col === cell.col &&
    timeNs - lastTopClick.timeNs <= TOP_CLICK_INTERVAL_NS
  const count = same ? (lastTopClick.count % 3) + 1 : 1
  lastTopClick = { row: cell.row, col: cell.col, timeNs, count }
  return count
}

/** 上半屏选区的纯文本（还原宽度替换的替身码位 → 原文）。 */
function topSelectionText() {
  if (!topSelectionState || !lastTopRows.length) return ''
  return defaultReplacer.restoreText(paneSelectionText(lastTopRows, topSelectionState))
}

// ── 链接（M5 S5.5）─────────────────────────────────────────────────
//
// **命中检测走引擎**：链接段写进引擎时包了 **OSC 8** → 引擎给那一格记着
// URI → 命中时问引擎要（`hyperlinkUriAt`）。
//
// **两种链接的点击语义**（协议层 `link-protocol.md` §4.1）：
//   · **命令型** → 发 `mud.session.link.click` 上行帧（**不动选区**）；
//   · **URL 型** → 本地开新标签（**不发任何上行帧**）。

/** 指针按下的位置（判「点击 vs 拖动」）。 */
let pointerDownAt = null
/** 按下时命中的链接（点击它 → 激活，且**不动选区**）。 */
let pointerDownLink = null
/** 指针按下后有没有拖动过。 */
let pointerDragged = false

/** 某一格上的链接（`null` = 没有链接）。 */
function linkTargetAt(cell) {
  if (!terminal || !cell) return null
  const uri = terminal.hyperlinkUriAt(cell.col, cell.row)
  return linkFromUri(uri)
}

/**
 * 上半屏某一格上的链接（D35）—— 行来自消息缓存、不在引擎视口里 →
 * 不能问引擎要 URI，改查本帧上半屏行自带的链接列区间（`row.links`）。
 */
function topLinkTargetAt(cell) {
  if (!cell) return null
  const links = lastTopRows[cell.row]?.links
  if (!Array.isArray(links) || links.length === 0) return null
  const link = links.find((item) => cell.col >= item.start && cell.col < item.end)
  return linkFromUri(link?.uri)
}

/** 激活链接。 */
function activateLink(target) {
  if (!target) return
  if (target.kind === 'command') {
    // ⚠️ **独立上行帧**（D7）—— 当前后端行为与 `mud.session.command.send` 一致。
    sendLinkClick(props.sessionId, target.command)
    return
  }
  if (target.kind === 'url') {
    // ⚠️ **只开 http/https**（D10 的前端兜底）—— 后端已滤过一遍，这里再兜一层。
    window.open(target.url, '_blank', 'noopener,noreferrer')
  }
}

/** 是否主指针按键（左键 / 触摸 / 笔尖）——右键要留给 contextmenu，不能提前清选区。 */
function isPrimaryPointerButton(event) {
  return typeof event.button !== 'number' || event.button === 0
}

/**
 * 单指竖向位移（像素）→ 复用滚轮滚动链路。
 *
 * 语义与触摸滚动一致：手指下移（dy > 0）= 内容下拉 = 上翻历史
 * → 合成 `deltaY = -dy`（wheel 口径：负 = 上翻）。
 */
function scrollByTouchDelta(dy) {
  const input = Number(dy) || 0
  if (!input) return false
  return applyWheelScroll(
    {
      deltaY: -input,
      deltaMode: 0,
      shiftKey: false,
      altKey: false,
      ctrlKey: false,
    },
    false,
  )
}

/** 触摸按下：只记录起点，等位移/长按判定（不立刻改选区或滚动）。 */
function onTouchPointerDown(event) {
  const canvas = canvasEl.value
  if (!canvas) return
  // 已有手势进行中（多指触摸的第二根手指）→ 不接管本次手势
  if (touchGesture !== null) return
  cancelLongPress()
  const topCell = topCellAt(event)
  const cell = topCell ? null : engineCellAt(event)
  touchGesture = {
    pointerId: event.pointerId ?? 0,
    startX: event.clientX,
    startY: event.clientY,
    lastY: event.clientY,
    mode: 'pending',
    topCell,
    cell,
    longPressed: false,
  }
  event.preventDefault()
  try {
    canvas.setPointerCapture?.(event.pointerId)
  } catch {
    // 捕获失败（老浏览器 / happy-dom）→ 不影响主流程。
  }
  if (topCell || cell) startLongPress(event.clientX, event.clientY, topCell, touchGesture)
}

/** 触摸移动：超过抖动阈值后做方向锁 —— 竖向进入滚动，横向忽略；长按后不再滚动。 */
function onTouchPointerMove(event) {
  const gesture = touchGesture
  if (!gesture || (event.pointerId ?? 0) !== gesture.pointerId) return
  if (gesture.mode === 'longpress' || gesture.mode === 'ignored') return
  if (gesture.mode === 'pending') {
    const dx = event.clientX - gesture.startX
    const dy = event.clientY - gesture.startY
    if (Math.hypot(dx, dy) <= LONG_PRESS_SLOP_PX) return
    cancelLongPress()
    if (Math.abs(dy) <= Math.abs(dx)) {
      gesture.mode = 'ignored'
      return
    }
    gesture.mode = 'scrolling'
    // 从起点开始算（含阈值内的位移）→ 内容跟手，不跳变
    gesture.lastY = gesture.startY
  }
  if (gesture.mode !== 'scrolling') return
  event.preventDefault()
  const step = event.clientY - gesture.lastY
  gesture.lastY = event.clientY
  if (step) scrollByTouchDelta(step)
}

/** 触摸抬起：滚动/忽略直接收尾；长按保持选区；轻点走点击语义（双击选词等）。 */
function onTouchPointerUp(event) {
  const gesture = touchGesture
  if (!gesture || (event.pointerId ?? 0) !== gesture.pointerId) return
  touchGesture = null
  cancelLongPress()
  pointerPos.value = null
  try {
    canvasEl.value?.releasePointerCapture?.(event.pointerId)
  } catch {
    // 捕获已不存在 / 浏览器不支持：忽略。
  }
  if (event.type === 'pointercancel') return
  if (gesture.mode === 'scrolling' || gesture.mode === 'ignored') return
  if (gesture.mode === 'longpress') {
    // 结束长按手势，选区保留（触摸把手负责继续调整端点）
    if (!gesture.topCell && terminal?.selection?.dragging?.()) {
      const cell = engineCellAt(event) ?? gesture.cell
      terminal.selection.pointerUp(cell)
    }
    scheduleRender()
    return
  }
  // pending：未移动、未满 500ms → 轻点（保持既有点击语义）
  if (gesture.topCell) {
    clearTopSelection()
    terminal?.selection?.clear?.()
    touchSelection.value = false
    const count = nextTopClickCount(gesture.topCell, monotonicNowNs())
    if (count === 2) {
      topSelectionState = wordSelectionAt(lastTopRows, gesture.topCell, geometry.value.cols)
    } else if (count >= 3) {
      topSelectionState = lineSelectionAt(gesture.topCell.row, geometry.value.cols)
    } else {
      topSelectionState = null
    }
    scheduleRender()
    return
  }
  const cell = engineCellAt(event) ?? gesture.cell
  if (!cell) {
    scheduleRender()
    return
  }
  clearTopSelection()
  touchSelection.value = false
  terminal?.selection?.pointerDown?.(cell, monotonicNowNs(), { keepSelection: false })
  terminal?.selection?.pointerUp?.(cell)
  touchSelection.value = Boolean(terminal?.selection?.current?.())
  scheduleRender()
}

/**
 * 指针按下：触摸走单指滚动/长按分支；鼠标与触控笔走拖选（或记下命中的链接）。
 */
function onPointerDown(event) {
  if (!terminal) return
  // 右键（button=2）/ 中键（button=1）不参与拖选：真实浏览器里浏览器会在
  // contextmenu 之前先派发 pointerdown → 若在这里清选区，右键菜单就看不到选区，
  // 只能弹浏览器原生菜单（用户 2026-12-25 反馈的缺陷）。
  if (!isPrimaryPointerButton(event)) return
  if (event.pointerType === 'touch') {
    onTouchPointerDown(event)
    return
  }
  // 分屏上半屏（D22）：消息级行不走引擎选区 → 走独立的「上半屏选区」模型。
  const topCell = topCellAt(event)
  if (topCell) {
    event.preventDefault()
    try {
      canvasEl.value?.setPointerCapture?.(event.pointerId)
    } catch {
      // 捕获失败（老浏览器 / happy-dom）→ 不影响主流程。
    }
    pointerDownAt = { x: event.clientX, y: event.clientY }
    pointerDragged = false
    // 跨屏选区只接桌面鼠标/笔；新按下即放弃旧跨屏选区。
    crossSelectionState = null
    crossDragging = false
    selectionDragOrigin = { pane: 'top', topCell: { row: topCell.row, col: topCell.col } }
    // D35：上半屏的链接命中（消息级行自带的链接列区间）—— 与下半屏
    // `linkTargetAt` 同口径。
    pointerDownLink = topLinkTargetAt(topCell)
    cancelLongPress()
    touchSelection.value = false
    // 同一时刻只有一处选区：开始上半屏选择 → 清掉引擎选区。
    terminal.selection.clear()
    const count = nextTopClickCount(topCell, monotonicNowNs())
    topAnchorCell = topCell
    topDragging = true
    if (count === 2) {
      // 双击选词（点在空白处时没有词可选 → 无选区）
      topSelectionState = wordSelectionAt(lastTopRows, topCell, geometry.value.cols)
    } else if (count >= 3) {
      // 三击选行
      topSelectionState = lineSelectionAt(topCell.row, geometry.value.cols)
    } else if (!pointerDownLink) {
      // 单击：清掉旧的上半屏选区（与引擎的「单击清选区」口径一致）。
      // ⚠️ 点了链接时**不清**（「点击不改变选区」，与下半屏同口径）。
      topSelectionState = null
    }
    scheduleRender()
    return
  }
  const cell = engineCellAt(event)
  if (!cell) return
  // 引擎选区开始 → 清掉上半屏 / 跨屏选区（同一时刻只有一处选区）。
  clearTopSelection()
  crossDragging = false
  selectionDragOrigin = {
    pane: 'bottom',
    bottomCell: { row: cell.row - bottomRowStart(), col: cell.col },
  }
  // 阻止浏览器自己的拖选（会把文本选中、还会抢走焦点）。
  event.preventDefault()
  // 指针移出画布也要继续收到 move → 捕获指针。
  try {
    canvasEl.value?.setPointerCapture?.(event.pointerId)
  } catch {
    // 捕获失败（老浏览器 / happy-dom）→ 不影响主流程。
  }
  pointerDownAt = { x: event.clientX, y: event.clientY }
  pointerDragged = false
  pointerDownLink = linkTargetAt(cell)
  // ⚠️ **点了链接时不清旧选区**（「点击不改变选区」）—— 但**照样建立锚点**
  //   （长按选词 / 拖动选区都要用）。
  terminal.selection.pointerDown(cell, monotonicNowNs(), { keepSelection: pointerDownLink !== null })
  touchSelection.value = false
  scheduleRender()
}

/** 是否还有未收尾的拖选手势（上/下半屏、跨屏、引擎拖选）。 */
function hasActivePointerGesture() {
  return (
    topDragging ||
    crossDragging ||
    selectionDragOrigin !== null ||
    pointerDownAt !== null ||
    Boolean(terminal?.selection?.dragging())
  )
}

/**
 * 兜底中止滞留手势（pointerup 丢失 -> 焦点切到命令行 / 捕获丢失等）。
 *
 * 只结束手势，不扩选、不触发链接激活；已有选区保持不动。
 */
function abortStuckPointerGesture(event = null) {
  cancelLongPress()
  pointerPos.value = null
  const wasDragging = Boolean(terminal?.selection?.dragging())
  topDragging = false
  topAnchorCell = null
  crossDragging = false
  selectionDragOrigin = null
  pointerDownLink = null
  pointerDownAt = null
  pointerDragged = false
  if (event) {
    try {
      canvasEl.value?.releasePointerCapture?.(event.pointerId)
    } catch {
      // 捕获已不存在 / 浏览器不支持：忽略
    }
  }
  if (wasDragging) terminal?.selection?.pointerUp?.(null)
  scheduleRender()
}

/** 指针移动 → 拖选中更新选区；顺带做链接的悬停反馈。 */
function onPointerMove(event) {
  if (event.pointerType === 'touch') {
    onTouchPointerMove(event)
    return
  }
  // ⚠️ 鼠标/笔按下后的移动才有拖选语义；buttons=0 说明按键已松开但 pointerup
  //   丢失（例如焦点切到命令行后画布收不到 up）→ 中止滞留手势，别让之后的
  //   悬停移动把选区从旧锚点一路拉过去。
  if (event.buttons === 0 && hasActivePointerGesture()) {
    abortStuckPointerGesture(event)
    return
  }
  // ⚠️ **抖动判定必须最先做** —— 手指移出网格（滚动）时，后面的「格子在不在
  //   网格里」会提前 return → 长按不会被取消 → 用户明明在滚动，500ms 后却
  //   冒出个选词。
  if (longPressOrigin) {
    const dx = event.clientX - longPressOrigin.x
    const dy = event.clientY - longPressOrigin.y
    if (Math.hypot(dx, dy) > LONG_PRESS_SLOP_PX) cancelLongPress()
  }
  // 指针按下后移动过 → 这次是「拖」不是「点」。
  if (pointerDownAt) {
    const dx = event.clientX - pointerDownAt.x
    const dy = event.clientY - pointerDownAt.y
    if (Math.hypot(dx, dy) > LONG_PRESS_SLOP_PX) pointerDragged = true
  }
  // 跨分隔符拖选（点3）：先于单屏分支处理；命中跨屏时直接返回。
  if (updateCrossDrag(event)) return
  // 分屏上半屏拖选（D22）：拖动到不同格才把「双击词 / 三击行」切换成拖选。
  if (topDragging) {
    const topCell = topCellAt(event)
    if (!topCell) return
    if (
      topAnchorCell &&
      (topCell.row !== topAnchorCell.row || topCell.col !== topAnchorCell.col)
    ) {
      const next = { anchor: topAnchorCell, focus: topCell }
      const prev = topSelectionState
      if (
        !prev ||
        prev.anchor.row !== next.anchor.row ||
        prev.anchor.col !== next.anchor.col ||
        prev.focus.row !== next.focus.row ||
        prev.focus.col !== next.focus.col
      ) {
        topSelectionState = next
        scheduleRender()
      }
    }
    return
  }
  if (terminal?.selection?.dragging()) {
    const cell = engineCellAt(event)
    if (!cell) return
    terminal?.selection?.pointerMove?.(cell)
    // 拖动中指针形态回到默认（别留着上一次悬停留下的 pointer）。
    const dragCanvas = canvasEl.value
    if (dragCanvas) dragCanvas.style.cursor = ''
    // 选区变了才排帧 —— 没变就重画是白烧 CPU（拖动时每次指针移动都会走到这）。
    if (terminal.selection.changed()) scheduleRender()
    return
  }
  // ⚠️ **拖动中不做悬停判定** —— ① 拖选时指针形态该是文本形态，不是 pointer；
  //   ② 悬停判定每次要问引擎一次（两次 WASM 调用）→ 拖动时每次移动都问 = 白烧。
  // 悬停反馈：指针形态（D9 的第二层反馈；下划线是常显的第一层）。
  if (terminal) {
    // D35：上半屏的链接悬停也要判（上半屏行来自消息缓存 → 不能问引擎）。
    const topCell = topCellAt(event)
    const hoverCell = topCell ? null : engineCellAt(event)
    const over = topCell
      ? topLinkTargetAt(topCell)
      : hoverCell
        ? linkTargetAt(hoverCell)
        : null
    const canvas = canvasEl.value
    if (canvas) canvas.style.cursor = over ? 'pointer' : ''
    // ⚠️ **触发器标记的悬停提示**（D16）：指针落在标记所在的那一格 → 出提示框。
    updateTriggerTip(event)
  }
}

/** 指针松开 → 结束拖选；命中链接且没拖动 → 激活链接。 */
function onPointerUp(event) {
  if (event.pointerType === 'touch') {
    onTouchPointerUp(event)
    return
  }
  cancelLongPress()
  pointerPos.value = null
  const origin = selectionDragOrigin
  // 跨屏拖选结束：保留上下两块选区（引擎若从下屏起拖则结束其手势但保留选区）。
  if (
    crossSelectionState !== null &&
    crossSpansPanes(crossSelectionState) &&
    (crossDragging || origin)
  ) {
    if (origin?.pane === 'bottom' && terminal?.selection.dragging()) {
      terminal.selection.pointerUp(null)
    }
    selectionDragOrigin = null
    crossDragging = false
    topDragging = false
    topAnchorCell = null
    pointerDownLink = null
    pointerDownAt = null
    pointerDragged = false
    try {
      canvasEl.value?.releasePointerCapture?.(event.pointerId)
    } catch {
      // 拿不到就算了。
    }
    scheduleRender()
    return
  }
  selectionDragOrigin = null
  crossDragging = false
  // 上半屏手势结束（选区保持；双击 / 三击的选区在按下时就已建立）。
  if (topDragging) {
    topDragging = false
    topAnchorCell = null
    pointerDownAt = null
    // D35：上半屏点击链接（按下命中、且没有拖动）→ 激活链接（与下半屏同口径）。
    if (pointerDownLink && !pointerDragged) {
      const upCell = topCellAt(event)
      const target = (upCell ? topLinkTargetAt(upCell) : null) ?? pointerDownLink
      pointerDownLink = null
      pointerDragged = false
      try {
        canvasEl.value?.releasePointerCapture?.(event.pointerId)
      } catch {
        // 同上：拿不到就算了。
      }
      activateLink(target)
      scheduleRender()
      return
    }
    pointerDownLink = null
    pointerDragged = false
    try {
      canvasEl.value?.releasePointerCapture?.(event.pointerId)
    } catch {
      // 同上：拿不到就算了。
    }
    scheduleRender()
    return
  }
  const cell = engineCellAt(event)
  // ⚠️ **点击链接**：命中了链接、且指针按下后**没有拖动** → 激活链接。
  //   选区**不动**（pointerDown 时用了 `keepSelection`）。
  if (pointerDownLink && !pointerDragged) {
    const target = linkTargetAt(cell) ?? pointerDownLink
    pointerDownLink = null
    pointerDownAt = null
    try {
      canvasEl.value?.releasePointerCapture?.(event.pointerId)
    } catch {
      // 同上：拿不到就算了。
    }
    terminal?.selection?.pointerUp?.(cell)
    activateLink(target)
    scheduleRender()
    return
  }
  pointerDownLink = null
  pointerDownAt = null
  if (!terminal?.selection?.dragging()) return
  try {
    canvasEl.value?.releasePointerCapture?.(event.pointerId)
  } catch {
    // 同上：拿不到就算了。
  }
  terminal?.selection?.pointerUp?.(cell)
  scheduleRender()
}

/**
 * 把手开始拖动（`SelectionOverlay` 发来的）。
 *
 * ⚠️ **拖动期间用 window 监听** —— 指针会移出把手元素本身。
 */
function onHandleDragStart(payload) {
  if (!terminal) return
  handleDrag = { which: payload.which }
  terminal.selection.beginHandleDrag(payload.which)
  if (typeof window !== 'undefined') {
    window.addEventListener('pointermove', onHandleDragMove)
    window.addEventListener('pointerup', onHandleDragEnd)
    window.addEventListener('pointercancel', onHandleDragEnd)
  }
}

/** 把手拖动中 → 调整选区端点。 */
function onHandleDragMove(event) {
  if (!handleDrag || !terminal) return
  // 放大镜要**跟着把手走**（手指同样会挡住把手）。
  const host = hostEl.value
  if (host) {
    const rect = host.getBoundingClientRect()
    pointerPos.value = { x: event.clientX - rect.left, y: event.clientY - rect.top }
  }
  terminal.selection.moveHandle(engineCellAt(event))
  if (terminal.selection.changed()) scheduleRender()
}

/** 把手拖动结束。 */
function onHandleDragEnd() {
  handleDrag = null
  pointerPos.value = null
  terminal?.selection.endHandleDrag()
  if (typeof window !== 'undefined') {
    window.removeEventListener('pointermove', onHandleDragMove)
    window.removeEventListener('pointerup', onHandleDragEnd)
    window.removeEventListener('pointercancel', onHandleDragEnd)
  }
}

// ── 复制（M5 S5.3）─────────────────────────────────────────────────
//
// **三种口径**（各有各的用途，用户裁定「两条都要」）：
//
//   · `copyText` —— **纯文本**：引擎 formatter 的 `FORMAT_PLAIN`
//     → **不含任何 ANSI 序列**（官方口径：Ghostty 自己复制到剪贴板用的就是
//     「纯文本 + `UNWRAP` + `TRIM` 都为 true」）。
//   · `copyANSI` —— **源 raw**：选区覆盖的**整条消息**的服务端原文，
//     **逐字节原样**拼接（与 v1 的行为一致；不依赖 xterm marker）。
//   · `copyVT`   —— **VT 序列**：引擎 formatter 的 `FORMAT_VT`（屏幕重建，
//     带 SGR 样式）。⚠️ **与源 raw 不等** —— 引擎会把样式**规范化**
//     （源 `\e[1;31m` → 输出 `\e[0m\e[1m\e[38;5;1m`，实测）。

/** 引擎当前的选区（活动区坐标）；`null` = 没有选区。 */
function activeSelection() {
  if (!terminal) return null
  return terminal.selection.current()
}

/** 有没有选区（引擎视口选区 **或** 上半屏选区）。 */
function hasSelection() {
  return topSelectionState !== null || activeSelection() !== null
}

/**
 * 复制用的消息级行来源（覆盖**全部**缓存行）。
 *
 * ⚠️ 行布局必须与**写入引擎时**一致（同样的宽度替换 + 同样的列数 + 同样的
 *   宽度裁决）→ 行的对应关系才对得上。
 */
function copyMessageSource() {
  const session = store.eachSession[props.sessionId]
  const lines = session?.bufferLines ?? []
  const { cols } = geometry.value
  const tabstop = sessionTabstop()
  const key = [
    props.sessionId,
    lines.length,
    cols,
    tabstop,
    session?.droppedLines ?? 0,
  ].join('|')
  if (!copySourceCache) copySourceCache = createMessageSourceCache()
  return copySourceCache.resolve({
    lines,
    count: lines.length,
    replace: (text) => defaultReplacer.replaceText(text),
    options: { cols, widthOf: (codepoint) => terminal?.widthOf(codepoint) ?? 1, tabstop },
    key,
  })
}

/** 当前是否处于「跨分隔符选区」。 */
function isCrossSelection() {
  return crossSelectionState !== null && crossSpansPanes(crossSelectionState)
}

/** 引擎选区 → 纯文本（已还原宽度替换的替身码位）。 */
function engineSelectionPlainText(selection) {
  if (!terminal || !selection) return ''
  const raw = terminal.format({
    emit: 'plain',
    selection: { start: selection.start, end: selection.end },
  })
  return raw ? exporter.restoreText(raw) : ''
}

/** 引擎选区 → 客户端行区间（copyANSI 用；公式与既有引擎路径同一口径）。 */
function engineSelectedClientRows(selection, source) {
  if (!terminal || !selection || !source) return null
  const session = store.eachSession[props.sessionId]
  const clientRows = source.rowCount
  const cursor = terminal.engine.readCursor()
  const cursorRow =
    typeof cursor?.y === 'number'
      ? cursor.y
      : (terminal.engine.readActiveCursorRow?.() ?? 0)
  const lines = session?.bufferLines ?? []
  const lastLine = lines[lines.length - 1] ?? ''
  const activeOffset = activeAreaOffset({
    clientRows,
    cursorRow,
    endsWithBreak: /\r?\n$/.test(lastLine),
  })
  const offset = activeOffset - engineScrollDepth()
  return selectedClientRows({ selection, offset, clientRows })
}

/** 复制**纯文本**（引擎 formatter 的 PLAIN 输出；上半屏选区按字符区间取文本）。 */
async function copyText() {
  if (!terminal) return { ok: false, reason: 'no-selection' }
  // 跨屏选区：上屏消息行文本 + 下屏引擎选区文本（换行连接）。
  if (isCrossSelection()) {
    const topText = topSelectionText()
    const bottomText = engineSelectionPlainText(activeSelection())
    const text = joinSelectionText(topText, bottomText)
    if (!text) return { ok: false, reason: 'no-selection' }
    const ok = await writeClipboard(text)
    if (!ok) return { ok: false, reason: 'clipboard' }
    return { ok: true, chars: text.length, text }
  }
  // 分屏上半屏选区（D22）→ 字符级纯文本（不经过引擎 formatter）
  if (topSelectionState !== null) {
    const text = topSelectionText()
    if (!text) return { ok: false, reason: 'no-selection' }
    const ok = await writeClipboard(text)
    if (!ok) return { ok: false, reason: 'clipboard' }
    return { ok: true, chars: text.length, text }
  }
  const selection = activeSelection()
  if (!selection) return { ok: false, reason: 'no-selection' }
  const raw = terminal.format({
    emit: 'plain',
    selection: { start: selection.start, end: selection.end },
  })
  if (!raw) return { ok: false, reason: 'no-selection' }
  // 替身码位 → 原字符（导出层；否则复制出去的是「映射后的 utf 码」）。
  const text = exporter.restoreText(raw)
  const ok = await writeClipboard(text)
  if (!ok) return { ok: false, reason: 'clipboard' }
  return { ok: true, chars: text.length, text }
}

/** 复制**VT 序列**（引擎 formatter 的 VT 输出；屏幕重建）。 */
async function copyVT() {
  if (!terminal) return { ok: false, reason: 'no-selection' }
  // 跨屏选区不支持 VT（上半屏不在引擎里，无法重建完整 VT 序列）。
  if (isCrossSelection()) return { ok: false, reason: 'unsupported-vt' }
  // 上半屏是消息级行（不在引擎里）→ 没有引擎的 VT 重建；有选区但无 VT →
  // 走「没有可复制的 VT 序列」提示口径（不是「没有选区」）。
  if (topSelectionState !== null) return { ok: true, chars: 0, messages: 0, text: '' }
  const selection = activeSelection()
  if (!selection) return { ok: false, reason: 'no-selection' }
  const raw = terminal.format({
    emit: 'vt',
    extras: FORMATTER_EXTRAS.NONE,
    selection: { start: selection.start, end: selection.end },
  })
  if (!raw) return { ok: false, reason: 'no-selection' }
  // 替身码位 → 原字符（导出层；与纯文本口径同源）。
  const text = exporter.restoreText(raw)
  const ok = await writeClipboard(text)
  if (!ok) return { ok: false, reason: 'clipboard' }
  return { ok: true, chars: text.length, text }
}

/**
 * 复制**源 raw**（选区覆盖的整条消息的服务端原文，逐字节原样）。
 *
 * ⚠️ **消息级粒度**：一条消息只要被选区碰到一点，就整条复制（与 v1 一致）。
 */
async function copyANSI() {
  if (!terminal) return { ok: false, reason: 'no-selection' }
  // 跨屏选区：按上屏 + 下屏各自覆盖的消息分别取，再按消息下标去重合并
  // （不把两段之间的分屏断层夹带进来）。
  if (isCrossSelection()) {
    const session = store.eachSession[props.sessionId]
    const sources = session?.lineSources ?? []
    const source = copyMessageSource()
    const groups = []
    if (topSelectionState !== null) {
      const normalized = normalizePaneSelection(topSelectionState)
      const startClient = lastTopWindow.start + normalized.start.row
      const endClient = lastTopWindow.start + normalized.end.row + 1
      groups.push(messagesInRows(source.messages(), startClient, endClient))
    }
    const selection = activeSelection()
    if (selection) {
      const rows = engineSelectedClientRows(selection, source)
      if (rows) groups.push(messagesInRows(source.messages(), rows.start, rows.end))
    }
    const covered = mergeCoveredMessages(groups)
    const text = rawBytesOf(
      covered.map((message) => ({
        ...message,
        raw: sources[message.index]?.raw ?? null,
      })),
    )
    if (!text) return { ok: true, chars: 0, messages: 0, text: '' }
    const ok = await writeClipboard(text)
    if (!ok) return { ok: false, reason: 'clipboard' }
    return { ok: true, chars: text.length, messages: covered.length, text }
  }
  // 分屏上半屏选区（D22）→ 按选区覆盖的**整条消息**取源 raw（与引擎侧同粒度）。
  if (topSelectionState !== null) {
    const session = store.eachSession[props.sessionId]
    const sources = session?.lineSources ?? []
    const source = copyMessageSource()
    const normalized = normalizePaneSelection(topSelectionState)
    // 上半屏局部行 → 客户端行（窗口起点 + 局部行号）
    const startClient = lastTopWindow.start + normalized.start.row
    const endClient = lastTopWindow.start + normalized.end.row + 1
    const covered = messagesInRows(source.messages(), startClient, endClient)
    const text = rawBytesOf(
      covered.map((message) => ({
        ...message,
        raw: sources[message.index]?.raw ?? null,
      })),
    )
    if (!text) return { ok: true, chars: 0, messages: 0, text: '' }
    const ok = await writeClipboard(text)
    if (!ok) return { ok: false, reason: 'clipboard' }
    return { ok: true, chars: text.length, messages: covered.length, text }
  }
  const selection = activeSelection()
  if (!selection) return { ok: false, reason: 'no-selection' }
  const session = store.eachSession[props.sessionId]
  const sources = session?.lineSources ?? []
  const source = copyMessageSource()
  const clientRows = source.rowCount
  // 引擎光标所在的**活动区行** → 推出「客户端最后一行内容」在活动区的位置
  // （末尾有空行时要减一 —— 详见 view/copySelection.ts 的锚定公式）。
  // ⚠️ 上滚时渲染态光标（视口坐标）读不到（`y === null`）→ 改用活动区光标行
  //    读数（与视口无关）；选区 y 是**视口行** → 再减去上滚深度换算成活动区行
  //    （D19：客户端行 = 活动区偏移 + 视口行 − 深度）。
  const cursor = terminal.engine.readCursor()
  const cursorRow =
    typeof cursor?.y === 'number'
      ? cursor.y
      : (terminal.engine.readActiveCursorRow?.() ?? 0)
  const lastLine = (session?.bufferLines ?? [])[(session?.bufferLines?.length ?? 0) - 1] ?? ''
  const activeOffset = activeAreaOffset({
    clientRows,
    cursorRow,
    endsWithBreak: /\r?\n$/.test(lastLine),
  })
  const offset = activeOffset - engineScrollDepth()
  const rows = selectedClientRows({ selection, offset, clientRows })
  if (!rows) return { ok: false, reason: 'no-selection' }
  const covered = messagesInRows(source.messages(), rows.start, rows.end)
  // 源 raw = 服务端原文（`lineSources[i].raw`）。
  // ⚠️ **没有原文的消息要跳过**（如 `session_view` 排版出来的行）—— 与 v1
  //   既有行为一致；全都跳过时结果为空 → 提示「所选内容没有可复制的原始数据」。
  const text = rawBytesOf(
    covered.map((message) => ({
      ...message,
      raw: sources[message.index]?.raw ?? null,
    })),
  )
  // ⚠️ **没有原文**不是「没有选区」→ 返回 chars=0 → 提示语是
  //   「所选内容没有可复制的原始数据」（见 composables/copyFeedback.js）。
  if (!text) return { ok: true, chars: 0, messages: 0, text: '' }
  const ok = await writeClipboard(text)
  if (!ok) return { ok: false, reason: 'clipboard' }
  return { ok: true, chars: text.length, messages: covered.length, text }
}

/**
 * 分屏模式下的整页翻页：按上半屏可见行数 − 1（保留 1 行重叠）把锚点向前/向后跳一页。
 */
function scrollSplitPage(direction) {
  const state = store.eachSession[props.sessionId]?.splitState
  if (!state?.expanded) return
  const source = messageSource()
  const { capacity } = splitGeometry()
  const currentRow = source.rowOfAnchor({
    index: state.anchorIndex,
    offset: state.anchorOffset ?? 1,
  })
  const targetRow = source.pageRow(currentRow, splitPageRows(capacity), direction)
  if (targetRow < 0) return
  let steps = currentRow - targetRow
  // 向下翻页时若已在底部（步长 0）也按一步下翻处理：
  // bottom 策略下「到了底部再下翻一次才取消分屏」。
  if (direction > 0 && steps >= 0) steps = -1
  store.moveSplitAnchor(props.sessionId, steps, {
    geometry: source,
    minRow: splitMinRow(),
    policy: config.splitAnchorPolicy,
  })
  scheduleRender()
}

/**
 * PageUp / PageDown：对当前活动终端执行滚轮滚屏（整页）。
 *
 * · 连续模式 / 未分屏向下：引擎视口整页滚动；
 * · 分屏未展开向上：与滚轮同路径进入分屏；
 * · 分屏已展开：按上半屏可见行数 − 1 一页推进锚点（与滚轮同一状态机/夹取规则，保留 1 行重叠）。
 *
 * @param direction -1 = 向上翻页（PageUp），+1 = 向下翻页（PageDown）
 */
function scrollPage(direction) {
  if (!terminal || !viewport) return false
  const dir = Number(direction) < 0 ? -1 : 1
  const { rows } = geometry.value
  const pageLines = Math.max(1, Math.floor(Number(rows) || 0))
  if (config.scrollMode === 'split') {
    if (splitExpanded.value) {
      scrollSplitPage(dir)
      return true
    }
    if (dir < 0) {
      const handled = splitInteraction?.onWheel({
        deltaY: dir * WHEEL_STEP_PX,
        deltaMode: 0,
      })
      if (handled) {
        scheduleRender()
        return true
      }
    }
  }
  viewport.scrollBy(dir * pageLines)
  syncJumpBottom()
  scheduleRender()
  return true
}

/** PageUp / PageDown 全局按键（只作用于当前活动会话的终端）。 */
function onPageKeydown(event) {
  if (!event || event.defaultPrevented || event.isComposing) return
  if (event.key !== 'PageUp' && event.key !== 'PageDown') return
  if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
  if (props.sessionId !== store.activeSessionId) return
  const target = event.target
  if (target) {
    if (target.isContentEditable) return
    if (typeof target.closest === 'function') {
      if (target.closest('.el-dialog, [role="dialog"]')) return
      // 命令行输入框仍归当前终端：PageUp/PageDown 用于滚终端（不让输入框挪光标）。
      // 其它输入框（搜索 / 下拉选择等）保留浏览器默认行为。
      if (
        target.closest('input, textarea, select') &&
        !target.closest('[data-command-line]')
      ) {
        return
      }
    }
  }
  event.preventDefault()
  scrollPage(event.key === 'PageUp' ? -1 : 1)
}

/** 终端的复制 / 滚动 API（登记到终端注册表，供菜单 / 快捷键取用）。 */
const copyApi = {
  copyText,
  copyANSI,
  copyVT,
  hasSelection,
  scrollPage,
  returnToLatest,
  adjustSplitRatio,
}

// ── 复制的右键菜单（D17）──────────────────────────────────────────
//
// **口径**（与 v1 `XtermView.vue` 的 `onContextMenu` 一致）：
//   · **有选区** → 拦下右键，弹自绘菜单（复制文本 / 复制 ANSI / 复制 VT）；
//   · **没有选区** → **不拦** → 浏览器原生菜单照常（用户要的是「粘贴」等）。
//
// ⚠️ 菜单项走 `copyWithFeedback`（统一的提示口径：四种结果的文案只维护一处）。

/** 右键菜单的开合状态。 */
const { menu: contextMenu, open: openContextMenu, close: closeContextMenu } = useContextMenu()

/** 右键 → 有选区才弹菜单。 */
function onContextMenu(event) {
  if (!hasSelection()) return
  event.preventDefault()
  openContextMenu(event.clientX, event.clientY)
}

/** 菜单项 → 复制（三种口径复用同一套提示）。 */
async function pickCopy(kind) {
  closeContextMenu()
  await copyWithFeedback(kind, copyApi, { sessionId: props.sessionId })
}

/**
 * 跳到某条消息（M5 S5.6-b 的搜索跳转）。
 *
 * **坐标换算**：客户端行 → 引擎**绝对行**（`view/goto.ts`）→ 引擎的原生
 * 绝对行滚动（`GHOSTTY_TERMINAL_SCROLL_VIEWPORT_ROW`，与滚动条的 `offset`
 * 同一行号空间）→ 不用像 delta 那样估算。
 *
 * ⚠️ **必须先刷新光标**：`readCursor()` 读的是**上一次读行时**捕获的那一份
 *   → 刚重建完引擎（换会话）时它是**旧内容**的 → 锚定公式会算错一行。
 *   这里读一次行把光标刷新到当前内容（顺带消费脏标记 → 随后整屏重画）。
 *
 * @param messageIndex 消息在该会话缓存里的下标
 * @returns `{ ok: true, row }` / `{ ok: false, reason }`
 */
function gotoMessage(messageIndex) {
  if (!terminal || !viewport) return { ok: false, reason: 'no-terminal' }
  const source = copyMessageSource()
  const clientRow = clientRowOfMessage(source.messages(), messageIndex)
  if (clientRow < 0) return { ok: false, reason: 'not-found' }
  // 刷新光标快照（读一次行；顺带把脏标记消费掉 → 下面整屏重画）。
  terminal.engine.readRows()
  const cursor = terminal.engine.readCursor()
  const session = store.eachSession[props.sessionId]
  const lines = session?.bufferLines ?? []
  const lastLine = lines[lines.length - 1] ?? ''
  const info = terminal.engine.viewportInfo()
  const row = gotoAbsoluteRow({
    clientRow,
    clientRows: source.rowCount,
    cursorRow: cursor?.y ?? 0,
    endsWithBreak: /\r?\n$/.test(lastLine),
    engineTotal: Number(info?.total) || 0,
    engineRows: terminal.engine.rows,
  })
  viewport.scrollToRow(row)
  syncJumpBottom()
  // ⚠️ **滚完必须重画**：引擎的视口是「状态」，画布是「快照」——
  //   `scrollViewport()` 只改状态，不碰画布（与滚轮同一条纪律）。
  terminal.invalidateAll()
  scheduleRender()
  return { ok: true, row }
}

/**
 * 滚轮 → 引擎的原生视口滚动。
 *
 * 换算口径与 xterm.js 5.5 一致（专文 §10.4 的「与现有行为等价」）；
 * 这里**不写任何 scrollTop** —— 视口位置由引擎管（专文 §2.3 的补丁层已删）。
 *
 * ⚠️ **滚完必须重绘**：引擎的视口是「状态」，画布是「快照」——
 * `scrollViewport()` 只改状态，不碰画布。xterm.js 是自己管重绘的
 * （滚完立刻 requestRender），所以旧前端不干预也正常；自研内核这一环
 * 漏了就表现为「滚轮能翻、内容纹丝不动」（2026-12-22 人工验收事故）。
 */
function onWheel(event) {
  if (!viewport || !wheelReader) return
  applyWheelScroll(event, true)
}

/**
 * 「滚轮等价事件」的统一滚动入口（桌面滚轮 + 触摸单指拖动共用）。
 *
 * @param event 含 deltaY / deltaMode 的事件或合成对象
 * @param preventDefault 是否对原始事件调 preventDefault（触摸合成对象没有该方法）
 * @returns 是否已处理（连续模式有滚动 / 分屏模式被分屏交互接管）
 */
function applyWheelScroll(event, preventDefault) {
  if (!viewport || !wheelReader) return false
  // 分屏模式：滚轮**优先**交给分屏交互（进入分屏 / 推进锚点）——
  // 引擎视口**锁底不动**（下半屏永远实时最新，专文 §6.2 / §6.3）。
  //
  // 「接管」了才 preventDefault；**没接管**（未展开时向下滚 —— 此时已在底部，
  // 本来就没动作）→ 落回下面的引擎原生路径。
  if (config.scrollMode === 'split' && splitInteraction?.onWheel(event)) {
    if (preventDefault) event.preventDefault()
    scheduleRender()
    return true
  }
  // 连续模式：交给引擎的原生视口（客户端不干预，§6.1）
  const lines = wheelReader.linesFor(event)
  if (!lines) return false
  if (preventDefault) event.preventDefault()
  viewport.scrollBy(lines)
  syncJumpBottom()
  // 重绘必须紧跟在滚动**之后**：先画后滚 = 画面停在旧视口。
  scheduleRender()
  return true
}

/**
 * 引擎当前的视口位置 → 用户「上滚了多少行」。
 *
 * 引擎的滚动条状态（`GHOSTTY_TERMINAL_DATA_SCROLLBAR`）：贴底时
 * `offset = total − len` → 深度 0；上滚则 `offset` 更小 → 深度 = 上滚行数。
 *
 * ⚠️ **读不到就按 0 处理**（贴底）：读不到时退回旧口径（锚点按底部算），
 * 不能因此崩掉整个终端。
 */
function engineScrollDepth() {
  try {
    if (!terminal) return 0
    const info = terminal.engine.viewportInfo()
    const total = Number(info?.total)
    const offset = Number(info?.offset)
    const len = Number(info?.len)
    if (!Number.isFinite(total) || !Number.isFinite(offset) || !Number.isFinite(len)) return 0
    return Math.max(0, total - len - offset)
  } catch {
    return 0
  }
}

/**
 * 同步回底悬浮按钮的显隐。
 *
 * 仅连续滚动模式、且引擎视口离开底部（上滚深度 > 0）时显示；
 * 分屏模式下视口由应用层锁底，不显示该按钮。
 */
function syncJumpBottom() {
  showJumpBottom.value = Boolean(
    terminal &&
    props.sessionId &&
    config.scrollMode === 'continuous' &&
    engineScrollDepth() > 0,
  )
}

/**
 * 回到最底部（连续滚动模式）。
 *
 * 供悬浮按钮与 Ctrl+Z 快捷键共用；返回是否真的执行了回底。
 * 已在底部 / 非连续模式时返回 false —— 调用方据此决定要不要吞掉按键。
 */
function returnToLatest() {
  if (!terminal || !viewport) return false
  if (config.scrollMode !== 'continuous') return false
  if (engineScrollDepth() <= 0) return false
  viewport.jumpToBottom()
  terminal.invalidateAll()
  syncJumpBottom()
  scheduleRender()
  return true
}

/**
 * 分裂瞬间的初始锚点：上半屏窗口应当结束的**那条消息**。
 *
 * 口径（known-defects.md D2）：**按用户实际在看的位置定位** —— 读回引擎的
 * 视口位置 → 上滚深度 → 上半屏窗口的末行 = 客户端总行数 − 下半屏容量 − 深度。
 *
 * 这样用户在连续模式里上翻过再进分屏，上半屏显示的**正是他在看的那一段**；
 * 而下半屏照旧是「引擎视口的最后 N 行」（实时最新，专文 §6.2）。
 */
function initialAnchorRow() {
  const session = store.eachSession[props.sessionId]
  const mainCount = session?.splitCache?.mainCount ?? 0
  if (!mainCount) return -1
  const source = messageSource()
  // bottom 策略：首次分屏直接落在缓存底部（seam = 总行数）。
  if (config.splitAnchorPolicy === 'bottom') return source.rowCount > 0 ? source.rowCount : -1
  const { bottomCapacity } = splitGeometry()
  return source.initialRowForViewport(bottomCapacity, engineScrollDepth())
}

/**
 * 分屏上滚下限（A 方案）：顶部回到客户端第 1 行且窗口填满容量时的最小 seam 行。
 * 内容不足一屏时返回总行数（不再位移）。
 */
function splitMinRow() {
  const { capacity } = splitGeometry()
  const min = messageSource().minRowForCapacity(capacity)
  return min >= 0 ? min : 0
}

/**
 * 分隔线开始拖动。
 *
 * `Splitter` 只给「相对上一次的位移」→ 拖动起点自己记（起始比例 + 累计位移）。
 */
function onDividerStart() {
  draggingDivider.value = true
  dragOrigin.ratio = splitRatio.value
  dragOrigin.delta = 0
}

/** 拖动中：比例跟着指针走（**立即生效**，专文 §6.7）。 */
function onDividerDelta(delta) {
  if (!draggingDivider.value) return
  dragOrigin.delta += Number(delta) || 0
  const { rows, cellHeight } = geometry.value
  const height = rows * cellHeight
  if (height <= 0) return
  // 分隔线原本落在「起始比例 × 高度」处 → 指针位移直接换算成比例。
  localRatio.value = clampSplitRatioSetting(
    ratioFromPointer(dragOrigin.ratio * height + dragOrigin.delta, height),
  )
  // ⚠️ **视口矩形变了**（行内容没变，但 y 变了）→ 旧像素的位置全错
  //   → 必须整屏重画（D-R10 ⑥）。漏接 → 上半屏留旧像素（肉眼极难发现）。
  terminal?.invalidateAll()
  scheduleRender()
}

/**
 * 松手：落盘 `terminal.split_ratio`（专文 §6.7）。
 *
 * 落盘的是**钳制后**的值（store 侧的 UI 护栏 [0.05, 0.95]）→ 落盘成功后才
 * 撤掉本地值 → 撤掉后界面读到的就是钳制后的比例，不会出现「松手后又跳回去」。
 */
function onDividerEnd() {
  if (!draggingDivider.value) return
  draggingDivider.value = false
  const ratio = localRatio.value
  if (ratio === null) return
  void Promise.resolve(config.setSplitRatio(ratio)).finally(() => {
    localRatio.value = null
  })
}

/** 还有未落盘的键盘比例调整（外部配置 watcher 不能清掉本地覆盖）。 */
function ratioPersistPending() {
  return ratioPersistTimer !== null || ratioPersistBusy || ratioPersistQueued !== null
}

/** 写盘当前排队的比例（单飞：忙完后若又有连按值就接着写最后一个）。 */
async function flushSplitRatioPersist() {
  if (ratioPersistBusy) return
  if (ratioPersistQueued === null) return
  const ratio = ratioPersistQueued
  ratioPersistQueued = null
  ratioPersistBusy = true
  try {
    await config.setSplitRatio(ratio)
  } catch {
    // 写盘失败：finally 撤掉本地覆盖 → 回到配置值
  } finally {
    ratioPersistBusy = false
    if (ratioPersistQueued !== null) {
      if (ratioPersistTimer !== null) {
        clearTimeout(ratioPersistTimer)
        ratioPersistTimer = null
      }
      void flushSplitRatioPersist()
    } else if (!draggingDivider.value && localRatio.value !== null) {
      localRatio.value = null
    }
  }
}

function scheduleSplitRatioPersist(ratio) {
  ratioPersistQueued = ratio
  if (ratioPersistTimer !== null) clearTimeout(ratioPersistTimer)
  ratioPersistTimer = setTimeout(() => {
    ratioPersistTimer = null
    void flushSplitRatioPersist()
  }, SPLIT_RATIO_PERSIST_DELAY_MS)
}

/**
 * 键盘调整上半屏占比（Shift+↓ 增大 / Shift+↑ 减小）。
 *
 * - 按当前终端实际行数每次 ±1 行（不要求 0.05 步长）；
 * - 只在分屏模式且当前会话分屏展开、非拖动中时生效；
 * - 先改本地比例立即重排，连按合并防抖落盘。
 */
function adjustSplitRatio(direction) {
  if (!terminal || disposed) return false
  if (draggingDivider.value) return false
  if (!splitActive.value) return false
  const dir = Number(direction) > 0 ? 1 : Number(direction) < 0 ? -1 : 0
  if (!dir) return false
  const next = nextSplitRatio(geometry.value?.rows ?? 0, splitRatio.value, dir)
  if (next === null) return false
  localRatio.value = next
  scheduleSplitRatioPersist(next)
  return true
}

/**
 * 重建：全复位引擎并重写全部行。
 *
 * 触发场景：换会话、store 重建缓冲（renderEpoch 变化）、美模式切换
 * （宽度口径变了 → 同样的原文要按新口径重排）。
 * 全复位用 **RIS**（`ESC c`）—— 引擎的官方复位序列（清屏 + 清 scrollback）。
 */
function rebuild() {
  if (!terminal) return
  terminal.writeText('\x1bc')
  // 全量重写 → 写游标回到**当前缓存的起点**（绝对序号 = 已丢弃数）。
  // 用 0 会与「已丢弃数」失配 → 换算出的起点为负 → 之后的新数据全被早退。
  written = droppedLineCount()
  // ⚠️ **重建 = RIS**（引擎复位 + 全部行重写）→ 画布上的像素全部失效
  //   → 必须整屏重画（D-R10 ⑤）。漏接 → 新旧内容叠在一起。
  terminal.invalidateAll()
  flush()
}

onMounted(async () => {
  const canvas = canvasEl.value
  if (!canvas) return
  // ⚠️ 几何量必须声明在 try **之外** —— 下面的 wheelReader / ResizeObserver 也要用。
  //    （try 里用 const 解构 → 块级作用域 → 块外引用会抛 ReferenceError，
  //      且该行在 try/catch 之后 → 异常直接冒泡出 onMounted → flush() 从没执行
  //      → 终端挂上了却**一行内容都没有**。这是挂载流程的硬性结构约束。）
  let cols = 80
  let rows = 24
  let cellWidth = 0
  let cellHeight = 0
  try {
    // ⚠️ 必须等字体就位再量格宽（D-R1）：量到回退字体 → 格宽错 → 列间距全歪。
    //    但等字体**只是**为了量准格宽 —— 绝不能成为挂载的前置条件。
    await ensureFontReady()
    remeasureCellWidth()
    const geometry = fitGeometry()
    cols = geometry.cols
    rows = geometry.rows
    cellWidth = geometry.cellWidth
    cellHeight = geometry.cellHeight
    // 把实际列数同步给 store：`session_view`（#help / #var 等）按本地列数排版；
    // 若该会话已有 rawEvents，会立即重排（终端挂上后由 flush / renderKey 写入）。
    store.setTerminalCols(props.sessionId, cols)
    terminal = await mountTerminal(canvas, {
      cols,
      rows,
      cellWidth,
      cellHeight,
      fontFamily: termFontStack(),
      fontSize: termFontSize.value,
      // scrollback 必须与「每会话消息缓存上限」同源（后端 terminal.buffer_lines）：
      // 固定值会让连续模式的上翻深度对不上（见 pymud/docs/design/terminal/terminal-split.md §6.8）。
      // 设备像素比：canvas 内部分辨率 = CSS 尺寸 × dpr（D-R1，杜绝拉伸）
      dpr: devicePixelRatio(),
      scrollbackLines: store.bufferLimit,
      // 主题：形状与 xterm.js 的 ITheme 一致 → resolveTheme() 的产物直接可用。
      // 渲染层据此取 16 色板 + 前景 / 背景（P1 的修复入口）。
      theme: config.terminalTheme,
      // 终端内是否画光标（terminal.show_cursor，默认 false）：本项目的终端是
      // **只读显示面** → 不画光标是设计决定（D-R11 / §12.5）。
      // 「画光标」的绘制分支在渲染层里（TODO，S-B9）。
      showCursor: config.showCursor,
      // 闪烁（SGR 5/6）的视觉形态（M5 S5.1；缺省前景/背景互换）。
      blinkMode: config.blinkMode,
      // 粗体 / 斜体显示形态（terminal.bold_mode / terminal.italic_mode）。
      boldMode: config.boldMode,
      italicMode: config.italicMode,
    })
  } catch (error) {
    // 任何一步失败（WASM 加载 / 引擎装配 / 字体相关）→ **明确报错**，不静默降级
    // （仓库根 AGENTS.md）。失败也不能让整页崩掉：终端区显示错误，其余界面照常。
    mountError.value = error instanceof Error ? error.message : String(error)
    return
  }
  if (disposed) {
    terminal.dispose()
    terminal = null
    return
  }
  // 视口：客户端只发「用户主动滚动」，写入时**不干预**
  viewport = createViewportController(terminal.engine)
  wheelReader = createWheelScrollReader({ rowHeight: cellHeight, rows })
  // 分屏交互：分屏模式下接管滚轮（进入分屏 / 推进锚点）；连续模式**完全不拦**
  // （专文 §6.3：连续模式行为零变化）。
  splitInteraction = createSplitInteraction({
    engine: terminal.engine,
    state: () => {
      const expanded = splitExpanded.value
      return {
        splitMode: config.scrollMode === 'split',
        expanded,
        // 未展开时才需要初始 seam 行 → 已展开时不算。
        initialAnchor: expanded ? -1 : initialAnchorRow(),
      }
    },
    moveAnchor: (steps) => {
      const source = messageSource()
      store.moveSplitAnchor(props.sessionId, steps, {
        geometry: source,
        minRow: splitMinRow(),
        policy: config.splitAnchorPolicy,
      })
    },
    enterSplit: (initialRow) => {
      // seam 行 → (消息下标, 消息内行偏移) 锚点
      const source = messageSource()
      store.enterSplitMode(props.sessionId, source.anchorAtRow(initialRow))
    },
  })
  hostEl.value?.addEventListener('wheel', onWheel, { passive: false })
  // 拖选（M5 S5.2）：指针事件挂在 **canvas** 上（不是宿主）→ 只有落在
  // 终端画布里的指针才参与选区。
  canvas.addEventListener('pointerdown', onPointerDown)
  canvas.addEventListener('pointermove', onPointerMove)
  // pointerup 同时在 canvas 与 window 监听：
  //   - canvas：保持画布自身直接收尾（含未挂到文档的测试环境 / 捕获事件）；
  //   - window：指针捕获丢失 / 释放落在画布外 / 焦点切到命令行导致画布收不到
  //     pointerup 时兜底收尾，否则 dragging 会永久为 true，之后的悬停移动就
  //     从旧锚点一路扩选。onPointerUp 幂等，冒泡到 window 时第二次调用直接返回。
  canvas.addEventListener('pointerup', onPointerUp)
  canvas.addEventListener('pointercancel', onPointerUp)
  window.addEventListener('pointerup', onPointerUp)
  window.addEventListener('pointercancel', onPointerUp)
  // ⚠️ **指针离开画布** → 收起触发器提示框（D16）。
  canvas.addEventListener('pointerleave', scheduleHideTriggerTip)
  // 尺寸变化 → 改列数 / 行数（引擎会重排，历史按 renderEpoch 处理）
  if (typeof ResizeObserver !== 'undefined' && hostEl.value) {
    resizeObserver = new ResizeObserver(() => {
      if (!terminal) return
      const next = fitGeometry()
      terminal.resize({
        cols: next.cols,
        rows: next.rows,
        cellWidth: next.cellWidth,
        cellHeight: next.cellHeight,
      })
      store.setTerminalCols(props.sessionId, next.cols)
      wheelReader = createWheelScrollReader({ rowHeight: next.cellHeight, rows: next.rows })
      syncJumpBottom()
      scheduleRender()
    })
    resizeObserver.observe(hostEl.value)
  }
  flush()
  syncJumpBottom()
  // 复制 API 登记到**终端注册表**（菜单 / 快捷键按 sid 取用）。
  registerTerminal(props.sessionId, copyApi)
  window.addEventListener('keydown', onPageKeydown)
})

// 换会话（分栏切标签）→ 复制 API 要跟着换登记。
watch(
  () => props.sessionId,
  (next, previous) => {
    if (previous) unregisterTerminal(previous, copyApi)
    if (next) {
      registerTerminal(next, copyApi)
      // 新会话按当前终端列数重排并重绘（尺寸可能与该会话上次不同）。
      store.setTerminalCols(next, geometry.value.cols)
    }
    showJumpBottom.value = false
  },
)

// 渲染状态的变化键：会话 / 行数 / 重建纪元 / 已丢弃行数 / 缓冲版本。
// ⚠️ 不能直接 watch `lines`（数组）：行缓冲是**原始数组**（markRaw，不参与
// Vue 深度代理），原地 push / splice 不会触发普通 watcher → 由 `bufferRevision`
// 显式驱动（追加 / 裁剪 / 重建 / 清空都会递增）。
const renderKey = computed(() => {
  const session = store.eachSession[props.sessionId]
  return [
    props.sessionId,
    session?.bufferLines?.length ?? 0,
    session?.renderEpoch ?? 0,
    session?.droppedLines ?? 0,
    session?.bufferRevision ?? 0,
    // 制表位改了 → 上半屏的排版（制表符展开）要重来
    session?.tabstop ?? 0,
  ].join('|')
})

watch(renderKey, (key, oldKey) => {
  if (!oldKey) {
    flush()
    return
  }
  const [sessionId, , epoch] = key.split('|')
  const [oldSessionId, , oldEpoch] = oldKey.split('|')
  if (sessionId !== oldSessionId || epoch !== oldEpoch) {
    rebuild()
    return
  }
  flush()
})

// 待跳转请求（搜索面板点的命中）→ 跳过去。
//
// ⚠️ **只认自己会话的请求**：搜索是跨会话的，别人的请求不由本终端消费。
//   用 `seq` 判重：同一条消息连跳两次也要能各跳一次。
let consumedGotoSeq = 0
watch(
  () => store.eachSession[props.sessionId]?.pendingGoto?.seq ?? 0,
  (seq) => {
    if (!seq || seq === consumedGotoSeq) return
    consumedGotoSeq = seq
    const pending = store.takeGoto(props.sessionId)
    if (!pending) return
    gotoMessage(pending.messageIndex)
  },
)

// 换字号 / 换字体 → 格宽变了 → 列行数跟着变 → 必须**重排**（不是只重画）。
watch(
  [() => termFontSize.value, () => termFont.value],
  async () => {
    await ensureFontReady()
    remeasureCellWidth()
    // 字体 / 字号变了 → 渲染器的「当前字体」角色与基线都要跟着换
    terminal?.setFont(termFontStack(), termFontSize.value)
    relayout()
  },
)

// 改行高 / 格宽倍数 → 格子尺寸变了 → 同样要**重排**（列行数会跟着变）。
// 不必重新量字体（字号没变），也不必换渲染器的字体角色 —— 只改格子。
watch(
  [() => termLineHeight.value, () => termCellWidth.value],
  () => {
    relayout()
  },
)

// padding 变了（配置页 / 重新加载配置）→ 可用尺寸与网格原点变了 → 重排。
watch(
  () => {
    const p = config.terminalPadding
    return `${p.left},${p.right},${p.top},${p.bottom}`
  },
  () => {
    if (terminal) relayout()
  },
)

// 闪烁的**视觉形态**变了（配置项 `terminal.blink_mode`）→ 画布上已有的闪烁段
// 要按新形态重画 → 渲染器置全量失效 → 下一帧整屏重画。
watch(
  () => config.blinkMode,
  (mode) => {
    terminal?.setBlinkMode(mode)
    scheduleRender()
  },
)

// 粗体 / 斜体显示形态变了（terminal.bold_mode / terminal.italic_mode）→ 整屏重画。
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

// **触发标记开关**变了（配置项 `terminal.show_trigger_marks`）→ 标记的
// 有无变了 → 重画；关闭时把提示框一并收起来（D16）。
//
// ⚠️ 后端默认 **false**（v1 也按它控制标记的绘制）→ 关闭时**整块标记都不画**。
watch(
  () => config.showTriggerMarks,
  (enabled) => {
    if (!enabled) {
      cancelTriggerTipHide()
      triggerTipToken += 1
      triggerTip.value = { ...triggerTip.value, visible: false, rows: [] }
    }
    scheduleRender()
  },
)

// 默认字体（PymudMono SC）迟到就位 / 切换后端后重载完成：
// 字形度量缓存作废 → **重算格宽** → 重新布局（可能改列数/行数）→ 整屏重绘。
//
// 不重算/重绘的话：首帧按「回退字体」量的格宽会一直保留，框线/横线保持断续虚线。
watch(wideFallbackReady, (ready) => {
  if (!ready) return
  clearGlyphMeasureCache()
  remeasureCellWidth()
  if (!terminal) return
  terminal.setFont(termFontStack(), termFontSize.value)
  relayout()
  scheduleRender()
})

/** 几何变了（换字号 / 换字体 / 改 padding）→ 改尺寸 + 重写全部内容。 */
function relayout() {
  if (!terminal) return
  const next = fitGeometry()
  terminal.resize({
    cols: next.cols,
    rows: next.rows,
    cellWidth: next.cellWidth,
    cellHeight: next.cellHeight,
  })
  // 列数变了且 store 已完成 session_view 重排 → 由 renderEpoch 的 watcher 走 rebuild；
  // 否则（仅格宽 / 格高变化，或没有可重排的原始事件）在这里直接重建。
  const storeRebuilt = store.setTerminalCols(props.sessionId, next.cols)
  wheelReader = createWheelScrollReader({ rowHeight: next.cellHeight, rows: next.rows })
  if (!storeRebuilt) rebuild()
  syncJumpBottom()
}

// 主题切换 → 只改颜色，不改布局（P1）。
//
// ⚠️ 必须盯**内容签名**而不是对象本身：`config.terminalTheme` 是 getter，
// 每次求值都返回**新对象** → 盯对象会每次配置重载都触发。
watch(
  () => themeSignature(config.terminalTheme),
  () => {
    if (!terminal) return
    terminal.setTheme(config.terminalTheme)
    scheduleRender()
  },
)

/**
 * 分屏状态的渲染键：展开与否 / 锚点 / 两段缓存的主区边界。
 *
 * 这三样变了 → 上半屏要重画（锚点动了 → 窗口平移；主区边界变了 → 内容换了）。
 * 盯**键**而不是对象（store 是 JS，盯对象每次求值都会触发）。
 */
const splitKey = computed(() => {
  const session = store.eachSession[props.sessionId]
  return [
    session?.splitState?.expanded === true ? 1 : 0,
    session?.splitState?.anchorIndex ?? -1,
    session?.splitState?.anchorOffset ?? -1,
    session?.splitCache?.mainCount ?? 0,
  ].join('|')
})

watch(splitKey, () => {
  scheduleRender()
})

/**
 * 分屏**锚点平移** → 上半屏的**行区间**变了（整块换内容）→ 整屏重画（D-R10 ⑦）。
 *
 * ⚠️ 只盯**锚点**（不盯整个 `splitKey`）：`mainCount` 变只是**内容追加**
 *   （上半屏多了一行 → 走脏行增量路径即可），不该每次都整屏重画。
 */
watch(
  () => {
    const state = store.eachSession[props.sessionId]?.splitState
    return `${state?.anchorIndex ?? -1}|${state?.anchorOffset ?? -1}`
  },
  () => {
    // 窗口内容变了 → 上半屏选区（含跨屏选区）作废（局部行坐标绑的是旧窗口内容）。
    clearSelectionForViewChange()
    terminal?.invalidateAll()
  },
)

// 分屏收起（菜单「取消分屏」/ Ctrl+Z / 滚回初始锚点合并）→ 清掉滚轮累计余量：
// 余量是「上次上滚攒到一半的那点像素」→ 留着它，再次上滚会**多滚一条**
// （用户看到的「重新上滚不是从 1 行开始」）。
watch(splitExpanded, (expanded) => {
  if (!expanded) {
    clearSelectionForViewChange()
    splitInteraction?.reset()
  }
})

// 分屏锚点策略变化 → 当前分屏收起（下次分屏按新策略决定起始/合并语义）。
watch(
  () => config.splitAnchorPolicy,
  (policy, previous) => {
    if (policy === previous) return
    if (splitExpanded.value) store.collapseSplit(props.sessionId)
  },
)

// 滚动模式从分屏切回连续 → 分屏**立刻收起**（解冻缓存）。
//
// 不收的话：主区一直冻着 → 新消息全堆进增量区 → 主区再也不接收新条目，
// 而且界面上还留着上下两块（专文 §6.1：同一时刻只有一种模式生效）。
watch(
  () => config.scrollMode,
  (mode) => {
    // 滚动模式切换会影响「回底按钮」是否允许显示。
    syncJumpBottom()
    if (mode === 'split') return
    if (!splitExpanded.value) return
    store.collapseSplit(props.sessionId)
  },
)

// 比例被**别处**改了（配置重载 / 另一窗口改了同一份配置）→ 撤掉本地覆盖。
// 拖动过程中不改（本地值就是当前拖动的结果）。
watch(
  () => config.splitRatio,
  () => {
    if (draggingDivider.value || ratioPersistPending()) return
    localRatio.value = null
  },
)

// 上半屏有效比例变化（Shift+↑/↓ 快捷键调比例 / 外部配置更新 / 本地覆盖回退）→
// 视口矩形与分隔线位置都变了：旧像素位置全错 → 必须整屏重画（D-R10 ⑥）。
// 否则分隔线 DOM 先动、画布内容还是旧布局，会出现分隔线压在文字上的错位，
// 直到下一条新数据到来才顺带刷新。
watch(
  splitRatio,
  (next, previous) => {
    if (next === previous || !terminal) return
    terminal.invalidateAll()
    scheduleRender()
  },
)

onUnmounted(() => {
  disposed = true
  cancelLongPress()
  touchGesture = null
  // 待画帧没跑就撤掉（否则卸载后还在画 → 往已释放的画布上写）
  cancelScheduledRender()
  // 键盘调整的待落盘比例：清掉防抖计时并补写最后一个值（不等卸载后的回调）
  if (ratioPersistTimer !== null) {
    clearTimeout(ratioPersistTimer)
    ratioPersistTimer = null
  }
  if (ratioPersistQueued !== null) {
    const ratio = ratioPersistQueued
    ratioPersistQueued = null
    void Promise.resolve(config.setSplitRatio(ratio)).catch(() => {})
  }
  resizeObserver?.disconnect()
  resizeObserver = null
  hostEl.value?.removeEventListener('wheel', onWheel)
  canvasEl.value?.removeEventListener('pointerdown', onPointerDown)
  canvasEl.value?.removeEventListener('pointermove', onPointerMove)
  canvasEl.value?.removeEventListener('pointerup', onPointerUp)
  canvasEl.value?.removeEventListener('pointercancel', onPointerUp)
  window.removeEventListener('pointerup', onPointerUp)
  window.removeEventListener('pointercancel', onPointerUp)
  canvasEl.value?.removeEventListener('pointerleave', scheduleHideTriggerTip)
  window.removeEventListener('keydown', onPageKeydown)
  // 注销复制 API（菜单 / 快捷键按 sid 取用；不注销会拿到已死的终端）。
  unregisterTerminal(props.sessionId, copyApi)
  terminal?.dispose()
  terminal = null
  viewport = null
  wheelReader = null
  splitInteraction = null
})
</script>

<template>
  <div
    ref="hostEl"
    class="relative h-full w-full overflow-hidden bg-[var(--pymud-window-bg,transparent)]"
    data-test="terminal-host"
  >
    <!--
      画布**绝对定位**：纵向位置 = 余量分摊的偏移（D-R12）→ 网格在宿主里居中；
      横向仍靠左（余量留在右边，不影响网格的对齐口径）。
    -->
    <canvas
      ref="canvasEl"
      class="absolute block touch-none select-none"
      data-test="terminal-canvas"
      :style="{ left: `${geometry.leftOffset}px`, top: `${geometry.topOffset}px` }"
      @contextmenu="onContextMenu"
    />
    <!--
      分隔线：复用 `Splitter.vue`（专文 §6.7「复用 components/Splitter.vue」），
      叠在 canvas 上 —— 画布本身把上下两块都画了，分隔线只是交界处那条 1px 线
      + 一个可拖动的抓手。
    -->
    <div
      v-if="splitActive"
      class="absolute z-10"
      :style="{
        top: `${Math.max(0, splitDividerLineY - 2)}px`,
        left: `${geometry.leftOffset}px`,
        width: `${geometry.cols * geometry.cellWidth}px`,
      }"
    >
      <Splitter
        orientation="h"
        data-test="split-divider"
        line-color="var(--pymud-window-line)"
        @start="onDividerStart"
        @delta="onDividerDelta"
        @end="onDividerEnd"
      />
    </div>
    <!--
      触摸选区的叠加层（M5 S5.2-d）：拖拽把手 + 放大镜。
      ⚠️ **只在触摸产生的选区上显示把手** —— 桌面端的鼠标拖选不需要把手，
      而且把手会挡住鼠标事件 → 影响拖选。
    -->
    <SelectionOverlay
      v-if="touchSelection"
      :selection="overlaySelection"
      :geometry="overlayGeometry"
      :pointer="pointerPos"
      :source-canvas="canvasEl"
      :dpr="devicePixelRatio()"
      @handle-drag="onHandleDragStart"
    />
    <!--
      触发器标记的**悬停提示框**（D16）。

      ⚠️ **D31**：提示框已抽成**共用组件**（`components/terminal/TriggerTip.vue`）
      —— 实时终端与回放页用**同一份** → 格式与内容结构上一致（回放页之前是
      另一套 tailwind 版式）；摆位也归组件管（贴在标记左边、靠边向内收）。

      样式用全局的 `.trigger-tip*`（`src/style.css`）→ 与 v1 的提示框同一份
      外观；**版式按 D30 重做过**（更宽、字段更少、「模式 / 通配」用等宽字体）。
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
    <!--
      复制的**右键菜单**（D17）—— 有选区时才弹（无选区保留浏览器原生菜单）。
    -->
    <CopyContextMenu
      v-if="contextMenu.open"
      :x="contextMenu.x"
      :y="contextMenu.y"
      :items="COPY_MENU_ITEMS"
      @pick="pickCopy"
    />
    <!--
      连续滚动模式的回底悬浮按钮（v1 复刻）：视口离开底部时出现在底部中央，
      单击直接回底，到底后自动隐藏。
    -->
    <button
      v-if="showJumpBottom"
      type="button"
      data-testid="scroll-to-bottom"
      aria-label="滚动到底部"
      title="滚动到底部"
      class="absolute bottom-3 left-1/2 z-20 flex h-7 w-7 -translate-x-1/2 cursor-pointer items-center justify-center rounded-full border border-[var(--pymud-ui-border)] bg-[var(--pymud-ui-surface-2)] pymud-ui-text-sm text-[var(--pymud-ui-fg)] shadow-lg hover:bg-[var(--pymud-ui-surface-2)]"
      @click="returnToLatest"
    >▼</button>
    <p
      v-if="mountError"
      class="absolute inset-0 flex items-center justify-center p-4 text-center pymud-ui-text text-[var(--pymud-ui-fg,#d4d4d4)]"
      data-test="terminal-error"
    >
      终端内核加载失败：{{ mountError }}
    </p>
  </div>
</template>
