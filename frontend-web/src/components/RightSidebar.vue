<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import Splitter from './Splitter.vue'
import BroadcastHistoryDialog from './BroadcastHistoryDialog.vue'
import { usePanelsStore } from '../stores/panels.js'
import { imageList, renderAppMessage } from '../utils/appMessage.js'
import AppMessageImages from './AppMessageImages.vue'
import SessionFilterMenu from './SessionFilterMenu.vue'
import { termFontSize } from '../termFont.js'

const panels = usePanelsStore()
const emit = defineEmits(['session-picked', 'image-open'])
const historyOpen = ref(false)
const historyPanel = ref('')

function openHistory(panelId) {
  historyPanel.value = panelId
  historyOpen.value = true
}
function sessionOf(message) {
  return typeof message?.session === 'string' ? message.session.trim() : ''
}

// 各打开面板的可见消息 / 会话选项：筛选状态存在 panels store，每个面板独立。
const panelViews = computed(() => {
  const out = {}
  for (const panel of panels.openPanels) {
    const list = panels.messages[panel.id] || []
    const filter = typeof panels.sessionFilters?.[panel.id] === 'string'
      ? panels.sessionFilters[panel.id].trim()
      : ''
    const sessions = []
    const seen = new Set()
    for (const message of list) {
      const sid = sessionOf(message)
      if (!sid || seen.has(sid)) continue
      seen.add(sid)
      sessions.push(sid)
    }
    const visible = filter ? list.filter((message) => sessionOf(message) === filter) : list
    out[panel.id] = { list, filter, sessions, visible }
  }
  return out
})

function onSessionFilter(panelId, value) {
  panels.setSessionFilter(panelId, value)
  stickToTop.set(panelId, true)
  void nextTick(() => {
    const element = messageElements.get(panelId)
    if (element) element.scrollTop = 0
  })
}

const panelElements = new Map()
// 滚动容器与「是否贴顶」状态：贴顶时新消息到达保持顶部，用户下滚则不打断（L7）
const messageElements = new Map()
const stickToTop = new Map()
const MIN_PANEL_HEIGHT = 60
let resizePanels = () => {}
const clampWidth = () => panels.setWidth(panels.width)
onMounted(() => {
  clampWidth()
  window.addEventListener('resize', clampWidth)
})
onBeforeUnmount(() => window.removeEventListener('resize', clampWidth))

function setPanelElement(id, element) {
  if (element) panelElements.set(id, element)
  else panelElements.delete(id)
}

function setMessageElement(id, element) {
  if (element) {
    messageElements.set(id, element)
    // 只在首次挂上时初始化为贴顶：函数 ref 每次重渲染都会被重新调用，
    // 无条件写 true 会把「用户已下滚」冲掉，导致新消息打断阅读。
    if (!stickToTop.has(id)) stickToTop.set(id, true)
  } else {
    messageElements.delete(id)
    // 不清 stickToTop：面板关掉再打开时仍记得用户上次是否贴顶
  }
}

function isAtTop(element) {
  return element.scrollTop <= 8
}

function onMessageScroll(id) {
  const element = messageElements.get(id)
  if (element) stickToTop.set(id, isAtTop(element))
}

// 点击消息：图片区域 → 打开页内原尺寸预览；非图片区域 → 跳转到来源会话。
// 拖动选中文字后浏览器仍可能派发 click，此时按选区非空忽略，避免误跳会话。
function onMessageClick(event, message) {
  const target = event?.target
  if (!target) return
  const imageGroup = typeof target.closest === 'function'
    ? target.closest('[data-testid="app-message-image-group"]')
    : null
  if (imageGroup) {
    if (target.tagName === 'IMG') {
      const src = target.getAttribute('src') || ''
      if (src) emit('image-open', { src, alt: target.getAttribute('alt') || '' })
    }
    return
  }
  const selection = typeof window !== 'undefined' && typeof window.getSelection === 'function'
    ? window.getSelection()
    : null
  if (selection && String(selection).trim()) return
  const sessionId = typeof message?.session === 'string' ? message.session.trim() : ''
  if (!sessionId) return
  emit('session-picked', sessionId)
}

