// vitest 配置（frontend-web，默认前端）。
//
// 前端测试配置：覆盖 `.test.ts`（终端渲染与核心测试为 TypeScript）；
// cacheDir 独立 —— 不与 vite dev 抢同一份依赖预构建。
import { defineConfig } from 'vitest/config'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  cacheDir: 'node_modules/.vite-vitest',
  plugins: [vue()],
  test: {
    environment: 'happy-dom',
    globals: true,
    include: [
      'tests/**/*.test.{js,ts,mjs}',
      'tests/**/*.spec.{js,ts,mjs}',
      'src/**/*.{test,spec}.{js,ts}',
    ],
    css: true,
    setupFiles: ['tests/setup/canvasStub.js', 'tests/setup/elementPlus.js'],
    server: {
      deps: {
        // element-plus 必须 inline：走 Node 原生 ESM 时 interop 会坏，
        // el-form 校验静默失效（见旧前端 vitest.config.js 的同款注释）。
        inline: ['element-plus'],
      },
    },
  },
})
