<script setup>
// 底部状态栏：WS 传输状态 + 当前会话 + 本地时间 + 常驻登录态。
//
// 登录态常驻显示（2026-10-06）：登录入口只藏在「服务」菜单里，登录成功后
// 界面无任何反馈，用户不知道自己是否已登录。这里做唯一常驻出口（日志页下也在）。
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useAuthStore } from '../stores/auth.js'
import { useSessionStore } from '../stores/session.js'

const emit = defineEmits(['login', 'logout'])

const store = useSessionStore()
const auth = useAuthStore()
// access 是内存态（刷新即丢），refresh 是持久态；任一存在即视为已登录，
// 与菜单项 isLoggedIn 的判定口径一致。
const isLoggedIn = computed(() => !!(auth.access || auth.refresh))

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
    <span>会话: {{ store.activeSessionId || '—' }}</span>
    <span v-if="isLoggedIn" data-testid="status-auth">已登录</span>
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
    <span class="ml-auto">{{ now }}</span>
  </div>
</template>
