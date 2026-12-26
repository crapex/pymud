<script setup>
// 搜索面板（M5 S5.6-b）—— **跨会话**搜前端消息缓存，并跳到命中。
//
// **为什么搜前端缓存而不是引擎的 `search.h`**（M5 口径裁定）：
//   · 引擎的搜索只覆盖**那一个终端**的屏幕 + 滚动缓冲（且滚动缓冲会被裁）；
//   · 前端缓存里是**每个会话的全部消息** → 能**跨会话**搜。
//
// **面板不直接碰终端**：命中的会话**可能不是当前显示的那一个** → 终端实例
// 还不存在 → 面板只发 `goto` 事件，由上层（Home）负责「切到那个会话」，
// 再把跳转请求登记到会话 store，由那个会话的终端组件取走。
//
// 组件是**纯 JS**（仓库里所有 .vue 都不是 TS）。
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useSessionStore } from '../stores/session.js'
import { stripAnsi } from '../terminal/source/ansi.ts'

const emit = defineEmits(['goto', 'close'])

const store = useSessionStore()

/** 查询串（用户输入）。 */
const query = ref('')
/** 大小写不敏感（缺省开）。 */
const ignoreCase = ref(true)
/** 整词匹配（缺省关）。 */
const wholeWord = ref(false)
/** 命中列表。 */
const hits = ref([])
/** 当前命中的下标（上一个 / 下一个在它之间循环）。 */
const activeIndex = ref(0)

/** 防抖（毫秒）：每敲一个字就全量扫一遍缓存太贵 → 停手一会儿再搜。 */
const DEBOUNCE_MS = 120

/** 上下文片段里命中前后的字符数。 */
const CONTEXT = 24

let timer = null

/** 会话 id → 显示名。 */
function labelOf(sessionId) {
  const meta = store.sessions.find((item) => item.id === sessionId)
  return meta?.label || sessionId
}

/**
 * 命中的**上下文片段**（可见文本 + 高亮范围）。
 *
 * ⚠️ 片段取自**消息原文**（含 ANSI）→ 必须先剥 ANSI 才能给人看
 *   （否则 ESC 序列会显形在面板里）。
 * ⚠️ 换行压成空格：片段是单行显示，多行会被折行撑破面板。
 */
function snippetOf(hit) {
  const raw = store.eachSession[hit.sessionId]?.bufferLines?.[hit.messageIndex] ?? ''
  const visible = stripAnsi(raw).replace(/\r?\n/g, ' ')
  const needle = stripAnsi(hit.text)
  if (!visible || !needle) return { before: '', match: needle, after: '' }
  const at = visible.toLowerCase().indexOf(needle.toLowerCase())
  if (at < 0) return { before: '', match: needle, after: '' }
  const from = Math.max(0, at - CONTEXT)
  const to = Math.min(visible.length, at + needle.length + CONTEXT)
  return {
    before: `${from > 0 ? '…' : ''}${visible.slice(from, at)}`,
    match: visible.slice(at, at + needle.length),
    after: `${visible.slice(at + needle.length, to)}${to < visible.length ? '…' : ''}`,
  }
}

/** 每条**命中**的显示行（会话名 + 上下文片段）—— 每条只算一次。 */
const rows = computed(() =>
  hits.value.map((hit) => ({
    hit,
    label: labelOf(hit.sessionId),
    ...snippetOf(hit),
  })),
)

/** 执行搜索（把命中写进 `hits`）。 */
function runSearch() {
  const text = query.value.trim()
  if (!text) {
    hits.value = []
    activeIndex.value = 0
    return
  }
  hits.value = store.searchMessages(text, {
    ignoreCase: ignoreCase.value,
    wholeWord: wholeWord.value,
  })
  activeIndex.value = 0
}

/** 安排一次搜索（`immediate` = 立刻搜，不等防抖）。 */
function scheduleSearch(immediate = false) {
  if (timer !== null) {
    clearTimeout(timer)
    timer = null
  }
  if (immediate) {
    runSearch()
    return
  }
  timer = setTimeout(() => {
    timer = null
    runSearch()
  }, DEBOUNCE_MS)
}

watch(query, () => scheduleSearch())
watch([ignoreCase, wholeWord], () => scheduleSearch(true))

onBeforeUnmount(() => {
  if (timer !== null) {
    clearTimeout(timer)
    timer = null
  }
})

/** 跳到某条命中。 */
function goto(hit) {
  if (!hit) return
  emit('goto', { sessionId: hit.sessionId, messageIndex: hit.messageIndex })
}

/** 上一个 / 下一个命中（循环）。 */
function step(delta) {
  if (!hits.value.length) return
  const count = hits.value.length
  activeIndex.value = (activeIndex.value + delta + count) % count
  goto(hits.value[activeIndex.value])
}
</script>

<template>
  <div
    class="fixed right-4 top-16 z-30 w-[420px] rounded border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] p-2 pymud-ui-text text-[var(--pymud-ui-fg,#d4d4d4)] shadow-lg"
    data-test="search-bar"
  >
    <div class="flex items-center gap-1">
      <input
        v-model="query"
        data-test="search-input"
        class="min-w-0 flex-1 rounded border border-[var(--pymud-ui-border)] bg-transparent px-2 py-1 outline-none"
        placeholder="搜索消息…"
        @keydown.enter.prevent="goto(hits[activeIndex])"
      />
      <button
        type="button"
        data-test="search-case"
        class="rounded px-1.5 py-0.5"
        :class="ignoreCase ? 'text-[var(--pymud-ui-accent)]' : ''"
        title="忽略大小写"
        @click="ignoreCase = !ignoreCase"
      >
        Aa
      </button>
      <button
        type="button"
        data-test="search-word"
        class="rounded px-1.5 py-0.5"
        :class="wholeWord ? 'text-[var(--pymud-ui-accent)]' : ''"
        title="整词匹配"
        @click="wholeWord = !wholeWord"
      >
        整词
      </button>
      <button type="button" data-test="search-prev" class="rounded px-1.5 py-0.5" title="上一个" @click="step(-1)">↑</button>
      <button type="button" data-test="search-next" class="rounded px-1.5 py-0.5" title="下一个" @click="step(1)">↓</button>
      <button type="button" data-test="search-close" class="rounded px-1.5 py-0.5" title="关闭" @click="emit('close')">✕</button>
    </div>
    <div class="mt-1 pymud-ui-text-sm opacity-70" data-test="search-status">
      {{ hits.length ? `${hits.length} 条命中` : '无命中' }}
    </div>
    <ul class="mt-1 max-h-[320px] overflow-y-auto">
      <li v-for="(row, index) in rows" :key="`${row.hit.sessionId}:${row.hit.messageIndex}:${row.hit.start}`">
        <button
          type="button"
          data-test="search-hit"
          class="w-full rounded px-1 py-0.5 text-left"
          :class="index === activeIndex ? 'bg-[var(--pymud-ui-accent)]/20' : ''"
          :data-session="row.hit.sessionId"
          :data-message-index="row.hit.messageIndex"
          @click="activeIndex = index; goto(row.hit)"
        >
          <span class="opacity-60">[{{ row.label }}]</span>
          <span>{{ row.before }}</span><mark class="bg-[var(--pymud-ui-accent)]/40 text-inherit">{{ row.match }}</mark><span>{{ row.after }}</span>
        </button>
      </li>
    </ul>
  </div>
</template>
