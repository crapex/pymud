<script setup>
// 配置页（/config）：左分类 + 右内容 + 顶部搜索框。
//
// 数据源：GET /api/v1/pymud/config/schema（字段元数据树）。
// 写操作：POST /config/values（单键即时保存）、DELETE /config/value（删一项）、
//        POST /config/reload（重读文件）。
//
// 保存后后端会广播 mud.app.config.reload，各页面据此刷新——本页收到广播
// 也重新拉一次 schema，保证「页面上显示的就是生效中的」。
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'

import ConfigNode from '../components/config/ConfigNode.vue'
import ConfigSidebar from '../components/config/ConfigSidebar.vue'
import { filterSections, groupByCategory } from '../components/config/configTree.js'
import { useConfigStore } from '../stores/config.js'
import { restartServer } from '../api/lifecycle.js'

const store = useConfigStore()

const 关键词 = ref('')
const 当前分类 = ref('')
const 载入失败 = ref('')
// 改了「需重启」的字段后置位：顶部出现提示条 + 重启按钮
const 待重启 = ref(false)

const 全部段 = computed(() => store.sections)
const 过滤后段 = computed(() => filterSections(全部段.value, 关键词.value))
const 分组 = computed(() => groupByCategory(过滤后段.value))
const 分类列表 = computed(() => Object.keys(分组.value))
const 当前段列表 = computed(() => {
  if (!当前分类.value) return 过滤后段.value
  return 分组.value[当前分类.value] || []
})

const 元信息 = computed(() => store.configMeta)

async function 载入() {
  载入失败.value = ''
  const schema = await store.loadSchema(true)
  if (!schema) 载入失败.value = '配置加载失败：请确认已登录且后端可达'
}

async function 保存(路径, 值) {
  try {
    await store.saveValue(路径, 值)
    if (路径.startsWith('fastapi.')) 待重启.value = true
  } catch (err) {
    ElMessage.error(err?.message || '保存失败')
    // 失败后重新拉 schema：控件值回滚到后端的生效值
    await store.loadSchema(true)
  }
}

async function 删除(路径) {
  try {
    await store.removeValue(路径)
    ElMessage.success('已删除')
  } catch (err) {
    ElMessage.error(err?.message || '删除失败')
  }
}

async function 重新加载() {
  try {
    await store.reloadConfig()
    待重启.value = false
    ElMessage.success('配置已重新加载')
  } catch (err) {
    ElMessage.error(err?.message || '重新加载失败')
  }
}

async function 重启服务器() {
  try {
    await restartServer()
    ElMessage.success('服务端重启中，正在重连…')
  } catch (err) {
    ElMessage.error(err?.message || '重启失败')
  }
}

function 选分类(分类) {
  当前分类.value = 当前分类.value === 分类 ? '' : 分类
}

onMounted(() => {
  void 载入()
})
</script>

<template>
  <div class="config-view">
    <header class="config-view__top">
      <h1 class="config-view__title">PyMUD 设置</h1>
      <el-input
        v-model="关键词"
        class="config-view__search"
        placeholder="搜索配置项（名称 / 说明 / 路径）"
        clearable
      />
      <el-button @click="重新加载">重新加载</el-button>
    </header>

    <div v-if="待重启" class="config-view__notice">
      <span>服务器段的改动需要重启后生效。</span>
      <el-button size="small" type="warning" @click="重启服务器">重启服务器</el-button>
    </div>

    <div v-if="载入失败" class="config-view__error">{{ 载入失败 }}</div>

    <div class="config-view__body">
      <ConfigSidebar
        :sections="全部段"
        :active-category="当前分类"
        @select="选分类"
      />

      <main class="config-view__main">
        <p v-if="元信息 && 元信息.write_path" class="config-view__meta">
          配置文件：<code>{{ 元信息.write_path }}</code>
          <span class="config-view__meta-sep">·</span>
          格式：{{ 元信息.write_format }}
        </p>

        <section v-for="段 in 当前段列表" :key="段.path" class="config-view__section">
          <h2 class="config-view__section-title">{{ 段.label || 段.name }}</h2>
          <ConfigNode :node="段" @save="保存" @remove="删除" />
        </section>

        <p v-if="!当前段列表.length" class="config-view__empty">没有匹配的配置项</p>
      </main>
    </div>
  </div>
</template>

<style scoped>
.config-view {
  display: flex;
  flex-direction: column;
  height: 100vh;
  background: #1e1e1e;
  color: #cccccc;
}
.config-view__top {
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 12px 20px;
  border-bottom: 1px solid #2f2f2f;
  background: #252526;
}
.config-view__title {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  color: #ffffff;
}
.config-view__search {
  flex: 1;
  max-width: 420px;
}
.config-view__notice {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 8px 20px;
  background: #3a3320;
  color: #e0c060;
  font-size: 13px;
}
.config-view__error {
  padding: 8px 20px;
  background: #3a2222;
  color: #e88;
  font-size: 13px;
}
.config-view__body {
  display: flex;
  flex: 1;
  min-height: 0;
}
.config-view__main {
  flex: 1;
  min-width: 0;
  overflow-y: auto;
  padding: 12px 24px 40px;
}
.config-view__meta {
  margin: 0 0 12px;
  font-size: 12px;
  color: #6f6f6f;
}
.config-view__meta code {
  color: #9d9d9d;
}
.config-view__meta-sep {
  margin: 0 6px;
}
.config-view__section {
  margin-bottom: 24px;
}
.config-view__section-title {
  margin: 0 0 4px;
  font-size: 15px;
  font-weight: 600;
  color: #ffffff;
}
.config-view__empty {
  color: #8c8c8c;
  font-size: 13px;
}
</style>
