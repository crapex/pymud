<script setup>
// 底部状态栏：WS 传输状态 + 当前会话 + 本地时间 + 常驻登录态 + 资源指标。
//
// 登录态常驻显示（2026-10-06）：登录入口只藏在「服务」菜单里，登录成功后，
// 界面无任何反馈，用户不知道自己是否已登录。这里做唯一常驻出口（日志页下也在）。
//
// 窄屏自适应（2026-12-29）：根节点强制单行不折行，按实际可用宽度在
// full / compact / minimal 三档之间自动降级（详见 utils/statusBarFormat.js）；
// 极简档隐藏活动会话与退出按钮（退出仍在「系统 → 账号 → 退出登录」）。
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useAuthStore } from '../stores/auth.js'
import { useSessionStore } from '../stores/session.js'
import { useConfigStore } from '../stores/config.js'
import { useResourceStore } from '../stores/resource.js'
import { useMudSocket } from '../composables/useMudSocket.js'
import { backendLabel } from '../api/backend.js'
import { fetchConnections } from '../api/connections.js'
import { termFontSize } from '../termFont.js'
import {
  MEMORY_TOOLTIP,
  cpuTooltip,
  formatConnectionsHint,
  formatWsClients,
} from '../utils/resourceFormat.js'
import {
  formatStatusAuth,
  formatStatusCpu,
  formatStatusIgnore,
  formatStatusMemory,
  formatStatusSession,
  formatStatusTime,
  formatStatusVerbatim,
  formatStatusWsPrefix,
  wsIndicatorClass,
  wsIndicatorGlyph,
  nextHigherStatusBarTier,
  nextLowerStatusBarTier,
} from '../utils/statusBarFormat.js'

const emit = defineEmits(['login', 'logout'])

const store = useSessionStore()
const auth = useAuthStore()
const config = useConfigStore()
const resource = useResourceStore()
const { sendClientSetting, sendSessionIgnore } = useMudSocket()

const rootRef = ref(null)
const tier = ref('full')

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

const wsClientsText = computed(() => formatWsClients(resource.wsClientCount))
// 连接数 hover hint：鼠标移入时按需拉取当前连接列表（只读端点）
const connectionList = ref(null)
const wsClientsTitle = computed(() => formatConnectionsHint(connectionList.value))
async function refreshConnectionHint() {
  if (!isLoggedIn.value) {
    connectionList.value = null
    return
  }
  try {
    const data = await fetchConnections()
    connectionList.value = Array.isArray(data?.connections) ? data.connections : []
  } catch {
    connectionList.value = null
  }
}
const cpuText = computed(() =>
  formatStatusCpu(resource.cpuPercent, resource.cpuCount, tier.value),
)
const memoryText = computed(() =>
  formatStatusMemory(resource.rssBytes, tier.value),
)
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

// WS 状态统一用指示灯（○）表示：open 绿 / connecting 黄 / closed 红 / 未知空心；
// 完整档带 `WS: ` 前缀，紧凑 / 极简只留指示灯
const wsDotClass = computed(() => wsIndicatorClass(store.wsStatus))
const wsGlyph = computed(() => wsIndicatorGlyph(store.wsStatus))
const wsPrefix = computed(() => formatStatusWsPrefix(tier.value))
const verbatimText = computed(() => formatStatusVerbatim(verbatimOn.value, tier.value))
const ignoreDisplayText = computed(() => formatStatusIgnore(ignoreText.value, tier.value))
const sessionText = computed(() =>
  formatStatusSession(store.activeSessionId, tier.value),
)
const authText = computed(() =>
  formatStatusAuth({
    isLoggedIn: isLoggedIn.value,
    backend: authBackendLabel.value,
    tier: tier.value,
  }),
)
const loginText = computed(() =>
  formatStatusAuth({ isLoggedIn: false, backend: authBackendLabel.value, tier: tier.value }),
)
const logoutVisible = computed(() => isLoggedIn.value && tier.value !== 'minimal')
const barSpacingClass = computed(() =>
  tier.value === 'full'
    ? 'gap-4 px-3'
    : tier.value === 'compact'
      ? 'gap-2 px-2'
      : 'gap-1 px-2',
)
const togglePadClass = computed(() => (tier.value === 'full' ? 'px-2' : 'px-1.5'))
const verbatimToneClass = computed(() => {
  if (tier.value === 'full') return ''
  return verbatimOn.value
    ? 'text-[var(--pymud-ui-success)]'
    : 'text-[var(--pymud-ui-dim)]'
})
const ignoreToneClass = computed(() => {
  if (tier.value === 'full') return ''
  return ignoreOn.value
    ? 'text-[var(--pymud-ui-warning)]'
    : 'text-[var(--pymud-ui-dim)]'
})

const nowDate = ref(new Date())
const timeText = computed(() => formatStatusTime(nowDate.value, tier.value))
const timeTitle = computed(() => formatStatusTime(nowDate.value, 'full'))

let timer = null
let resizeObserver = null
let fitSeq = 0

function tick() {
  nowDate.value = new Date()
}

/**
 * 按实际可用宽度选择内容档位：
 * - 溢出（scrollWidth > clientWidth）→ 降一档；
 * - 升档时要求至少 8px 余量 → 避免临界宽度来回抖动；
 * - 未测量到宽度（0，如首帧 / 测试环境）→ 保持完整档。
 */
