<script setup>
// 应用外壳：目前只放 RouterView。
// 网页标题在挂载后同步一次（应用名大写 + 后端版本号，见 appTitle.js）。
import { onMounted } from 'vue'
import { syncAppTitle } from './appTitle.js'

onMounted(() => {
  void syncAppTitle()
})
</script>

<template>
  <RouterView />
</template>
