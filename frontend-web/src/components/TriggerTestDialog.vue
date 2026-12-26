<script setup>
// 触发器测试浮窗：会话菜单「触发器测试」打开。
//
// **非模态**：容器 fixed 且只占右侧一块（452px），pointer-events-none，窗体本身 auto ——
// 终端左侧区域仍然可见、可点、可输入（不能用 LoginDialog 那种铺满视口的遮罩）。
//
// **两种模式**（顶部两枚页签）：
//   - 命中测试：把文本发给后端跑真实触发器，结果经 WebSocket session_view 推回终端。
//   - 匹配测试：用户自己写正则，后端判这个正则能不能命中手头的文本、捕获到了什么。
//     **只测正则，不碰触发器** —— 从正则到触发器由用户自己完成。
//     判定必须走后端（Python re）：前端 JS 的 RegExp 与 Python re 硬性不兼容
//     （(?P<name>...) 命名组与 (?i)/(?s)/(?m) 内联标志在 JS 里直接抛语法错误）。
//
// **不自动关窗**：点「测试」只发请求，浮窗保留 —— 用户要反复调测试对象，
// 每次重新打开还得重填内容太浪费。结果照旧由后端经 WebSocket 的 session_view
// 推回来，在终端里渲染；浮窗这边只看请求成功与否。
//
// **预填 / 跟随替换**：打开时用「最近一次复制的内容」预填输入框；
// 窗口开着期间再复制一次，输入框内容自动替换成新的复制内容。
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { regexTest, triggerSessionTest } from '../api/sessions.js'
import { useClipboardStore } from '../stores/clipboard.js'
import { usePanelsStore } from '../stores/panels.js'
import TriggerTestPreview from './terminal/TriggerTestPreview.vue'
import { decodeEscapeSequences } from '../utils/escapeSequences.js'
import {
  ensureDefaultFontLoaded,
  ensureTermFontLoaded,
  termFont,
  termFontPrimaryFamily,
  termFontSize,
  termFontStack,
  wideFallbackReady,
} from '../termFont.js'
import {
  alignCellWidthToDevicePixels,
  cellWidthFor,
  measureCellWidth,
} from '../terminal/view/canvas2d/geometry.ts'
import { waitForFontReady } from '../terminal/view/fontReady.ts'
import {
  clampPosition,
  dockGeometry,
  resolveDropPosition,
  standardTerminalDialogWidth,
  MIN_DOCK_WIDTH,
} from '../utils/dockLayout.js'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  sessionName: { type: String, default: '' },
})
const emit = defineEmits(['update:modelValue'])

const text = ref('')
// 输入框允许写 \x1b / \e / \033 / \u001b / \n / \t 等转义写法；预览与测试都用解码后的文本。
// 关闭时按字面输入原样发送（粘贴进来的真实 ANSI 原始字节不受影响）。
const parseEscapes = ref(true)
const decodedText = computed(() =>
  parseEscapes.value ? decodeEscapeSequences(text.value) : String(text.value ?? ''),
)
// 常用 ANSI 片段（解析开启时插入可读转义写法，关闭时插入真实控制序列）。
const ANSI_SNIPPETS = [
  { key: 'esc', label: 'ESC', notation: '\\x1b' },
  { key: 'reset', label: '重置', notation: '\\x1b[0m' },
  { key: 'red', label: '红', notation: '\\x1b[31m' },
  { key: 'green', label: '绿', notation: '\\x1b[32m' },
  { key: 'yellow', label: '黄', notation: '\\x1b[33m' },
  { key: 'blue', label: '蓝', notation: '\\x1b[34m' },
  { key: 'bold', label: '粗体', notation: '\\x1b[1m' },
  { key: 'underline', label: '下划线', notation: '\\x1b[4m' },
  { key: 'blink', label: '闪烁', notation: '\\x1b[5m' },
]
const mode = ref('show')
// 页签：hit = 命中测试（跑真实触发器），match = 匹配测试（只测正则）
const tab = ref('hit')
// 匹配测试的输入与结果
const pattern = ref('')
const ignoreCase = ref(false)
const result = ref(null)
const submitting = ref(false)
const clipboard = useClipboardStore()
const panels = usePanelsStore()
const textRef = ref(null)

