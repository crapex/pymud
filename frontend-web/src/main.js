import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import 'element-plus/theme-chalk/dark/css-vars.css'
import '@xterm/xterm/css/xterm.css'
import './fonts.css'
import './style.css'

import App from './App.vue'
import { router } from './router/index.js'
import { useAuthStore } from './stores/auth.js'
import { MONO_FONT_STACK } from './fonts.js'

// 把等宽字体栈注入 CSS 变量，让 DOM 侧与 xterm.js 用同一份定义（见 src/fonts.js 注释）。
document.documentElement.style.setProperty('--font-mono', MONO_FONT_STACK)

const app = createApp(App)
app.use(createPinia())
app.use(ElementPlus)
app.use(router)
useAuthStore().initFromStorage()
app.mount('#app')
