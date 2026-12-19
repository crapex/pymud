<script setup>
// 上半屏（历史窗）：独立 DOM 的历史消息列表。
//
// 为什么不是第二个 xterm：xterm 5.5 引擎内只有单一视口（IBuffer 只有一组
// viewportY/baseY，渲染器固定画 [ydisp, ydisp+rows)，见 docs/design/terminal-split.md §6.1）。
// 这里走「独立 DOM + 客户端缓存」路线：不重复解析 ANSI、不做镜像同步。
//
// 三条硬约束：
//   1) 绝不在 mousedown 上 preventDefault、绝不设 user-select:none —— 会破坏原生选择；
//   2) 每条消息一个带 data-msg-idx 的容器 —— 选区靠它反查消息下标；
//   3) 复制 ANSI 按**整条消息**取 raw —— 与终端 copyANSI 的粒度一致（§6.6）。
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { messageToHtml } from '../utils/ansiSegments.js'
import { writeClipboard } from '../utils/clipboard.js'
import { termFontSize, termFontStack } from '../termFont.js'

const props = defineProps({
  // 已按窗口裁好的消息：[{ index, seq, text, segments, raw }]，按时间正序。
  // index 是**客户端缓存的绝对下标**（不是窗口内位置）。
  messages: { type: Array, default: () => [] },
  // 上半屏占终端区域的比例（0~1）
  ratio: { type: Number, default: 0.5 },
})

const emit = defineEmits(['link-activate'])

const heightPct = computed(() => `${Math.round(Math.max(0, Math.min(1, props.ratio)) * 100)}%`)

// 字体 / 字号与 xterm **同一份来源**（「视图 → 字体 / 字号」菜单写、这里读）：
// 上下两屏是同一段历史的两种视图，字形不一致会让人误以为换了终端。
const fontStyle = computed(() => ({
  fontFamily: termFontStack(),
  fontSize: `${termFontSize.value}px`,
}))

// 锚点 = 窗口的最后一条消息：它必须贴在上半屏的底边，才能与下半屏顶边接上
// （§4.3「合并时上下恰好接上，无断层」）。窗口比容器高时若不滚到底，用户看到的是
// 窗口最老的那几条 —— 与「锚点附近」的语义相反。
const scrollBox = ref(null)

/** 把窗内视口贴到底（普通 DOM 容器，与 xterm 的 C1 约束无关）。 */
function stickToAnchor() {
  const el = scrollBox.value
  if (el) el.scrollTop = el.scrollHeight
}

// 只有「锚点那条消息」或窗口长度变化才重新定位；父组件每次重算都会传新数组，
// 光看数组引用会把用户的手动窗内滚动不断打断。
// 用标量 key（不用数组字面量）：watch 以 Object.is 比较返回值，数组每次都是新引用，
// 会把「内容其实没变」的重算也当成变化。
watch(
  () => `${props.messages.length}:${props.messages[props.messages.length - 1]?.index ?? ''}`,
  stickToAnchor,
  { flush: 'post' },
)

onMounted(() => nextTick(stickToAnchor))

function htmlOf(msg) {
  return messageToHtml(msg?.text ?? '', msg?.segments ?? null)
}

/** 从容器内的任意节点找到所属消息块的绝对下标；不在消息块内返回 null。 */
function blockIndexOf(node) {
  const el = node && node.nodeType === 1 ? node : node?.parentElement
  const block = el && typeof el.closest === 'function' ? el.closest('[data-msg-idx]') : null
  if (!block) return null
  const idx = Number(block.getAttribute('data-msg-idx'))
  return Number.isFinite(idx) ? idx : null
}

/** 当前选区覆盖的消息下标区间（闭区间）；无选区 / 不在本组件内 → null。 */
function selectedRange() {
  const sel = typeof window !== 'undefined' && typeof window.getSelection === 'function'
    ? window.getSelection()
    : null
  if (!sel || sel.isCollapsed || !sel.rangeCount) return null
  const range = sel.getRangeAt(0)
  const a = blockIndexOf(range.startContainer)
  const b = blockIndexOf(range.endContainer)
  if (a == null && b == null) return null
  const lo = a == null ? b : b == null ? a : Math.min(a, b)
  const hi = a == null ? b : b == null ? a : Math.max(a, b)
  return { start: lo, end: hi }
}

/** 选区覆盖的 raw 拼接；无选区 / 无可用 raw → null。 */
function ansiSelection() {
  const range = selectedRange()
  if (!range) return null
  const picked = props.messages.filter(
    (m) => m && typeof m.index === 'number' && m.index >= range.start && m.index <= range.end && m.raw != null,
  )
  if (!picked.length) return null
  // 与终端 copyANSI 一致：raw 原样拼接（每条自身带行尾换行），不再补分隔符
  return { count: picked.length, text: picked.map((m) => m.raw).join('') }
}