// 停靠几何：浮窗要让开右侧系统信息面板，右缘贴在 xterm 区右缘。
// 面板宽度/折叠状态、视口宽度任一变化都要跟着动 —— 面板是能被拖的。
//
// 默认宽度按**标准 80 列终端宽度**展开（复制来的 80 列文本不折行）；
// 格宽与预览同源（实测 'M' advance × 格宽倍数，并对齐设备像素）。
// 字体晚就位 / 换字体 / 换字号后重算。
const viewportWidth = ref(typeof window === 'undefined' ? 0 : window.innerWidth)
const onResize = () => {
  viewportWidth.value = window.innerWidth
}

const fontEpoch = ref(0)
let dialogDisposed = false

function measuredDialogCellWidth() {
  const fontSize = Number(termFontSize.value) || 14
  let base = fontSize * 0.5
  try {
    const measured = measureCellWidth(termFontStack(termFont.value), fontSize)
    if (Number.isFinite(measured) && measured > 0) base = measured
  } catch {
    // 量不到（无 canvas 环境）→ 退回 0.5em 口径
  }
  const dpr = (typeof window !== 'undefined' && window.devicePixelRatio) || 1
  return alignCellWidthToDevicePixels(cellWidthFor(base, 1), dpr)
}

const standardDialogWidth = computed(() => {
  // fontEpoch 只用于字体就位后触发重算（格宽会随实际字体变化）。
  void fontEpoch.value
  return standardTerminalDialogWidth(measuredDialogCellWidth())
})

async function syncDialogFontMetrics() {
  // 先按当前 backendBase() 触发默认字体三个 face 的动态注册，再等它们就位。
  void ensureDefaultFontLoaded()
  try {
    if (termFont.value) await ensureTermFontLoaded(termFont.value)
    await waitForFontReady(termFontPrimaryFamily(), Number(termFontSize.value) || 14)
  } catch {
    // 字体加载失败沿用兜底格宽，不阻塞窗口
  }
  if (!dialogDisposed) fontEpoch.value += 1
}

onMounted(() => {
  window.addEventListener('resize', onResize)
  void syncDialogFontMetrics()
})
onBeforeUnmount(() => {
  dialogDisposed = true
  window.removeEventListener('resize', onResize)
})
watch([termFont, termFontSize], () => {
  void syncDialogFontMetrics()
})
// 默认字体迟到就位 / 切换后端后重载完成 → 按新格宽重算 80 列默认宽度。
watch(wideFallbackReady, (ready) => {
  if (ready && !dialogDisposed) fontEpoch.value += 1
})

const dock = computed(() =>
  dockGeometry({
    viewportWidth: viewportWidth.value,
    sidebarWidth: panels.width,
    sidebarCollapsed: panels.collapsed,
    preferredWidth: standardDialogWidth.value,
  }),
)

// ---------------------------------------------------------------------------
// 拖动（方案 B）：拖动跟手，松手时靠近右缘就吸附回去，否则停在拖出来的位置。
//
// 横向与纵向是**两件独立的事**，分开存：
//   hAnchor = 'dock' → 横向用 right 锚定在 xterm 区右缘（跟着右侧面板宽度走）
//   hAnchor = 'free' → 横向用 left 绝对坐标（用户拖到了别处）
//   vTop = null      → 纵向上下居中（初次显示；用 top:50% + translateY(-50%)，
//                      这样不必知道浮窗多高，也就不会压住顶部 overview）
//   vTop = number    → 纵向绝对坐标（用户拖出来的位置，**吸附时也要保留**）
//
// 吸附只改 hAnchor，vTop 一律不动 —— 否则松手贴边后纵向会跳回初始位置。
// ---------------------------------------------------------------------------
const hAnchor = ref('dock')
const vTop = ref(null)
// 横向自由位置（hAnchor === 'free' 时生效）。跟纵向一样独立存，吸附时不动纵向。
const freeLeft = ref(0)
const dragging = ref(false)
// 拖动起点：鼠标位置与浮窗位置的差，mousemove 时用鼠标位置减去这个差。
let grabOffset = { x: 0, y: 0 }

const panelRef = ref(null)

function panelSize() {
  const el = panelRef.value
  return {
    width: el?.offsetWidth || dialogWidth.value,
    height: el?.offsetHeight || 0,
  }
}