// 以「每个打开面板的第一条消息」为探针：appendMessage 一定换新对象，
// 即使撞到 200 条上限（头插 + 截尾后长度不变）也能触发一次更新。
// flush:'post' 让回调跑在 DOM 补丁之后，无需再 await nextTick。
watch(
  () => panels.openPanels.map((p) => {
    const view = panelViews.value[p.id]
    const first = view?.visible?.[0]
    return first ? `${first.id}:${view.filter}` : `none:${view?.filter || ''}`
  }),
  () => {
    for (const [id, element] of messageElements) {
      if (stickToTop.get(id)) element.scrollTop = 0
    }
  },
  { flush: 'post' },
)

async function activatePanel(id) {
  panels.openPanel(id)
  if (panels.collapsed) panels.setCollapsed(false)
  await nextTick()
  panelElements.get(id)?.scrollIntoView({ block: 'nearest' })
}

function panelStyle(panel) {
  const size = panels.panelSizes[panel.id]
  return size ? { flex: `0 0 ${size}px` } : { flex: '1 1 0px' }
}

function startResize(aboveId, belowId) {
  const above = panelElements.get(aboveId)
  const below = panelElements.get(belowId)
  if (!above || !below) return

  const startAbove = above.offsetHeight
  const startBelow = below.offsetHeight
  panels.setPanelSize(aboveId, startAbove)
  panels.setPanelSize(belowId, startBelow)

  let delta = 0
  resizePanels = (increment) => {
    delta += increment
    let newAbove = startAbove + delta
    let newBelow = startBelow - delta
    if (newAbove < MIN_PANEL_HEIGHT) {
      newBelow += newAbove - MIN_PANEL_HEIGHT
      newAbove = MIN_PANEL_HEIGHT
    }
    if (newBelow < MIN_PANEL_HEIGHT) {
      newAbove += newBelow - MIN_PANEL_HEIGHT
      newBelow = MIN_PANEL_HEIGHT
    }
    panels.setPanelSize(aboveId, Math.round(newAbove))
    panels.setPanelSize(belowId, Math.round(newBelow))
  }
}
</script>

