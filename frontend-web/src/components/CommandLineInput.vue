<script setup>
// 左下命令行输入：回车把裸命令经 mud.session.command.send 发给后端。
// ↑↓ 永远翻历史；Tab/行尾→/数字1-9 触发补全或面板选项。
import { ref, computed, useTemplateRef, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'
import { useSessionStore } from '../stores/session.js'
import { usePanesStore } from '../stores/panes.js'
import { useMudSocket } from '../composables/useMudSocket.js'
import { fetchHistory, fetchComplete, removeHistoryItem } from '../api/history.js'

const store = useSessionStore()
const panes = usePanesStore()
const { sendCommand } = useMudSocket()
const text = ref('')
const inputRef = useTemplateRef('commandInput')
const rootRef = useTemplateRef('root')

const historyItems = ref([]) // 新→旧，来自 /history
const historyIndex = ref(-1) // -1 = 草稿位，0 = 最新
const draft = ref('')

const completeItems = ref([])
const showComplete = ref(false)
// 后端下发的补全行为策略（/complete 的 auto_show / digit_select）。
// 缺字段按 true 处理——保持既有行为，也兼容老后端。
const completeAutoShow = ref(true)
const completeDigitSelect = ref(true)
// 候选面板是「用户显式打开」的（点 ^ 按钮）还是「打字自动弹出」的。
// auto_show 只约束后者：显式打开的面板在继续输入时保持打开，不被自动关掉。
const completeExplicit = ref(false)
const showHistoryPanel = ref(false)
const historyPanelItems = ref([])
// ESC 收起候选框后的锁定：本次输入期间不再自动弹出（只有点 ^ 或清空输入框才解除）。
// 不锁的话，用户 ESC 收起后接着打的下一个字符又会触发 watch(text) → 候选框重新弹出 → 数字键又被吃掉。
const completeDismissed = ref(false)

let completeTimer = null
let completeSeq = 0

// 候选面板最多显示 9 条：数字键只能选 1-9，且每条都要有数字徽标。
// 后端 /complete 仍返回全部（预测项 + 全部历史匹配项），截断只发生在显示层。
// digit_select=false 时数字键不参与选择 → 不再截断，候选全量展示（面板本身可滚动）。
const MAX_COMPLETE_ITEMS = 9
const visibleCompleteItems = computed(() =>
  completeDigitSelect.value
    ? completeItems.value.slice(0, MAX_COMPLETE_ITEMS)
    : completeItems.value
)

// ^ 按钮有两种角色：输入框为空 → 命令历史；有文本 → 补全候选。
const historyButtonLabel = computed(() => (String(text.value ?? '') === '' ? '命令历史' : '补全候选'))

// 点某个分栏的 xterm → 请求把焦点交回命令行（序号变化 = 一次新请求）。
// 只有这一条路径抢焦点 —— 顶部下拉框切会话时用户正在用下拉框，别打断。
watch(() => panes.commandFocusSeq, () => focus())

watch(() => store.activeSessionId, async (id) => {
  resetHistoryNav()
  closePanels()
  if (id) await refreshHistory(id)
  else historyItems.value = []
  scheduleComplete()
})

watch(text, () => {
  scheduleComplete()
})

async function refreshHistory(sessionId = store.activeSessionId) {
  if (!sessionId) { historyItems.value = []; return }
  const data = await fetchHistory(sessionId)
  historyItems.value = Array.isArray(data?.items) ? data.items : []
}

/** /history 返回纯字符串；兜底兼容 {text} 对象，避免形状一变就静默清空输入框。 */
function historyText(item) {
  return typeof item === 'string' ? item : String(item?.text ?? '')
}

function resetHistoryNav() {
  historyIndex.value = -1
  draft.value = ''
}

function closePanels() {
  showComplete.value = false
  showHistoryPanel.value = false
  completeExplicit.value = false
}

function scheduleComplete() {
  clearTimeout(completeTimer)
  const sid = store.activeSessionId
  const value = String(text.value ?? '')
  if (!sid || value === '') {
    completeItems.value = []
    showComplete.value = false
    completeDismissed.value = false // 空命令行 = 新一轮输入，解除锁定
    completeExplicit.value = false  // 新一轮输入，之前显式打开的面板不再延续
    return
  }
  const seq = ++completeSeq
  completeTimer = setTimeout(async () => {
    const data = await fetchComplete(sid, value)
    if (seq !== completeSeq) return
    // 输入可能在等待期间被清空或会话已切换
    if (store.activeSessionId !== sid || String(text.value ?? '') !== value) return
    const items = Array.isArray(data?.items) ? data.items : []
    completeItems.value = items
    // 行为策略由后端下发；缺字段按 true（保持既有行为，也兼容老后端）。
    completeAutoShow.value = data?.auto_show !== false
    completeDigitSelect.value = data?.digit_select !== false
    // 锁定期间照样刷新数据（点 ^ 能立即显示），只是不自动弹出
    // auto_show 只约束「打字自动弹出」；用户显式打开（点 ^）的面板继续输入时保持打开。
    showComplete.value =
      items.length > 0 &&
      (completeAutoShow.value || completeExplicit.value) &&
      !showHistoryPanel.value &&
      !completeDismissed.value
  }, 150)
}

function applyCompletion(item) {
  if (!item) return
  const current = String(text.value ?? '')
  const rf = Number.isFinite(item.replace_from) ? item.replace_from : 0
  const next = current.slice(0, Math.max(0, rf)) + String(item.text ?? '')
  text.value = next
  closePanels()
  nextTick(() => setCursorToEnd())
}

function setCursorToEnd() {
  const input = inputRef.value?.input || inputRef.value?.$el?.querySelector('input') || inputRef.value
  if (!input) return
  const len = String(text.value ?? '').length
  try { input.setSelectionRange(len, len) } catch { /* ignore */ }
  input.focus?.()
}

function submit() {
  // 系统命令不依赖活动会话：空 session_id 让后端走当前会话/系统命令处理。
  // `null` 不可进入协议，因此统一转换为空字符串。
  const sessionId = store.activeSessionId ?? ''

  // 发送后保留原始输入：历史消息、自动补全和重新提交都需要继续使用它。
  sendCommand(sessionId, text.value, 'command_line')
  refreshHistory(store.activeSessionId)
  resetHistoryNav()
  closePanels()
  selectText() // 选中输入框内容，方便继续编辑或回车重复提交
  focus()
}

function setText(value) {
  text.value = String(value ?? '')
  resetHistoryNav()
}

function selectText() {
  const input = getNativeInput()
  if (!input) return
  input.select?.()
}

function getNativeInput() {
  return inputRef.value?.input || inputRef.value?.$el?.querySelector?.('input') || inputRef.value
}

function onPick(id) {
  // 下拉第一行是空行（value=''）：选它 = 取消订阅。
  // setActive 有 if (!id) return 守卫，清空只能直接写 state（同 panes.syncActive 的约定）。
  if (!id) {
    store.activeSessionId = null
    return
  }
  store.setActive(id)
}

function focus() {
  const input = getNativeInput()
  if (!input) return
  input.focus?.()
}

function navigateHistory(dir) {
  const items = historyItems.value
  if (!items.length && dir > 0) return
  closePanels()
  if (historyIndex.value === -1) {
    draft.value = String(text.value ?? '')
  }
  const next = historyIndex.value + dir
  if (next < -1) return
  if (next === -1) {
    historyIndex.value = -1
    text.value = draft.value
    nextTick(() => setCursorToEnd())
    return
  }
  if (next >= items.length) return
  historyIndex.value = next
  text.value = historyText(items[next])
  nextTick(() => setCursorToEnd())
}

async function openHistoryPanel() {
  showComplete.value = false
  const sid = store.activeSessionId
  if (!sid) { historyPanelItems.value = []; showHistoryPanel.value = true; return }
  const data = await fetchHistory(sid)
  const items = Array.isArray(data?.items) ? data.items : []
  historyItems.value = items
  historyPanelItems.value = items
  showHistoryPanel.value = true
}

/**
 * 打开补全候选面板（^ 按钮的第二种角色）。
 * 先用已有数据立即显示；没有数据再请求一次 —— 避免点一下还要等一次网络往返。
 */
async function openCompletePanel() {
  const sid = store.activeSessionId
  const value = String(text.value ?? '')
  if (!sid || value === '') return
  completeDismissed.value = false // 点 ^ 即解除「本次输入不再自动弹出」的锁定
  completeExplicit.value = true   // 用户显式打开：不受 auto_show 约束，继续输入时保持打开
  if (completeItems.value.length) {
    showHistoryPanel.value = false
    showComplete.value = true
    return
  }
  const data = await fetchComplete(sid, value)
  // 请求期间输入可能变了 / 会话可能切了 → 丢弃过期结果
  if (store.activeSessionId !== sid || String(text.value ?? '') !== value) return
  const items = Array.isArray(data?.items) ? data.items : []
  completeItems.value = items
  completeAutoShow.value = data?.auto_show !== false
  completeDigitSelect.value = data?.digit_select !== false
  showHistoryPanel.value = false
  // 显式打开不受 auto_show 限制——auto_show 只管「打字时自动弹」
  showComplete.value = items.length > 0
}

/** ^ 按钮：输入框为空 → 命令历史面板；有文本 → 补全候选面板（两个面板互斥）。 */
function onTogglePanel() {
  if (String(text.value ?? '') === '') {
    openHistoryPanel()
    return
  }
  openCompletePanel()
}

function onHistoryItemClick(item) {
  if (!item) return
  text.value = historyText(item)
  resetHistoryNav()
  closePanels()
  nextTick(() => setCursorToEnd())
}

function onCompleteItemClick(item) {
  applyCompletion(item)
}

/** 补完弹层条目是否来自命令历史：后端在 source 字段上打标；老数据没有 source 时按文本反查兜底。 */
function isHistoryItem(item) {
  if (item?.source) return item.source === 'history'
  const text = String(item?.text ?? '')
  return historyItems.value.some((h) => historyText(h) === text)
}

/** 从历史删除该条目：调后端删除接口，本地两份数据（completeItems/historyItems）一起收口。 */
async function removeHistoryEntry(item) {
  const sid = store.activeSessionId
  if (!sid) return
  const text = String(item?.text ?? '')
  await removeHistoryItem(sid, text)
  // 就地剔除让弹层立即刷新且保持打开；historyItems 走与 refreshHistory 同一份来源
  completeItems.value = completeItems.value.filter((i) => String(i?.text ?? '') !== text)
  await refreshHistory(sid)
}

/**
 * 在已订阅（有打开标签）的会话间切换：顺序取 panes[].tabs 扁平序（跨栏按栏序），到头环绕。
 * 必须走 activateTab —— 直接写 activeSessionId 会绕过分栏状态（见 TerminalPane.vue 的注释）。
 */
function cycleSubscribedSession(dir) {
  const flat = panes.panes.flatMap((p) => p.tabs.map((sid) => ({ paneId: p.id, sid })))
  if (!flat.length) return
  const idx = flat.findIndex((t) => t.sid === store.activeSessionId)
  // 当前会话没开标签（如刚用下拉框选的）：→ 取第一个，← 取最后一个
  const next = idx === -1 ? (dir > 0 ? 0 : flat.length - 1) : (idx + dir + flat.length) % flat.length
  panes.activateTab(flat[next].paneId, flat[next].sid)
}

function isPanelOpen() {
  return showComplete.value || showHistoryPanel.value
}

function onKeydown(e) {
  const key = e.key
  if (key === 'ArrowUp') {
    e.preventDefault?.()
    navigateHistory(1)
    return
  }
  if (key === 'ArrowDown') {
    e.preventDefault?.()
    navigateHistory(-1)
    return
  }
  if (key === 'Tab') {
    if (showComplete.value && completeItems.value.length > 0) {
      e.preventDefault?.()
      applyCompletion(completeItems.value[0])
    }
    return
  }
  if (key === 'ArrowRight' || key === 'ArrowLeft') {
    // Ctrl/Shift + ←/→：切上一个/下一个已订阅会话。
    // 这两个组合键在输入框里默认是「按词移动/选中」，用户拍板明确覆盖 → 必须 preventDefault。
    if (e.ctrlKey || e.shiftKey) {
      e.preventDefault?.()
      cycleSubscribedSession(key === 'ArrowRight' ? 1 : -1)
      return
    }
  }
  if (key === 'ArrowRight') {
    if (showComplete.value && completeItems.value.length > 0) {
      const input = getNativeInput()
      const val = String(text.value ?? '')
      const atEnd = input && input.selectionStart === val.length && input.selectionEnd === val.length
      if (atEnd) {
        e.preventDefault?.()
        applyCompletion(completeItems.value[0])
      }
    }
    return
  }
  if (key === 'Escape') {
    // handler 挂在输入框上 → 只在输入框有焦点时触发，不抢弹窗/对话框的 ESC。
    // 两段式：有面板 → 只收起面板（并锁定本次输入不再自动弹出）；无面板 → 清空输入。
    // 有面板时不清内容是关键：否则用户没法「ESC 收起候选框 → 接着把数字打完」。
    e.preventDefault?.()
    if (isPanelOpen()) {
      // 只有收起的是候选面板才锁定：历史面板开着时输入框本来就是空的，
      // 锁上会让用户接下来打的第一个字符弹不出候选。
      const wasComplete = showComplete.value
      closePanels()
      if (wasComplete) completeDismissed.value = true
      return
    }
    setText('')
    return
  }
  if (/^[1-9]$/.test(key) && isPanelOpen()) {
    // 只让主键盘 Digit1-9 选候选；小键盘数字留给按键绑定（keyBindings）使用。
    const code = e.code || ''
    if (!/^Digit[1-9]$/.test(code)) return
    const idx = Number(key) - 1
    if (showHistoryPanel.value) {
      const item = historyPanelItems.value[idx]
      if (item) { e.preventDefault?.(); onHistoryItemClick(item) }
    } else if (showComplete.value && completeDigitSelect.value) {
      // 用显示列表（最多 9 条）而不是完整列表，否则会选中看不见的第 10 条以后
      const item = visibleCompleteItems.value[idx]
      if (item) { e.preventDefault?.(); applyCompletion(item) }
    }
    // digit_select=false → 数字键不参与选择，不 preventDefault，数字正常进输入框
  }
}

function onGlobalClick(e) {
  const root = rootRef.value
  if (!root) return
  if (root.contains(e.target)) return
  closePanels()
}

onMounted(() => {
  window.addEventListener('click', onGlobalClick)
  if (store.activeSessionId) refreshHistory(store.activeSessionId)
})

onBeforeUnmount(() => {
  window.removeEventListener('click', onGlobalClick)
  clearTimeout(completeTimer)
})

defineExpose({ setText, selectText, focus })
</script>

<template>
  <div ref="root" data-command-line class="relative flex items-center gap-2 border-t border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-3 py-2">
    <el-select
      :model-value="store.activeSessionId ?? ''"
      placeholder="选择会话"
      size="small"
      class="w-28"
      clearable
      @update:model-value="onPick"
    >
      <!-- 第一行空行 = 未订阅；activeSessionId 为 null 时初始就停在这一行 -->

      <el-option label="" value="" />
      <!--
        会话项后面带一个连接状态圆点，语义与主菜单「订阅会话」下的圆点一致
        （MenuBar.vue 的 menu-subscribe-dot）：已连接绿、未连接灰。
        用 el-option 的默认插槽渲染 —— 收起态显示的仍是 label（Element Plus
        的 currentLabel 取 props.label，与插槽内容无关）。
      -->
      <el-option v-for="s in store.sessions" :key="s.id" :label="s.label" :value="s.id">
        <span class="flex items-center justify-between gap-2">
          <span>{{ s.label }}</span>
          <span
            class="inline-block h-2 w-2 rounded-full"
            :class="s.connected ? 'bg-[var(--pymud-ui-success)]' : 'bg-[var(--pymud-ui-dim)]'"
            data-testid="session-select-dot"
          />
        </span>
      </el-option>
    </el-select>

    <div class="relative min-w-0 flex-1">
      <el-input
        ref="commandInput"
        v-model="text"
        size="small"
        placeholder="输入 MUD 命令后回车（look / north / who …）"
        @keyup.enter="submit"
        @keydown="onKeydown"
      >
        <template #prefix>
          <button
            type="button"
            data-testid="history-button"
            :title="historyButtonLabel"
            :aria-label="historyButtonLabel"
            class="inline-flex cursor-pointer items-center px-1 pymud-ui-text-sm text-[var(--pymud-ui-dim-2)] hover:text-[var(--pymud-ui-fg)]"
            @click.stop="onTogglePanel"
          >
            <!--
              chevron-up：面板是向上弹出的（bottom-full），与会话下拉框的 chevron-down
              形成上下对称，语义也更准确。rotate-180 把 Element Plus 的 chevron-down
              路径翻转成 chevron-up（纯装饰图形，aria-hidden，名字由 title/aria-label 给）。
            -->
            <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024" width="14" height="14" class="rotate-180" aria-hidden="true">
              <path fill="currentColor" d="M831.872 340.864 512 652.672 192.128 340.864a30.59 30.59 0 0 0-42.752 0 29.12 29.12 0 0 0 0 41.6L489.664 714.24a32 32 0 0 0 44.672 0l340.288-331.712a29.12 29.12 0 0 0 0-41.728 30.59 30.59 0 0 0-42.752 0z"></path>
            </svg>
          </button>
        </template>

        <template #suffix>
          <button
            type="button"
            data-testid="command-enter"
            title="发送（回车）"
            aria-label="发送当前命令"
            class="inline-flex cursor-pointer items-center px-1 pymud-ui-text-sm text-[var(--pymud-ui-dim-2)] hover:text-[var(--pymud-ui-fg)]"
            @click.stop="submit"
          >
            <!-- 回车箭头（↵）：随当前字号缩放，点击等价于输入框内按 Enter -->
            <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="1em" height="1em" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M20 5v6a4 4 0 0 1-4 4H5" />
              <path d="m9 11-4 4 4 4" />
            </svg>
          </button>
        </template>
      </el-input>

      <div
        v-if="showComplete && completeItems.length"
        data-testid="complete-panel"
        class="absolute bottom-full left-0 z-30 mb-1 max-h-64 min-w-64 overflow-y-auto border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] py-1 shadow-lg"
      >
        <button
          v-for="(item, idx) in visibleCompleteItems"
          :key="idx"
          type="button"
          class="flex w-full items-center gap-2 px-3 py-1 text-left pymud-ui-text-sm text-[var(--pymud-ui-fg)] hover:bg-[var(--pymud-window-hover)]"
          @click.stop="onCompleteItemClick(item)"
        >
          <!-- 数字键参与选择时才显示徽标（1-9 可直接选）；否则留同款空位，避免误导 -->
          <span v-if="completeDigitSelect" class="inline-flex h-4 w-4 shrink-0 items-center justify-center rounded bg-[var(--pymud-ui-surface-2)] pymud-ui-text-2xs text-[var(--pymud-ui-accent)]">{{ idx + 1 }}</span>
          <span v-else class="inline-block h-4 w-4 shrink-0"></span>
          <span class="truncate">{{ item.display ?? item.text }}</span>
          <!-- 只有来自历史的条目可删；点 x 只删这一条，stopPropagation 不触发「选中该项」 -->
          <button
            v-if="isHistoryItem(item)"
            type="button"
            data-testid="history-remove"
            title="从历史中删除"
            class="ml-auto shrink-0 cursor-pointer px-1 pymud-ui-text-sm text-[var(--pymud-ui-dim-2)] hover:text-[var(--pymud-ui-fg)]"
            @click.stop="removeHistoryEntry(item)"
          >×</button>
        </button>
      </div>

      <div
        v-if="showHistoryPanel"
        data-testid="history-panel"
        class="absolute bottom-full left-0 z-30 mb-1 max-h-64 min-w-64 overflow-y-auto border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] py-1 shadow-lg"
      >
        <div v-if="!historyPanelItems.length" class="px-3 py-1 pymud-ui-text-sm text-[var(--pymud-ui-dim)]">（无历史）</div>
        <button
          v-for="(item, idx) in historyPanelItems"
          :key="idx"
          type="button"
          class="flex w-full items-center gap-2 px-3 py-1 text-left pymud-ui-text-sm text-[var(--pymud-ui-fg)] hover:bg-[var(--pymud-window-hover)]"
          @click.stop="onHistoryItemClick(item)"
        >
          <span v-if="idx < 9" class="inline-flex h-4 w-4 shrink-0 items-center justify-center rounded bg-[var(--pymud-ui-surface-2)] pymud-ui-text-2xs text-[var(--pymud-ui-accent)]">{{ idx + 1 }}</span>
          <span v-else class="inline-flex h-4 w-4 shrink-0"></span>
          <span class="truncate">{{ historyText(item) }}</span>
        </button>
      </div>
    </div>
  </div>
</template>
