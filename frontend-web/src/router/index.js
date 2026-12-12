// 路由：/ → 主页面，/editor → 脚本编辑器，/config → 配置页。
// 未匹配路径 redirect 到 '/'——不给 '/' 本身配 redirect，否则成环。
import { createRouter, createWebHistory } from 'vue-router'
import Home from '../views/Home.vue'

export const routes = [
  { path: '/', name: 'home', component: Home },
  { path: '/editor', name: 'editor', component: () => import('../views/EditorView.vue') },
  { path: '/config', name: 'config', component: () => import('../views/ConfigView.vue') },
  { path: '/:pathMatch(.*)*', redirect: '/' },
]

export const router = createRouter({ history: createWebHistory(), routes })