<template>
  <div class="flex h-full min-h-0">
    <Splitter
      v-if="!panels.collapsed"
      data-testid="sidebar-splitter"
      @delta="panels.setWidth(panels.width - $event)"
    />
    <div
      data-testid="panel-content"
      class="flex min-h-0 flex-col overflow-hidden"
      :style="{ width: panels.collapsed ? '0px' : panels.width + 'px' }"
      :inert="panels.collapsed"
    >
      <template v-for="(p, i) in panels.openPanels" :key="p.id">
        <section
          :ref="element => setPanelElement(p.id, element)"
          :data-testid="`panel-${p.id}`"
          class="flex min-h-0 flex-col"
          :style="panelStyle(p)"
        >
          <!--
            边框颜色必须分边写（border-b-* / border-l-*）：Tailwind 把全边的颜色类
            排在分边颜色类之后，同一元素上混用会让未激活标题栏的下边框被整条盖成透明。
          -->
          <header
            class="flex shrink-0 items-center gap-2 border-b border-b-[#3c3c3c] border-l-2 px-2 py-1"
            :class="panels.activeId === p.id ? 'border-l-[#007acc] bg-[var(--pymud-window-selected)]' : 'border-l-transparent bg-[var(--pymud-window-bg)]'"
          >
            <span class="flex min-w-0 items-center gap-2">
              <span class="min-w-0 truncate pymud-ui-text-sm text-[var(--pymud-ui-fg)]" :title="p.title">{{ p.title }}</span>
              <span class="shrink-0 pymud-ui-text-2xs text-[var(--pymud-ui-dim)]">{{ p.id }}</span>
            </span>
            <div class="ml-auto flex shrink-0 items-center gap-1">
              <SessionFilterMenu
                :model-value="panelViews[p.id]?.filter || ''"
                :sessions="panelViews[p.id]?.sessions || []"
                :test-id="`panel-session-filter-${p.id}`"
                :title="`按会话筛选：${p.title}`"
                @update:model-value="onSessionFilter(p.id, $event)"
              />
              <button
                type="button"
                class="shrink-0 px-1 text-[var(--pymud-ui-dim)] hover:text-[var(--pymud-ui-fg)]"
                title="查看历史"
                :aria-label="`查看历史：${p.title}`"
                :data-testid="`panel-history-${p.id}`"
                @click="openHistory(p.id)"
              >历史</button>
              <button
                type="button"
                class="shrink-0 px-1 text-[var(--pymud-ui-dim)] hover:text-[var(--pymud-ui-fg)]"
                title="关闭面板"
                :aria-label="`关闭面板：${p.title}`"
                @click="panels.closePanel(p.id)"
              >✕</button>
            </div>
          </header>
          <!--
            消息正文的字号跟随「视图 → 字号」（原来这里写死 text-[12px]）；
            字体不再跟随终端字体，使用主页面系统 UI 字体栈。
          -->
          <div
            :ref="element => setMessageElement(p.id, element)"
            class="min-h-0 flex-1 overflow-y-auto p-2 whitespace-pre-wrap"
            :style="{ fontSize: `${termFontSize}px` }"
            :data-testid="`panel-messages-${p.id}`"
            @scroll="onMessageScroll(p.id)"
          >
            <div
              v-for="message in (panelViews[p.id]?.visible || [])"
              :key="message.id"
              class="mb-1 break-words"
              :class="message?.session ? 'cursor-pointer' : ''"
              :title="message?.session ? '点击跳转到来源会话' : undefined"
              data-testid="panel-message"
              @click="onMessageClick($event, message)"
            >
              <div v-html="renderAppMessage(message)" />
              <AppMessageImages :images="imageList(message?.img)" />
            </div>
            <p
              v-if="!(panelViews[p.id]?.visible || []).length"
              class="text-[var(--pymud-ui-dim)]"
              data-testid="panel-empty"
            >{{ (panelViews[p.id]?.list || []).length ? '该会话暂无消息' : '（暂无消息）' }}</p>
          </div>
        </section>
        <Splitter
          v-if="i < panels.openPanels.length - 1"
          orientation="h"
          :data-testid="`panel-splitter-${p.id}`"
          @start="startResize(p.id, panels.openPanels[i + 1].id)"
          @delta="resizePanels($event)"
        />
      </template>
      <p v-if="!panels.openPanels.length" class="p-3 text-[var(--pymud-ui-dim)]">（没有打开的面板）</p>
    </div>
    <div
      data-testid="panel-activity"
      class="pymud-ui-rail-width flex shrink-0 flex-col border-l border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)]"
    >
      <!--
        活动条文字 = 整串横排文字旋转 90°，而不是「中文一个字一行」的竖写：
        text-orientation: sideways 负责旋转（顺时针），rotate-180 再翻成逆时针，
        于是读的时候向左转头，与 Excel 列标题的观感一致。
        CSS 里的 sideways-left 正是这个语义值，但浏览器尚未普遍支持（实测本机
        Chromium 回退成 mixed），所以用 rotate-180 兜。
      -->
      <button
        v-for="p in panels.panels"
        :key="p.id"
        type="button"
        :data-testid="`panel-button-${p.id}`"
        class="shrink-0 whitespace-nowrap px-1 py-3 leading-none [writing-mode:vertical-rl] [text-orientation:sideways] rotate-180"
        :class="panels.activeId === p.id ? 'bg-[var(--pymud-window-selected)] text-[var(--pymud-ui-fg)]' : 'text-[var(--pymud-ui-dim)] hover:text-[var(--pymud-ui-fg)]'"
        :title="p.title"
        :aria-pressed="panels.activeId === p.id"
        @click="activatePanel(p.id)"
      >{{ p.short }}</button>
      <button
        type="button"
        class="mt-auto shrink-0 whitespace-nowrap px-1 py-3 leading-none text-[var(--pymud-ui-dim)] hover:text-[var(--pymud-ui-fg)] [writing-mode:vertical-rl] [text-orientation:sideways] rotate-180"
        :title="panels.collapsed ? '展开侧栏' : '收起侧栏'"
        :aria-expanded="!panels.collapsed"
        @click="panels.toggleCollapse()"
      >{{ panels.collapsed ? '展开' : '收起' }}</button>
    </div>
    <BroadcastHistoryDialog
      v-model="historyOpen"
      :panel="historyPanel"
      @session-picked="emit('session-picked', $event)"
      @image-open="emit('image-open', $event)"
    />
  </div>
</template>
