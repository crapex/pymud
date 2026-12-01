// vitest 配置：happy-dom 环境 + 复用 vue 插件（SFC 单测）。
// include 同时覆盖 tests/ 与 src/ 下就近的 spec。
import { defineConfig } from 'vitest/config'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  // ⚠️ 必须与 vite dev 的缓存目录隔离（2026-11-30 修复）。
  // vitest 不设 cacheDir 时会继承 vite 默认的 node_modules/.vite，于是每跑一次
  // `npx vitest run` 就与**运行中的 dev 进程**抢同一份依赖预构建：dev 的 deps/
  // 被清掉、只留下 deps_temp_* 残骸（实测 140 个，跨 11-29/11-30 两天）。
  // 后果：dev 对 @codemirror/* 返回 504 且 MIME 为空 → 浏览器拦截该模块 →
  // /editor 的懒加载 chunk 失败 → Vue 渲染空节点 → 整页黑屏。
  // （Home 不用 codemirror、生产是打包产物，所以两者都正常 —— 只有 dev 的 /editor 中招。）
  // 回归测试见 tests/config/viteCacheDir.spec.js。
  cacheDir: 'node_modules/.vite-vitest',
  plugins: [vue()],
  test: {
    environment: 'happy-dom',
    globals: true,
    include: ['tests/**/*.spec.{js,mjs}', 'src/**/*.{test,spec}.{js,mjs}'],
    // SFC 的 <style scoped> 需要注入 document，getComputedStyle 才能算出真实样式（如全局活动标签的蓝线）
    css: true,
    // happy-dom 的 getContext('2d') 返回 null → CanvasAddon 激活即抛错并回退 DOM renderer，
    // 于是所有 XtermView 相关测试都测不到 canvas 路径。全局 stub 一个最小 2D context。
    setupFiles: ['tests/setup/canvasStub.js'],
  },
})
