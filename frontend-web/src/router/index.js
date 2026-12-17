// 路由：/ → 主页面，/editor → 脚本编辑器，/config → 配置页，/replay → 日志回放。
// 未匹配路径 redirect 到 '/'——不给 '/' 本身配 redirect，否则成环。
import { createRouter, createWebHistory } from 'vue-router'
import Home from '../views/Home.vue'
import { applyRouteTitle } from '../appTitle.js'

export const routes = [
  { path: '/', name: 'home', component: Home },
  { path: '/editor', name: 'editor', component: () => import('../views/EditorView.vue'), meta: { title: '脚本编辑器' } },
  { path: '/config', name: 'config', component: () => import('../views/ConfigView.vue'), meta: { title: '配置' } },
  { path: '/replay', name: 'replay', component: () => import('../views/ReplayView.vue'), meta: { title: '日志回放' } },
  { path: '/:pathMatch(.*)*', redirect: '/' },
]

export const router = createRouter({ history: createWebHistory(), routes })

// 独立页面标题带上前缀（如「配置 - PYMUD - 0.27.dev+80」）；回放页会再按会话名细化。
router.afterEach((to) => {
  applyRouteTitle(to)
})
