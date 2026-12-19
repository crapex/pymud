import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// dev 期双端口：vite 5173 反代 /api + /ws 到 FastAPI 8000；prod 期全部走 FastAPI（static_spa 挂 dist）。
//
// ⚠️ WS 代理的坑（2026-10-25 修复）：vite 匹配 upgrade 请求时按 context 的**声明顺序**
// 遍历，并用 `url.startsWith(context)` 判定。业务 WS 端点在 /api/v1/pymud/ws 下，
// 若 /api 规则不带 ws 能力，它会先于 /ws 命中并被当成普通 HTTP 处理 → upgrade 请求
// 被静默丢弃，前端表现为「WS 永远连不上后端」（直连 8000 正常，经 5173 挂死）。
// 因此 /api 规则必须开 ws: true；/ws 规则保留给框架自带端点（如 /ws/files-events）。
export default defineConfig(({ mode }) => {
  // 后端地址可用 PYMUD_API_TARGET 覆盖（如后端跑在别的端口/host）。
  const apiTarget = process.env.PYMUD_API_TARGET || 'http://127.0.0.1:8000'

  return {
    plugins: [vue()],
    server: {
      host: '127.0.0.1',
      port: 5173,
      proxy: {
        // REST 与业务 WS（/api/v1/pymud/ws）共用同一前缀 → 必须 ws: true。
        '/api': { target: apiTarget, changeOrigin: true, ws: true },
        // 框架自带 WS 端点（如 /ws/files-events）。
        '/ws': { target: apiTarget, changeOrigin: true, ws: true },
        // 字体文件（FontFace url(/fonts/default/xxx.ttf)）：dev 期也必须落到后端，
        // 否则被 Vite SPA 兜底接走 → face.load() reject → 所有字体「加载失败」。
        // 与 /api、/ws 前缀不重叠，放最后即可（WS 升级按 context 声明顺序遍历，见文件头注释）。
        '/fonts': { target: apiTarget, changeOrigin: true },
        // 帮助站点（/help）：本地模式 backendBase() 为空，菜单拼 /help/ 落在 Vite origin；
        // dev 期必须转发到 FastAPI（8000）才拿得到挂载的 Sphinx 文档。
        '/help': { target: apiTarget, changeOrigin: true, ws: false },
      },
    },
    build: {
      outDir: 'dist',
      emptyOutDir: true,
      // debug 模式产出 source map：构建产物在浏览器 DevTools 里可回溯到原始 .vue/.js 源码，
      // 便于「用 FastAPI 托管的 dist 做前后端联调」时仍能断点调试。
      sourcemap: mode === 'debug',
    },
  }
})
