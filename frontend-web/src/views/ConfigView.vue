<script setup>
// 配置页（/config）：左分类 + 右内容 + 顶部搜索框。
//
// 数据源：GET /api/v1/pymud/config/schema（字段元数据树）。
// 写操作：POST /config/values（单键即时保存）、DELETE /config/value（删一项）、
//        POST /config/reload（重读文件）。
//
// 页面**不硬编码任何具体配置项**——字段、分类、默认值、可写性全部来自 schema，
// 后续新增 / 删除 / 调整配置项不需要改前端。
//
// 保存后后端会广播 mud.app.config.reload，各页面据此刷新——本页收到广播
// 也重新拉一次 schema，保证「页面上显示的就是生效中的」。
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import ConfigAboutPanel from '../components/config/ConfigAboutPanel.vue'
import ConfigFormatConverter from '../components/config/ConfigFormatConverter.vue'
import ConfigNode from '../components/config/ConfigNode.vue'
import ConfigSidebar from '../components/config/ConfigSidebar.vue'
import { ABOUT_CATEGORY, filterSections, groupByCategory } from '../components/config/configTree.js'
import { formatTargets } from '../components/config/configFormat.js'
import { useConfigStore } from '../stores/config.js'
import { useThemeVars } from '../composables/useThemeVars.js'
import { restartServer } from '../api/lifecycle.js'

const store = useConfigStore()
// 主题变量挂在配置页根节点上：整页跟随终端主题的亮暗档位。
const themeVars = useThemeVars()

const keyword = ref('')
const currentCategory = ref('')
const loadError = ref('')
// 改了「需重启」的字段后置位：顶部出现提示条 + 重启按钮
const pendingRestart = ref(false)

const allSections = computed(() => store.sections)
const filteredSections = computed(() => filterSections(allSections.value, keyword.value))
const groups = computed(() => groupByCategory(filteredSections.value))
const categoryList = computed(() => Object.keys(groups.value))
// 「关于」是只读面板，不参与配置项的搜索过滤
const showAbout = computed(() => currentCategory.value === ABOUT_CATEGORY)
const currentSections = computed(() => {
  if (!currentCategory.value) return filteredSections.value
  if (showAbout.value) return []
  return groups.value[currentCategory.value] || []
})

const meta = computed(() => store.configMeta)

async function load() {
  loadError.value = ''
  const schema = await store.loadSchema(true)
  if (!schema) loadError.value = '配置加载失败：请确认已登录且后端可达'
}

async function save(path, value) {
  try {
    await store.saveValue(path, value)
    if (path.startsWith('fastapi.')) pendingRestart.value = true
  } catch (err) {
    ElMessage.error(err?.message || '保存失败')
    // 失败后重新拉 schema：控件值回滚到后端的生效值
    await store.loadSchema(true)
  }
}

async function remove(path) {
  try {
    await store.removeValue(path)
    ElMessage.success('已删除')
  } catch (err) {
    ElMessage.error(err?.message || '删除失败')
  }
}

async function reload() {
  try {
    await store.reloadConfig()
    pendingRestart.value = false
    ElMessage.success('配置已重新加载')
  } catch (err) {
    ElMessage.error(err?.message || '重新加载失败')
  }
}

async function restart() {
  try {
    await restartServer()
    ElMessage.success('服务端重启中，正在重连…')
  } catch (err) {
    ElMessage.error(err?.message || '重启失败')
  }
}

async function convertFormat(format) {
  const target = formatTargets(meta.value).find((item) => item.format === format)
  const filename = target?.filename || format
  try {
    await ElMessageBox.confirm(
      `将把配置文件转换为 ${filename}。所有配置保持不变，原格式配置文件将被移除，后续保存将写入 ${filename}。`,
      '转换配置文件格式',
      { type: 'warning', confirmButtonText: '转换', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await store.convertFormat(format)
    ElMessage.success(`已转换为 ${filename}`)
  } catch (err) {
    ElMessage.error(err?.message || '格式转换失败')
  }
}

function selectCategory(category) {
  // 「关于」不是配置分类：再点一次不取消（它没有「全部配置项」那个视图）
  if (category === ABOUT_CATEGORY) {
    currentCategory.value = ABOUT_CATEGORY
    // 搜索框只对配置项有意义——进「关于」时清掉，避免留下看不见的过滤条件
    keyword.value = ''
    return
  }
  currentCategory.value = currentCategory.value === category ? '' : category
}

onMounted(() => {
  void load()
})
</script>

<template>
  <div :style="themeVars" class="config-view">
    <header class="config-view__top">
      <h1 class="config-view__title">PyMUD 设置</h1>
      <el-input
        v-model="keyword"
        class="config-view__search"
        placeholder="搜索配置项（名称 / 说明 / 路径）"
        clearable
      />
      <el-button @click="reload">重新加载</el-button>
    </header>

    <div v-if="pendingRestart" class="config-view__notice">
      <span>服务器段的改动需要重启后生效。</span>
      <el-button size="small" type="warning" @click="restart">重启服务器</el-button>
    </div>

    <div v-if="loadError" class="config-view__error">{{ loadError }}</div>

    <div class="config-view__body">
      <ConfigSidebar
        :sections="allSections"
        :active-category="currentCategory"
        @select="selectCategory"
      />

      <main class="config-view__main">
        <div v-if="meta && meta.write_path" class="config-view__meta-row">
          <p class="config-view__meta">
            配置文件：<code>{{ meta.write_path }}</code>
            <span class="config-view__meta-sep">·</span>
            格式：{{ meta.write_format }}
          </p>
          <ConfigFormatConverter :meta="meta" @convert="convertFormat" />
        </div>

        <ConfigAboutPanel v-if="showAbout" />

        <template v-else>
          <section v-for="section in currentSections" :key="section.path" class="config-view__section">
            <h2 class="config-view__section-title">{{ section.label || section.name }}</h2>
            <ConfigNode :node="section" :with-title="false" @save="save" @remove="remove" />
          </section>

          <p v-if="!currentSections.length" class="config-view__empty">没有匹配的配置项</p>
        </template>
      </main>
    </div>
  </div>
</template>

<style scoped>
.config-view {
  display: flex;
  flex-direction: column;
  height: 100vh;
  background: var(--pymud-window-bg);
  color: var(--pymud-ui-fg);
}
.config-view__top {
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 12px 20px;
  border-bottom: 1px solid var(--pymud-ui-border);
  background: var(--pymud-ui-surface);
}
.config-view__title {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  color: var(--pymud-ui-fg-strong);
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
  background: var(--pymud-ui-warning-bg);
  color: var(--pymud-ui-warning);
  font-size: 13px;
}
.config-view__error {
  padding: 8px 20px;
  background: var(--pymud-ui-danger-bg);
  color: var(--pymud-ui-danger);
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
.config-view__meta-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
  margin: 0 0 12px;
}
.config-view__meta {
  margin: 0;
  font-size: 12px;
  color: var(--pymud-ui-dim);
}
.config-view__meta code {
  color: var(--pymud-ui-dim-2);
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
  color: var(--pymud-ui-fg-strong);
}
.config-view__empty {
  color: var(--pymud-ui-dim-2);
  font-size: 13px;
}
</style>
