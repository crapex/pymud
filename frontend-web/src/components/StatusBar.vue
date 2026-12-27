<script setup>
// 底部状态栏：WS 传输状态 + 当前会话 + 本地时间 + 常驻登录态。
//
// 登录态常驻显示（2026-10-06）：登录入口只藏在「服务」菜单里，登录成功后
// 界面无任何反馈，用户不知道自己是否已登录。这里做唯一常驻出口（日志页下也在）。
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useAuthStore } from '../stores/auth.js'
import { useSessionStore } from '../stores/session.js'
import { useConfigStore } from '../stores/config.js'
import { useResourceStore } from '../stores/resource.js'
import { useMudSocket } from '../composables/useMudSocket.js'
import { backendLabel } from '../api/backend.js'
import {
  MEMORY_TOOLTIP,
  cpuTooltip,
  formatCpu,
  formatMemory,
} from '../utils/resourceFormat.js'

const emit = defineEmits(['login', 'logout'])

const store = useSessionStore()
const auth = useAuthStore()
const config = useConfigStore()
const resource = useResourceStore()
const { sendClientSetting, sendSessionIgnore } = useMudSocket()

const verbatimOn = computed(() => config.verbatim)
const activeSession = computed(() =>
  store.activeSessionId ? store.eachSession[store.activeSessionId] || null : null,
)
const ignoreOn = computed(() => activeSession.value?.ignore === true)
const ignoreText = computed(() =>
  !store.activeSessionId ? '--' : ignoreOn.value ? '开' : '关',
)
const verbatimTitle = computed(
  () =>
    `原样发送：${verbatimOn.value ? '开' : '关'}（仅命令行输入；不解析命令 / 变量，点击切换）`,
)
const ignoreTitle = computed(() =>
  store.activeSessionId
    ? `当前会话全局触发禁用：${ignoreText.value}（点击切换）`
    : '当前没有活动会话（全局触发禁用不可用）',
)

function toggleVerbatim() {
  sendClientSetting('verbatim', !verbatimOn.value)
}

function toggleIgnore() {
  if (!store.activeSessionId) return
  sendSessionIgnore(store.activeSessionId, !ignoreOn.value)
}

const cpuText = computed(() =>
  formatCpu(resource.cpuPercent, resource.cpuCount),
)
const memoryText = computed(() => formatMemory(resource.rssBytes))
const cpuTitle = computed(() =>
  cpuTooltip(resource.cpuPercent, resource.cpuCount),
)
// access 是内存态（刷新即丢），refresh 是持久态；任一存在即视为已登录，
// 与菜单项 isLoggedIn 的判定口径一致。
const isLoggedIn = computed(() => !!(auth.access || auth.refresh))
// 依赖 auth 令牌变化触发重算（切换后端登录后立刻刷新地址显示）。
const authBackendLabel = computed(() => {
  void auth.access
  void auth.refresh
  return backendLabel()
})
const authTitle = computed(() => `当前登录后端：${authBackendLabel.value}`)

const now = ref('')
let timer = null

function tick() {
  now.value = new Date().toLocaleString('zh-CN', { hour12: false })
}

onMounted(() => {
  tick()
  timer = setInterval(tick, 1000)
})
onBeforeUnmount(() => clearInterval(timer))
</script>

<template>
  <div
    class="pymud-ui-status-height flex items-center gap-4 border-t border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-3 pymud-ui-text-sm text-[var(--pymud-ui-fg)]"
  >
    <!--
      底色与前景跟着终端主题走（概览表、右侧面板同理）：
      状态栏原来是一块固定蓝底 + 白字，换成浅色终端主题后会和界面打架，
      所以整条改成「主题背景 + 主题前景」，按钮描边用前景色派生的 line。
    -->
    <span>WS: {{ store.wsStatus }}</span>
    <button
      type="button"
      data-testid="status-verbatim"
      class="border border-[var(--pymud-window-line)] px-2 hover:bg-[var(--pymud-window-hover)]"
      :aria-pressed="verbatimOn ? 'true' : 'false'"
      :title="verbatimTitle"
      @click="toggleVerbatim"
    >
      原样发送: {{ verbatimOn ? '开' : '关' }}
    </button>
    <span>会话: {{ store.activeSessionId || '—' }}</span>
    <button
      type="button"
      data-testid="status-ignore"
      class="border border-[var(--pymud-window-line)] px-2 hover:bg-[var(--pymud-window-hover)] disabled:cursor-default disabled:opacity-50"
      :disabled="!store.activeSessionId"
      :aria-pressed="ignoreOn ? 'true' : 'false'"
      :title="ignoreTitle"
      @click="toggleIgnore"
    >
      全局触发禁用: {{ ignoreText }}
    </button>
    <span
      v-if="isLoggedIn"
      data-testid="status-auth"
      :title="authTitle"
    >已登录 · {{ authBackendLabel }}</span>
    <button
      v-else
      data-testid="status-login"
      class="border border-[var(--pymud-window-line)] px-2 hover:bg-[var(--pymud-window-hover)]"
      @click="emit('login')"
    >
      未登录 · 点击登录
    </button>
    <button
      v-if="isLoggedIn"
      data-testid="status-logout"
      class="border border-[var(--pymud-window-line)] px-2 hover:bg-[var(--pymud-window-hover)]"
      @click="emit('logout')"
    >
      退出
    </button>
    <span
      class="ml-auto inline-flex items-center gap-1"
      data-testid="status-cpu-wrap"
      :title="cpuTitle"
      :aria-label="cpuTitle"
    >
      <svg
        data-testid="status-cpu-icon"
        viewBox="0 0 24 24"
        width="14"
        height="14"
        fill="none"
        stroke="currentColor"
        stroke-width="1.8"
        stroke-linecap="round"
        stroke-linejoin="round"
        class="shrink-0"
        aria-hidden="true"
      >
        <rect x="6" y="6" width="12" height="12" rx="1.5" />
        <rect x="9.5" y="9.5" width="5" height="5" rx="0.5" />
        <path d="M9 3v3M15 3v3M9 18v3M15 18v3M3 9h3M3 15h3M18 9h3M18 15h3" />
      </svg>
      <span data-testid="status-cpu">{{ cpuText }}</span>
    </span>
    <span
      class="inline-flex items-center gap-1"
      data-testid="status-mem-wrap"
      :title="MEMORY_TOOLTIP"
      :aria-label="MEMORY_TOOLTIP"
    >
      <svg
        data-testid="status-mem-icon"
        viewBox="0 0 24 24"
        width="14"
        height="14"
        fill="none"
        stroke="currentColor"
        stroke-width="1.8"
        stroke-linecap="round"
        stroke-linejoin="round"
        class="shrink-0"
        aria-hidden="true"
      >
        <rect x="3" y="7" width="18" height="10" rx="1.5" />
        <path d="M7 7V5M11 7V5M15 7V5M7 19v-2M11 19v-2M15 19v-2" />
        <rect x="6.5" y="10" width="3" height="4" rx="0.5" />
        <rect x="11" y="10" width="3" height="4" rx="0.5" />
        <rect x="15.5" y="10" width="2" height="4" rx="0.5" />
      </svg>
      <span data-testid="status-mem">{{ memoryText }}</span>
    </span>
    <span>{{ now }}</span>
  </div>
</template>