/** 浮窗当前的绝对位置（视口坐标）。纵向居中时要从实际 rect 反推。 */
function currentBox() {
  const size = panelSize()
  const rect = panelRef.value?.getBoundingClientRect()
  if (rect) {
    return { left: rect.left, top: rect.top, width: size.width, height: size.height }
  }
  // 拿不到 rect（还没渲染）时的兜底：横向贴右缘，纵向按视口居中。
  return {
    left: window.innerWidth - dock.value.right - size.width,
    top: (window.innerHeight - size.height) / 2,
    width: size.width,
    height: size.height,
  }
}

function onDragStart(event) {
  // 只认左键：右键要留给浏览器/系统菜单。
  if (event.button !== 0) return
  const box = currentBox()
  grabOffset = { x: event.clientX - box.left, y: event.clientY - box.top }
  dragging.value = true
  // 一开始拖就切成绝对坐标：纵向居中是 top:50%，得落到具体像素才能跟手。
  hAnchor.value = 'free'
  vTop.value = box.top
  freeLeft.value = box.left
  event.preventDefault()
  window.addEventListener('mousemove', onDragMove)
  window.addEventListener('mouseup', onDragEnd)
}

function onDragMove(event) {
  if (!dragging.value) return
  const size = panelSize()
  const pos = clampPosition({
    left: event.clientX - grabOffset.x,
    top: event.clientY - grabOffset.y,
    width: size.width,
    height: size.height,
    viewportWidth: viewportWidth.value,
    viewportHeight: window.innerHeight,
  })
  vTop.value = pos.top
  hAnchor.value = 'free'
  freeLeft.value = pos.left
}

function onDragEnd() {
  if (!dragging.value) return
  dragging.value = false
  window.removeEventListener('mousemove', onDragMove)
  window.removeEventListener('mouseup', onDragEnd)

  const size = panelSize()
  const dropped = resolveDropPosition({
    left: freeLeft.value,
    top: vTop.value,
    width: size.width,
    height: size.height,
    viewportWidth: viewportWidth.value,
    viewportHeight: window.innerHeight,
    dockRight: dock.value.right,
  })

  // 吸附只切横向锚点；纵向保留用户拖出来的位置，不能跳回初始位置。
  hAnchor.value = dropped.snapped ? 'dock' : 'free'
  vTop.value = dropped.top
  if (!dropped.snapped) freeLeft.value = dropped.left
}

// 卸载时必须摘掉全局监听，否则组件没了 mousemove 还在跑。
onBeforeUnmount(() => {
  window.removeEventListener('mousemove', onDragMove)
  window.removeEventListener('mouseup', onDragEnd)
  window.removeEventListener('mousemove', onResizeMove)
  window.removeEventListener('mouseup', onResizeEnd)
})

// ---------------------------------------------------------------------------
// 宽度拖动（用户主动拉宽）：把手在浮窗**左下角**，向左拖动 → 变宽，**右缘不动**。
//
// 宽度来源的优先级：
//   userWidth = null → 没拖过，跟 dock.width 走（默认按 80 列标准终端宽度展开；
//                     右侧面板变化 / 字体字号变化会跟着重算）
//   userWidth = 数字 → 用户拖出来的宽度，优先于 dock.width；
//                     右侧面板变宽时只在新上限之外才夹住，其余保持用户宽度。
// 上限是 xterm 区宽度（dock.maxWidth，不能盖满终端），下限是 MIN_DOCK_WIDTH(320)。
// 双击把手 → userWidth = null，回到默认（80 列）宽度。
//
// 纵向完全不动：vTop 保持原值（居中态继续居中），与「吸附只切横向」一致。
// ---------------------------------------------------------------------------
const userWidth = ref(null)
const resizing = ref(false)
// 拖动起点：起始宽度、鼠标起点 x、**固定的右缘**（视口坐标）。
let resizeState = { width: 0, clientX: 0, rightEdge: 0 }

/** 浮窗实际宽度：用户拖出来的优先，否则默认（80 列 / 可用宽度）。 */
const dialogWidth = computed(() => userWidth.value ?? dock.value.width)

defineExpose({
  /** 供全局快捷键（⌘/Ctrl+/）聚焦「测试内容」输入框。 */
  focusText() {
    textRef.value?.focus()
  },
  dialogWidth,
})