/**
 * 复制选区的 ANSI 原文（整条消息粒度）。
 * @returns {Promise<{ok:boolean, count?:number, text?:string, reason?:string}>}
 */
async function copyANSI() {
  const picked = ansiSelection()
  if (!picked) return { ok: false, reason: 'no-selection' }
  await writeClipboard(picked.text)
  return { ok: true, count: picked.count, text: picked.text }
}

/** 本组件内是否有非折叠选区（上层据此决定复制走哪条路）。 */
function hasSelection() {
  return !!selectedRange()
}

/** 选区纯文本（菜单「复制文本」/ Ctrl+C 落空时兜底）。 */
function selectionText() {
  if (!hasSelection()) return ''
  const sel = window.getSelection()
  return typeof sel?.toString === 'function' ? sel.toString() : ''
}

/**
 * 复制选区纯文本。供 XtermView 的 `copyText()` 在「选区在上半屏」时调用
 * （菜单「会话 → 复制文本」与 Ctrl+C 都走这里）。
 * @returns {Promise<{ok:boolean, chars?:number, text?:string, reason?:string}>}
 */
async function copyText() {
  const text = selectionText()
  if (!text) return { ok: false, reason: 'no-selection' }
  const ok = await writeClipboard(text)
  // 剪贴板失败也把文本带出去：调用方要能显示「复制了几条/几个字符」的诊断信息
  if (!ok) return { ok: false, reason: 'clipboard', chars: text.length, text }
  return { ok: true, chars: text.length, text }
}

/** Ctrl+C：text/plain = 选区纯文本，text/html = 带样式片段（粘贴到富文本保留颜色）。 */
function onCopy(event) {
  const sel = typeof window !== 'undefined' && typeof window.getSelection === 'function'
    ? window.getSelection()
    : null
  if (!sel || sel.isCollapsed || !sel.rangeCount) return
  const range = sel.getRangeAt(0)
  const holder = document.createElement('div')
  holder.appendChild(range.cloneContents())
  const text = typeof sel.toString === 'function' ? sel.toString() : holder.textContent
  event?.clipboardData?.setData?.('text/plain', text)
  event?.clipboardData?.setData?.('text/html', holder.innerHTML)
  event?.preventDefault?.()
}

/** 链接点击委托：命令型交给父组件执行，url 型交给浏览器新窗口打开。 */
function onClick(event) {
  const el = event.target && typeof event.target.closest === 'function'
    ? event.target.closest('[data-link-kind]')
    : null
  if (!el) return
  const kind = el.getAttribute('data-link-kind')
  if (kind === 'url') return // 原生 <a href> 交给浏览器
  event.preventDefault()
  emit('link-activate', {
    kind,
    command: el.getAttribute('data-link-command') || '',
  })
}

// 复制入口收成一个**普通对象**交给 XtermView：`defineExpose` 暴露的代理对属性替换
// 不透明（挂了 spy 也读不回），包一层普通对象后「谁有选区、复制谁」的分流才好测。
const copyApi = { hasSelection, copyText, copyANSI }

defineExpose({ copyApi, copyText, copyANSI, onCopy, selectedRange, hasSelection })
</script>

<template>
  <div
    class="history-pane shrink-0 overflow-hidden border-b border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] text-[var(--pymud-window-fg)]"
    data-testid="history-pane"
    :style="{ height: heightPct, minHeight: '0' }"
    @copy="onCopy"
    @click="onClick"
  >
    <!--
      底色 / 文字色 / 16 色板全部跟随终端主题（--pymud-window-bg / --pymud-window-fg
      与 --pymud-term-*），下半屏是 xterm、这半屏是 DOM，但**看到的颜色必须一致**。
      ANSI 文本走 ansi_up 的 class（style.css 里 .ansi-* 接到主题变量上），
      256 色与真彩色仍是内联 rgb —— 与 xterm 一致，这两类不参与主题映射。
    -->
    <div
      ref="scrollBox"
      class="h-full overflow-y-auto px-2 py-1 leading-[1.35]"
      data-testid="history-pane-scroll"
      :style="fontStyle"
    >
      <!--
        行内容器用 inline（不是块级 div）：是否换行只由消息文本自己的 \n 决定，
        与下半屏 xterm 一致。块级容器会把“末尾无换行”的消息与下一条强制拆成两行。
      -->
      <span
        v-for="msg in messages"
        :key="msg.key ?? msg.index"
        class="history-pane__msg whitespace-pre-wrap break-words"
        :data-msg-idx="msg.index"
        v-html="htmlOf(msg)"
      />
    </div>
  </div>
</template>

<style scoped>
.history-pane__link {
  text-decoration: underline;
  cursor: pointer;
}
</style>