async function fitTier() {
  const seq = ++fitSeq
  const el = rootRef.value
  if (!el) return
  const available = Number.isFinite(el.clientWidth) ? el.clientWidth : 0
  if (available <= 0) {
    if (tier.value !== 'full') tier.value = 'full'
    return
  }
  while (tier.value !== 'minimal' && el.scrollWidth > available + 1) {
    tier.value = nextLowerStatusBarTier(tier.value)
    await nextTick()
    if (seq !== fitSeq) return
  }
  while (tier.value !== 'full') {
    const previous = tier.value
    tier.value = nextHigherStatusBarTier(previous)
    await nextTick()
    if (seq !== fitSeq) return
    if (el.scrollWidth <= available - 8) {
      // 余量充足，保持升档并继续尝试更高档
      continue
    }
    tier.value = previous
    await nextTick()
    if (seq !== fitSeq) return
    break
  }
}

onMounted(() => {
  tick()
  timer = setInterval(tick, 1000)
  window.addEventListener('resize', fitTier)
  if (typeof ResizeObserver !== 'undefined') {
    resizeObserver = new ResizeObserver(() => {
      void fitTier()
    })
    if (rootRef.value) resizeObserver.observe(rootRef.value)
  }
  void fitTier()
})
onBeforeUnmount(() => {
  clearInterval(timer)
  window.removeEventListener('resize', fitTier)
  resizeObserver?.disconnect()
  resizeObserver = null
})

// 文本 / 资源 / 字号变化后重新评估档位（时间变化不触发，避免每秒重排）
watch(
  () => [
    store.wsStatus,
    store.activeSessionId,
    verbatimOn.value,
    ignoreOn.value,
    isLoggedIn.value,
    authBackendLabel.value,
    resource.wsClientCount,
    resource.cpuPercent,
    resource.cpuCount,
    resource.rssBytes,
    termFontSize.value,
  ],
  async () => {
    await nextTick()
    void fitTier()
  },
)
</script>

<template>
  <div
    ref="rootRef"
    data-testid="status-bar"
    :data-tier="tier"
    class="pymud-ui-status-height flex flex-nowrap items-center overflow-x-hidden whitespace-nowrap border-t border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] pymud-ui-text-sm text-[var(--pymud-ui-fg)]"
    :class="barSpacingClass"
  >
    <!--
      底色与前景跟着终端主题走（概览表、右侧面板同理）：
      状态栏原来是一块固定蓝底 + 白字，换成浅色终端主题后会和界面打架，
      所以整条改成「主题背景 + 主题前景」，按钮描边用前景色派生的 line。
    -->
    <span
      class="shrink-0 leading-none"
      data-testid="status-ws"
      :title="`WS: ${store.wsStatus}`"
      :aria-label="`WS: ${store.wsStatus}`"
      role="img"
    >
      <span v-if="wsPrefix" data-testid="status-ws-label">{{ wsPrefix }}</span><span data-testid="status-ws-dot" :class="wsDotClass">{{ wsGlyph }}</span>
    </span>
    <button
      type="button"
      data-testid="status-verbatim"
      class="shrink-0 whitespace-nowrap border border-[var(--pymud-window-line)] hover:bg-[var(--pymud-window-hover)]"
      :class="[togglePadClass, verbatimToneClass]"
      :aria-pressed="verbatimOn ? 'true' : 'false'"
      :aria-label="verbatimTitle"
      :title="verbatimTitle"
      @click="toggleVerbatim"
    >
      {{ verbatimText }}
    </button>
    <span
      v-if="sessionText !== null"
      data-testid="status-session"
      class="shrink-0"
      :class="tier === 'compact' ? 'inline-block max-w-[8rem] truncate align-bottom' : ''"
    >
      {{ sessionText }}
    </span>
    <button
      type="button"
      data-testid="status-ignore"
      class="shrink-0 whitespace-nowrap border border-[var(--pymud-window-line)] hover:bg-[var(--pymud-window-hover)] disabled:cursor-default disabled:opacity-50"
      :class="[togglePadClass, ignoreToneClass]"
      :disabled="!store.activeSessionId"
      :aria-pressed="ignoreOn ? 'true' : 'false'"
      :aria-label="ignoreTitle"
      :title="ignoreTitle"
      @click="toggleIgnore"
    >
      {{ ignoreDisplayText }}
    </button>
    <span
      v-if="isLoggedIn"
      class="shrink-0"
      data-testid="status-auth"
      :title="authTitle"
    >{{ authText }}</span>
    <button
      v-else
      data-testid="status-login"
      class="shrink-0 whitespace-nowrap border border-[var(--pymud-window-line)] hover:bg-[var(--pymud-window-hover)]"
      :class="togglePadClass"
      title="未登录 · 点击登录"
      @click="emit('login')"
    >
      {{ loginText }}
    </button>
    <button
      v-if="logoutVisible"
      data-testid="status-logout"
      class="shrink-0 whitespace-nowrap border border-[var(--pymud-window-line)] hover:bg-[var(--pymud-window-hover)]"
      :class="togglePadClass"
      @click="emit('logout')"
    >
      退出
    </button>
    <span
      class="ml-auto inline-flex shrink-0 items-center gap-1"
      data-testid="status-ws-clients-wrap"
      :title="wsClientsTitle"
      :aria-label="wsClientsTitle"
      @mouseenter="refreshConnectionHint"
      @focus="refreshConnectionHint"
    >
      <svg
        data-testid="status-ws-clients-icon"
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
        <circle cx="9" cy="8" r="3" />
        <path d="M3 20v-1a5 5 0 0 1 5-5h2a5 5 0 0 1 5 5v1" />
        <path d="M16 5.5a3 3 0 0 1 0 5.5" />
        <path d="M18 20v-1a5 5 0 0 0-2.5-4.3" />
      </svg>
      <span data-testid="status-ws-clients">{{ wsClientsText }}</span>
    </span>
    <span
      class="inline-flex shrink-0 items-center gap-1"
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
      class="inline-flex shrink-0 items-center gap-1"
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
    <span class="shrink-0" data-testid="status-time" :title="timeTitle">{{ timeText }}</span>
  </div>
</template>