/** 宽度夹取：下限 320，上限是 xterm 区宽度。 */
function clampWidth(w) {
  return Math.min(dock.value.maxWidth, Math.max(MIN_DOCK_WIDTH, w))
}

function onResizeStart(event) {
  // 只认左键：右键要留给浏览器/系统菜单。
  if (event.button !== 0) return
  const width = dialogWidth.value
  // 右缘（视口坐标）：吸附态贴在 xterm 区右缘，自由态是 left + width。
  const rightEdge =
    hAnchor.value === 'dock' ? viewportWidth.value - dock.value.right : freeLeft.value + width
  resizeState = { width, clientX: event.clientX, rightEdge }
  resizing.value = true
  event.preventDefault()
  window.addEventListener('mousemove', onResizeMove)
  window.addEventListener('mouseup', onResizeEnd)
}

function onResizeMove(event) {
  if (!resizing.value) return
  // 把手在左下角：鼠标往左（clientX 变小）→ 变宽。
  const next = clampWidth(resizeState.width + (resizeState.clientX - event.clientX))
  userWidth.value = next
  // 自由态要同步挪左缘，右缘才不动（吸附态 right 不变，右缘自然不动）。
  if (hAnchor.value === 'free') freeLeft.value = resizeState.rightEdge - next
}

function stopResize() {
  resizing.value = false
  window.removeEventListener('mousemove', onResizeMove)
  window.removeEventListener('mouseup', onResizeEnd)
}

function onResizeEnd() {
  if (!resizing.value) return
  stopResize()
  if (hAnchor.value !== 'free') return
  // 拖宽后左缘可能被拖出视口 → 夹回视口内，并按既有规则重新判一次吸附。
  // 纵向一律不动（vTop 保持原值，居中态继续居中）。
  const dropped = resolveDropPosition({
    left: freeLeft.value,
    top: vTop.value ?? 0,
    width: dialogWidth.value,
    height: panelSize().height,
    viewportWidth: viewportWidth.value,
    viewportHeight: window.innerHeight,
    dockRight: dock.value.right,
  })
  hAnchor.value = dropped.snapped ? 'dock' : 'free'
  if (!dropped.snapped) freeLeft.value = dropped.left
}

/** 双击把手：丢掉用户宽度，回到自适应。 */
function onResetWidth() {
  stopResize()
  userWidth.value = null
}

// 右侧面板变宽/折叠、视口变化：用户宽度优先保持，只在超过新的上限时才夹住。
watch(
  () => [dock.value.right, viewportWidth.value],
  () => {
    if (userWidth.value === null) return
    const max = dock.value.maxWidth
    if (userWidth.value <= max) return
    if (hAnchor.value === 'free') {
      // 夹宽度时保持右缘不动（自由态的 left 要跟着挪）
      const rightEdge = freeLeft.value + userWidth.value
      userWidth.value = max
      freeLeft.value = rightEdge - max
    } else {
      userWidth.value = max
    }
  },
)

// 三个模式互斥；说明文案与后端 trigger_test 的三种语义一一对应。
const MODES = [
  { key: 'show', desc: '只匹配不响应。安全预览命中情况，不执行任何触发器回调。' },
  { key: 'test', desc: '匹配到的触发器都会真正执行回调，未使能的也不例外。' },
  { key: 'echo', desc: '把内容当作服务器数据注入会话，触发器按正常流程响应。' },
]

// 两枚页签：命中测试跑真实触发器，匹配测试只测正则（不碰触发器）。
const TABS = [
  { key: 'hit', label: '命中测试' },
  { key: 'match', label: '匹配测试' },
]

/**
 * ESC（\x1b）显形为 ␛（U+241B）。
 * 匹配模式不做 ANSI 预览，结果区是用户**唯一**能看到捕获内容的地方 ——
 * 颜色码（\x1b[33m）里的 ESC 不显形的话，用户根本看不出捕获到了什么。
 */
function renderEsc(value) {
  if (value == null) return ''
  return value.split('\x1b').join('␛')
}

