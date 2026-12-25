<script setup>
// 应用外壳：路由出口 + 全局亮暗档位。
// 网页标题在挂载后同步一次（应用名大写 + 后端版本号，见 appTitle.js）。
//
// 全局亮暗档位：终端主题的亮暗决定 <html> 上的 dark 类 → Element Plus 的整套
// 变量随之切换（EP 的弹层 teleport 到 body，只有全局切才覆盖得到）。
// 编辑器页不含 EP 组件，那页保持原样（见 composables/useThemeMode.js）。
import { onMounted } from 'vue'
import { syncAppTitle } from './appTitle.js'
import { useConfigStore } from './stores/config.js'
import { useThemeMode } from './composables/useThemeMode.js'

const config = useConfigStore()
useThemeMode()

onMounted(() => {
  void syncAppTitle()
  // 亮暗档位依赖 terminal.theme —— 任何页面都要拿到它（主题是服务端全局的，
  // 换客户端也要跟着变）。loadStyles 自带去重，与各页面自己的调用不冲突。
  void config.loadStyles()
})
</script>

<template>
  <RouterView />
</template>
