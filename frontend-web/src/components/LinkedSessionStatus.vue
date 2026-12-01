<script setup>
// 状态窗口：优先显示后端推来的状态内容（session.status），没有状态内容时才显示
// 三个关键指标（seq / state / 行数）。
//
// sessionId 不传时回落到全局活动会话（向后兼容）；多栏并行时状态窗口在分栏内部，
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
import { computed } from 'vue'
import { useSessionStore } from '../stores/session.js'
import { useMudSocket } from '../composables/useMudSocket.js'
import { termFontSize, termFontStack } from '../termFont.js'

const props = defineProps({
  sessionId: { type: String, default: null },
})

const store = useSessionStore()
const { sendAction } = useMudSocket()

const targetId = computed(() => props.sessionId || store.activeSessionId)

const rows = computed(() => {
  const s = targetId.value ? store.eachSession[targetId.value] : null
  return [
    { label: 'last_event_seq', value: s ? s.lastSeq : 0 },
    { label: 'state', value: s ? s.status : '—' },
    { label: 'buffer_lines', value: s ? s.bufferLines.length : 0 },
  ]
})

// 状态内容：{ layout: [element], data: {} }；null = 没有状态 → 显示三行指标。
const statusContent = computed(() => {
  const s = targetId.value ? store.eachSession[targetId.value] : null
  return s?.statusContent || null
})

const elements = computed(() => statusContent.value?.layout || [])

// style 字符串只认这几样：fg/bg 取色，bold/italic/underline 取字形；其余 token 忽略。
const CSS_COLOR_NAMES = new Set([
  'black', 'silver', 'gray', 'grey', 'white', 'maroon', 'red', 'purple', 'fuchsia',
  'magenta', 'green', 'lime', 'olive', 'yellow', 'navy', 'blue', 'teal', 'aqua',
  'cyan', 'orange', 'brown', 'pink',
])
// 16 色编号 → 近似 CSS 色（编号 0-15）。
const ANSI16 = [
  'black', 'red', 'green', 'yellow', 'blue', 'magenta', 'cyan', 'white',
  '#000000', '#aa0000', '#00aa00', '#aa5500', '#0000aa', '#aa00aa', '#00aaaa', '#aaaaaa',
]

/** 颜色值 → CSS 颜色；识别不了返回 null（调用方忽略该条样式）。 */
function toCssColor(value) {
  const v = String(value ?? '').trim().toLowerCase()
  if (!v) return null
  if (/^#([0-9a-f]{3}|[0-9a-f]{6})$/.test(v)) return v
  if (/^\d+$/.test(v)) {
    const n = Number(v)
    return n >= 0 && n <= 15 ? ANSI16[n] : null
  }
  return CSS_COLOR_NAMES.has(v) ? v : null
}

/** style 字符串 → 行内样式对象（识别不了的 token 直接忽略）。 */
function styleOf(el) {
  const out = {}
  const raw = typeof el?.style === 'string' ? el.style : ''
  for (const token of raw.split(/[\s;]+/)) {
    if (!token) continue
    if (token === 'bold') out.fontWeight = '700'
    else if (token === 'italic') out.fontStyle = 'italic'
    else if (token === 'underline') out.textDecoration = 'underline'
    else if (token.startsWith('fg:')) {
      const c = toCssColor(token.slice(3))
      if (c) out.color = c
    } else if (token.startsWith('bg:')) {
      const c = toCssColor(token.slice(3))
      if (c) out.backgroundColor = c
    }
  }
  return out
}

/** 显示文本：带 bind 就取 data 里的值（缺 key → 空串），否则用 text。 */
function textOf(el) {
  if (el && typeof el.bind === 'string' && el.bind) {
    const v = statusContent.value?.data?.[el.bind]
    return v == null ? '' : String(v)
  }
  return typeof el?.text === 'string' ? el.text : ''
}

function htmlOf(el) {
  return typeof el?.html === 'string' ? el.html : ''
}

/** 兜底：未知 kind / widget → 取第一个能显示的字符串字段，都没有就显示 JSON。 */
function fallbackText(el) {
  for (const key of ['text', 'html', 'value', 'type']) {
    const v = el?.[key]
    if (typeof v === 'string' && v) return v
  }
  try {
    return JSON.stringify(el)
  } catch {
    return String(el)
  }
}

function isClickable(el) {
  return !!(el && el.callback_id)
}

function clickClass(el) {
  return isClickable(el) ? 'cursor-pointer hover:bg-[#04395e]' : ''
}

/** 点击回传：发到本窗口的会话（不是全局活动会话）。 */
function onElementClick(el) {
  if (!isClickable(el)) return
  // action 是开放对象：后端直接给了 action 就原样转发，否则按本轮约定只带 callback_id。
  const action = el.action && typeof el.action === 'object' ? el.action : { callback_id: el.callback_id }
  sendAction(targetId.value, action)
}
</script>

<template>
  <div
    class="bg-[#252526] px-3 py-1 font-mono-stack"
    :style="{ fontFamily: termFontStack(), fontSize: `${termFontSize}px` }"
  >
    <template v-if="!statusContent">
      <div v-for="r in rows" :key="r.label" class="flex gap-2">
        <span class="min-w-[13ch] shrink-0 text-[#858585]">{{ r.label }}</span>
        <span class="text-[#d4d4d4]">{{ r.value }}</span>
      </div>
    </template>
    <div
      v-else
      data-testid="status-content"
      class="text-[#d4d4d4]"
      :style="{ whiteSpace: 'pre-wrap' }"
    >
      <template v-for="(el, idx) in elements" :key="idx">
        <span
          v-if="el.kind === 'text'"
          data-testid="status-text"
          :class="clickClass(el)"
          :style="{ whiteSpace: 'pre-wrap' }"
          @click="onElementClick(el)"
        >{{ textOf(el) }}</span>
        <span
          v-else-if="el.kind === 'style_text'"
          data-testid="status-style-text"
          :class="clickClass(el)"
          :style="styleOf(el)"
          @click="onElementClick(el)"
        >{{ textOf(el) }}</span>
        <span
          v-else-if="el.kind === 'html'"
          data-testid="status-html"
          :class="clickClass(el)"
          v-html="htmlOf(el)"
          @click="onElementClick(el)"
        ></span>
        <span
          v-else
          data-testid="status-fallback"
          :class="clickClass(el)"
          @click="onElementClick(el)"
        >{{ fallbackText(el) }}</span>
      </template>
    </div>
  </div>
</template>