/** 结果区每一行：标签（整个匹配 / 组 N / 组 N (name)）+ 捕获内容。 */
const resultRows = computed(() => {
  const r = result.value
  if (!r || !r.matched) return []
  const groups = Array.isArray(r.groups) ? r.groups : []
  return groups.map((g) => ({
    index: g.index,
    label: g.index === 0 ? '整个匹配' : g.name ? `组 ${g.index} (${g.name})` : `组 ${g.index}`,
    // 未参与匹配的组：后端给 null —— 显示「—」
    text: g.text == null ? '—' : g.text === '' ? '（空串）' : renderEsc(g.text),
  }))
})

/**
 * 终端预览用自研 Canvas2D 引擎渲染（TriggerTestPreview）；
 * 这里只判断（解析转义后的）输入里是否有 ANSI 序列，用于显示右上角提示。
 */
const containsAnsi = computed(() => /\x1b\[/.test(decodedText.value))

function close() {
  emit('update:modelValue', false)
}

/** 用最近一次复制的内容填充输入框（只在从关闭变打开时做一次）。 */
function prefill() {
  const copied = clipboard.lastCopied
  if (copied) text.value = copied
}

watch(
  () => props.modelValue,
  (open, wasOpen) => {
    if (open && !wasOpen) prefill()
  },
  { immediate: true },
)

// 窗口开着时，新的复制内容自动替换输入框内容。
watch(
  () => clipboard.lastCopied,
  (copied) => {
    if (!props.modelValue || !copied) return
    text.value = copied
  },
)

/** 匹配测试是**单行**测试：回车不产生换行（多行由用户自行逐行测）。 */
function onTextKeydown(event) {
  if (tab.value !== 'match') return
  if (event.key !== 'Enter') return
  event.preventDefault()
}

/** 粘贴时把换行换成空格 —— 保持单行语义。 */
function onTextPaste(event) {
  if (tab.value !== 'match') return
  const pasted = event.clipboardData?.getData('text') ?? ''
  if (!pasted) return
  event.preventDefault()
  const el = event.target
  const startPos = el.selectionStart ?? text.value.length
  const endPos = el.selectionEnd ?? startPos
  text.value = text.value.slice(0, startPos) + pasted.replace(/\r\n|\r|\n/g, ' ') + text.value.slice(endPos)
}

/** 在输入框光标处插入 ANSI 片段（按当前解析开关选择可读写法或真实控制序列）。 */
function insertSnippet(snippet) {
  const payload = parseEscapes.value ? snippet.notation : decodeEscapeSequences(snippet.notation)
  const el = textRef.value
  const focused = !!el && typeof document !== 'undefined' && document.activeElement === el
  const start = focused && Number.isFinite(el.selectionStart) ? el.selectionStart : text.value.length
  const end = focused && Number.isFinite(el.selectionEnd) ? el.selectionEnd : start
  text.value = text.value.slice(0, start) + payload + text.value.slice(end)
  nextTick(() => {
    const target = textRef.value
    if (!target) return
    const caret = start + payload.length
    target.focus()
    target.setSelectionRange(caret, caret)
  })
}

/** 命中测试：发给后端跑真实触发器，结果由 WS 推回终端。 */
async function submitHit() {
  if (submitting.value) return
  submitting.value = true
  try {
    // 发送解析后的文本：ANSI 控制字节原样保留（不剥不删）。
    await triggerSessionTest(props.sessionName, mode.value, decodedText.value)
    ElMessage.success(`已提交测试（${mode.value}）· 结果将推送到终端`)
  } catch (err) {
    ElMessage.error(err?.message || '触发器测试失败')
  } finally {
    submitting.value = false
  }
}

/** 匹配测试：只判正则本身能不能命中，同步返回，结果就地显示。 */
async function submitMatch() {
  if (submitting.value) return
  submitting.value = true
  try {
    result.value = await regexTest(pattern.value, decodedText.value, ignoreCase.value)
  } catch (err) {
    result.value = null
    ElMessage.error(err?.message || '正则匹配失败')
  } finally {
    submitting.value = false
  }
}

function submit() {
  return tab.value === 'match' ? submitMatch() : submitHit()
}
</script>

<template>
  <div
    v-if="modelValue"
    data-testid="trigger-test-dialog"
    class="pointer-events-none fixed z-40 max-h-[calc(100vh-9rem)] overflow-hidden"
    :style="{
      // 横向：吸附态用 right 锚定在 xterm 区右缘（跟着右侧面板宽度走），
      // 自由态用 left 绝对坐标。
      ...(hAnchor === 'dock' ? { right: `${dock.right}px` } : { left: `${freeLeft}px` }),
      // 纵向：没拖过时上下居中（top:50% + translateY(-50%)，不必知道浮窗多高，
      // 也就不会压住顶部 overview）；拖过之后固定在用户拖出来的位置。
      // 注意 transform 只在居中态给 —— 拖到像素坐标后必须撤掉，
      // 否则 translateY(-50%) 会把浮窗额外上移半个高度。
      ...(vTop === null
        ? { top: '50%', transform: 'translateY(-50%)' }
        : { top: `${vTop}px`, transform: 'none' }),
      width: `${dialogWidth}px`,
      // 浮窗底色跟随终端主题（半透明 + 背景模糊，保留浮窗手感）：
      // color-mix 让「主题背景」与原来的固定深色半透明底等价，
      // 换成浅色主题时浮窗不会变成一块黑补丁。
      background: 'color-mix(in srgb, var(--pymud-window-bg) 90%, transparent)',
      backdropFilter: 'blur(7px)',
    }"
    @keydown.esc="close"
  >
    <div
      ref="panelRef"
      data-testid="trigger-test-panel"
      class="pointer-events-auto flex max-h-[calc(100vh-9rem)] flex-col overflow-hidden border border-[var(--pymud-ui-border)] shadow-xl"
      style="border-radius: 6px"
    >
      <!-- 头部 + 内容：视口不够高时这一段滚动，底部按钮栏始终留在原位 -->
      <div data-testid="trigger-test-scroll" class="min-h-0 flex-1 overflow-y-auto">
        <!-- 头部：标题 + 会话名 + 关闭（头部同时是拖动把手） -->
        <div
          data-testid="trigger-test-drag-handle"
          class="flex cursor-move items-start justify-between px-3 pb-2 pt-2.5 select-none"
          @mousedown="onDragStart"
        >
          <div class="flex items-baseline gap-2">
            <span class="pymud-ui-text text-[var(--pymud-ui-fg)]">触发器测试</span>
            <span class="pymud-ui-text-xs text-[var(--pymud-ui-dim)]">{{ sessionName }}</span>
          </div>
          <button
            type="button"
            data-testid="trigger-test-close"
            class="px-1 pymud-ui-text leading-none text-[var(--pymud-ui-dim)] hover:text-[var(--pymud-ui-fg)]"
            title="关闭"
            @click="close"
          >
            ✕
          </button>
        </div>

        <!-- 页签：命中测试（跑真实触发器）/ 匹配测试（只测正则，不碰触发器） -->
        <div data-testid="trigger-test-tabs" class="flex gap-1 border-b border-[var(--pymud-ui-border)] px-3">
          <button
            v-for="t in TABS"
            :key="t.key"
            type="button"
            :data-testid="`trigger-test-tab-${t.key}`"
            class="px-2 py-1 pymud-ui-text-sm"
            :class="
              tab === t.key
                ? 'border-b-2 border-[var(--pymud-ui-accent)] text-[var(--pymud-ui-fg)]'
                : 'text-[var(--pymud-ui-dim)] hover:text-[var(--pymud-ui-fg)]'
            "
            @click="tab = t.key"
          >
            {{ t.label }}
          </button>
        </div>

      <div class="px-3">
        <!-- 测试内容 -->
        <div class="mb-1 flex items-baseline justify-between">
          <label class="pymud-ui-text-sm text-[var(--pymud-ui-fg)]" for="trigger-test-text">测试内容</label>
          <span class="pymud-ui-text-xs text-[var(--pymud-ui-dim)]">
            {{ tab === 'match' ? '单行测试，多行请逐行测试' : '可粘贴 ANSI 序列；支持 \\x1b 等转义写法' }}
          </span>
        </div>
        <textarea
          id="trigger-test-text"
          ref="textRef"
          v-model="text"
          data-testid="trigger-test-text"
          class="block h-[118px] w-full resize-y border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] p-2 pymud-ui-text-sm text-[var(--pymud-ui-fg)] focus:border-[var(--pymud-ui-accent)] focus:outline-none"
          placeholder="粘贴要测试的文本，或输入 \x1b[31m 等转义写法"
          @keydown="onTextKeydown"
          @paste="onTextPaste"
        ></textarea>
        <!-- 转义解析开关 + 常用 ANSI 片段快捷插入 -->
        <div class="mt-1 flex flex-wrap items-center gap-1">
          <label class="mr-1 flex cursor-pointer items-center gap-1 pymud-ui-text-xs text-[var(--pymud-ui-dim)]">
            <input
              v-model="parseEscapes"
              type="checkbox"
              data-testid="trigger-test-parse-escapes"
              class="accent-[var(--pymud-ui-accent)]"
            />
            解析转义（\x1b 等）
          </label>
          <span class="pymud-ui-text-2xs text-[var(--pymud-ui-dim-2)]">插入：</span>
          <button
            v-for="snippet in ANSI_SNIPPETS"
            :key="snippet.key"
            type="button"
            :data-testid="`trigger-test-snippet-${snippet.key}`"
            :title="`插入 ${snippet.notation}`"
            class="border border-[var(--pymud-ui-border)] px-1.5 py-0.5 pymud-ui-text-2xs leading-none text-[var(--pymud-ui-fg)] hover:bg-[var(--pymud-window-hover)]"
            @mousedown.prevent
            @click="insertSnippet(snippet)"
          >
            {{ snippet.label }}
          </button>
        </div>

        <!-- ===================== 命中测试 ===================== -->
        <template v-if="tab === 'hit'">
          <!--
            终端预览：改用自研终端引擎（libghostty-vt + Canvas2D），
            与主终端同口径解析 ANSI、宽度裁决、主题、字体与闪烁。
          -->
          <div
            data-testid="trigger-test-preview"
            class="mt-1.5 border border-dashed border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)]"
          >
            <div class="flex items-baseline justify-between border-b border-[var(--pymud-ui-border)] px-1.5 py-0.5">
              <span class="pymud-ui-text-xs text-[var(--pymud-ui-dim)]">终端预览</span>
              <span v-if="containsAnsi" class="pymud-ui-text-xs text-[var(--pymud-ui-accent)]">含 ANSI，按终端效果显示</span>
            </div>
            <div data-testid="trigger-test-preview-body" class="w-full">
              <TriggerTestPreview :text="decodedText" />
            </div>
          </div>

          <!-- 三个模式 -->
          <div class="mt-2.5 flex flex-col gap-1">
            <label
              v-for="m in MODES"
              :key="m.key"
              class="flex cursor-pointer items-start gap-2 border px-2 py-1"
              :class="
                mode === m.key
                  ? 'border-[var(--pymud-ui-accent)] bg-[var(--pymud-ui-accent-soft)]'
                  : 'border-transparent hover:bg-[var(--pymud-window-hover)]'
              "
            >
              <input
                v-model="mode"
                type="radio"
                :value="m.key"
                class="mt-0.5 accent-[var(--pymud-ui-accent)]"
              />
              <span class="pymud-ui-text-sm text-[var(--pymud-ui-fg)]">{{ m.key }}</span>
              <span class="pymud-ui-text-xs leading-normal text-[var(--pymud-ui-dim-2)]">{{ m.desc }}</span>
            </label>
          </div>

          <!-- echo 警示：只有 echo 会真实注入服务器数据 -->
          <p
            v-if="mode === 'echo'"
            data-testid="trigger-test-echo-warning"
            class="mt-2 border border-[var(--pymud-ui-danger)] bg-[var(--pymud-ui-danger-soft)] p-2 pymud-ui-text-xs leading-normal text-[var(--pymud-ui-danger)]"
          >
            echo 会真实注入服务器数据：可能向 MUD 发送命令、改写 %line/%raw，并移除一次性（oneShot）触发器。
          </p>
        </template>

        <!-- ===================== 匹配测试 ===================== -->
        <template v-else>
          <div class="mt-2">
            <label class="mb-1 block pymud-ui-text-sm text-[var(--pymud-ui-fg)]" for="trigger-test-regex">正则表达式</label>
            <div class="flex items-center gap-2">
              <input
                id="trigger-test-regex"
                v-model="pattern"
                data-testid="trigger-test-regex"
                class="min-w-0 flex-1 border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-2 py-1 pymud-ui-text-sm text-[var(--pymud-ui-fg)] focus:border-[var(--pymud-ui-accent)] focus:outline-none"
                placeholder="Python re 正则，如 (?P<name>.+) 或 (?i)hello"
                @keydown.enter.prevent="submitMatch"
              />
              <label class="flex shrink-0 items-center gap-1 pymud-ui-text-xs text-[var(--pymud-ui-dim-2)]">
                <input
                  v-model="ignoreCase"
                  type="checkbox"
                  data-testid="trigger-test-ignore-case"
                  class="accent-[var(--pymud-ui-accent)]"
                />
                忽略大小写
              </label>
            </div>
          </div>

          <!-- 结果区：只显示匹配状态与捕获组（不做高亮） -->
          <div
            data-testid="trigger-test-result"
            class="mt-2 border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] p-2 pymud-ui-text-sm leading-normal"
          >
            <!-- 正则语法错误：后端 re.error 原文 -->
            <template v-if="result && result.error">
              <div data-testid="trigger-test-result-error" class="text-[var(--pymud-ui-danger)]">⚠ 正则语法错误</div>
              <div class="mt-1 whitespace-pre-wrap break-words text-[var(--pymud-ui-danger)]">{{ renderEsc(result.error) }}</div>
            </template>
            <!-- 匹配成功：整个匹配 + 各捕获组 -->
            <template v-else-if="result && result.matched">
              <div data-testid="trigger-test-result-ok" class="text-[var(--pymud-ui-success)]">✓ 匹配成功</div>
              <div
                v-for="row in resultRows"
                :key="row.index"
                data-testid="trigger-test-result-group"
                class="mt-1 flex gap-2"
              >
                <span class="shrink-0 text-[var(--pymud-ui-dim)]">{{ row.label }}</span>
                <span class="whitespace-pre-wrap break-words text-[var(--pymud-ui-fg)]">{{ row.text }}</span>
              </div>
            </template>
            <!-- 未匹配 -->
            <template v-else-if="result">
              <div data-testid="trigger-test-result-miss" class="text-[var(--pymud-ui-dim)]">✗ 未匹配</div>
              <div class="mt-1 text-[var(--pymud-ui-dim)]">（无捕获内容）</div>
            </template>
            <div v-else class="text-[var(--pymud-ui-dim)]">填好正则与测试内容，点「匹配」看结果</div>
          </div>
        </template>
        </div>
      </div>

      <!-- 底部按钮：固定在浮窗底部，不随内容滚动（用户要反复点「测试」） -->
      <div
        data-testid="trigger-test-footer"
        class="flex shrink-0 justify-end gap-2 border-t border-[var(--pymud-ui-border)] px-3 py-2"
      >
        <button
          type="button"
          data-testid="trigger-test-cancel"
          class="border border-[var(--pymud-ui-border)] px-3 py-1 pymud-ui-text-sm text-[var(--pymud-ui-fg)] hover:bg-[var(--pymud-window-hover)]"
          @click="close"
        >
          取消
        </button>
        <button
          type="button"
          data-testid="trigger-test-submit"
          :disabled="submitting"
          class="bg-[var(--pymud-ui-accent-2)] px-3 py-1 pymud-ui-text-sm text-white hover:bg-[var(--pymud-ui-accent)] disabled:opacity-50"
          @click="submit"
        >
          {{ submitting ? '提交中…' : tab === 'match' ? '匹配' : '测试' }}
        </button>
      </div>
    </div>

    <!-- 左下角宽度把手：向左拖动让浮窗变宽（右缘不动）；双击回到默认 80 列宽度 -->
    <div
      data-testid="trigger-test-resize-handle"
      class="pointer-events-auto absolute bottom-0 left-0 z-10 flex h-5 w-5 cursor-ew-resize select-none items-center justify-center border-b-2 border-l-2 border-[var(--pymud-ui-border)] text-[10px] leading-none text-[var(--pymud-ui-dim)] hover:border-[var(--pymud-ui-accent)] hover:bg-[var(--pymud-window-hover)] hover:text-[var(--pymud-ui-fg)]"
      role="separator"
      aria-orientation="vertical"
      aria-label="调整触发器测试窗口宽度（双击恢复默认）"
      title="左右拖动调整宽度（双击恢复 80 列默认宽度）"
      @mousedown="onResizeStart"
      @dblclick="onResetWidth"
    >
      ↔
    </div>
  </div>
</template>
