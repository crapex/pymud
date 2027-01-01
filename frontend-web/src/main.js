import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import 'element-plus/theme-chalk/dark/css-vars.css'
import './fonts.css'
import './style.css'

import App from './App.vue'
import { router } from './router/index.js'
import { useAuthStore } from './stores/auth.js'
import { MONO_FONT_STACK } from './fonts.js'
import { ensureDefaultFontLoaded, readStoredTermFont } from './termFont.js'
import { readStoredTermMetrics } from './termMetrics.js'

// 把等宽字体栈注入 CSS 变量，让 DOM 侧与 xterm.js 用同一份定义（见 src/fonts.js 注释）。
document.documentElement.style.setProperty('--font-mono', MONO_FONT_STACK)

// 终端排版偏好（字体 / 字号 / 行高 / 格宽倍数）在挂载前恢复 ——
// 挂在之后才恢复会先按默认值渲染一帧再跳变。
readStoredTermFont()
readStoredTermMetrics()
// 默认字体按当前 backendBase() 动态注册/加载（不等它，字体迟到后由组件重算格宽并重绘）。
void ensureDefaultFontLoaded()

const app = createApp(App)
app.use(createPinia())
app.use(ElementPlus)
app.use(router)

const auth = useAuthStore()
auth.initFromStorage()

// 刷新页面后本地只有 refresh、内存里没有 access：挂载前先静默换回 access。
// 否则 Home.onMounted 的 config / fonts / preset 一批请求会同时 401、同时刷新；
// 后端 refresh 严格轮转（用一次即吊销旧牌），并发刷新会互相吊销，
// 失败分支再把登录态清掉 —— 表现就是「刷新页面 / 聊天途中忽然退出登录」。
// 最多等 3 秒：后端不可达时不能让整页卡在启动阶段。bootstrap 是 single-flight，
// 即使超时后请求先到，也会复用同一次刷新而不是再发一次。
const BOOTSTRAP_TIMEOUT_MS = 3000

async function bootstrapAuth() {
  if (auth.access) return
  const run = (async () => {
    if (auth.refresh) {
      const ok = await auth.bootstrap()
      if (ok) return
    }
    // 无有效令牌时尝试本机免密登录：仅本机 loopback + 后端开启才会成功，失败静默回落登录页
    await auth.tryLocalLogin()
  })()
  await Promise.race([
    run,
    new Promise((resolve) => setTimeout(resolve, BOOTSTRAP_TIMEOUT_MS)),
  ])
}

bootstrapAuth()
  .catch((error) => console.warn('登录态静默续期失败：', error))
  .finally(() => app.mount('#app'))
