<script setup>
// 「关于」面板：只读展示五块信息——应用信息 / 系统信息 / 后端依赖 / 前端内置组件 / 前端 npm 依赖。
//
// ⚠ **只读约束（硬性）**：面板里**不得出现任何可编辑控件**（input / textarea /
// select / el-input / el-select）。这些内容全是后端或构建期产出的**只读事实**，
// 出现输入框会让人误以为可以改。只用 div / span / label / code + 普通 table；
// “检查更新”是只读探查动作，使用普通 button，不提供自动更新入口。
import { computed, onMounted, ref } from 'vue'

import {
  checkForUpdates,
  fetchAboutPackages,
  fetchAppInfo,
  fetchFrontendPackages,
  fetchSystemInfo,
} from '../../api/about.js'
import { linkFor } from './aboutFields.js'

const appInfo = ref({})
const sysInfo = ref({})
const backendDeps = ref({ runtime: [], dev: [], optional: [] })
const frontendDeps = ref({ packages: [], components: [] })
// 版本更新检查（仅探查 PyPI，显示对应版本链接；不做自动更新）
const updateChecking = ref(false)
const updateResult = ref(null)
const updateError = ref('')

async function runUpdateCheck() {
  if (updateChecking.value) return
  updateChecking.value = true
  updateError.value = ''
  try {
    updateResult.value = await checkForUpdates()
  } catch (e) {
    updateResult.value = null
    updateError.value = e?.message || '检查更新失败'
  } finally {
    updateChecking.value = false
  }
}


// 各区块的加载状态与错误：某一块挂了不影响其它块显示
const appError = ref('')
const sysError = ref('')
const backendError = ref('')
const frontendError = ref('')

// 应用信息条目：官网 / 论坛 / 邮箱带链接，其余是纯文本
const appEntries = computed(() =>
  Object.entries(appInfo.value)
    .filter(([, v]) => v != null && v !== '')
    .map(([key, value]) => {
      const link = linkFor(key, value)
      return {
        key,
        label: labelOf(appLabels, key),
        value: String(value),
        href: link ? link.href : '',
        external: link ? link.external : false,
      }
    })
)
const sysEntries = computed(() => Object.entries(sysInfo.value).filter(([, v]) => v != null && v !== ''))
const backendRuntime = computed(() => backendDeps.value.runtime || [])
const backendDev = computed(() => backendDeps.value.dev || [])
const backendOptional = computed(() => backendDeps.value.optional || [])
const frontendRuntime = computed(() => (frontendDeps.value.packages || []).filter((p) => p.group !== 'dev'))
const frontendDev = computed(() => (frontendDeps.value.packages || []).filter((p) => p.group === 'dev'))
const frontendComponents = computed(() => frontendDeps.value.components || [])

// 字段名 → 中文标题
const appLabels = {
  appname: '应用名',
  appdesc: '简介',
  version: '版本',
  release: '发布日期',
  author: '作者',
  email: '邮箱',
  website: '官网',
  forum: '论坛',
}
const sysLabels = {
  system: '操作系统',
  node: '主机名',
  release: '内核版本',
  version: '系统版本',
  machine: '机器架构',
  python: 'Python 版本',
}

function labelOf(labels, key) {
  return labels[key] || key
}

onMounted(async () => {
  // 四块各自独立取数：任一块失败只降级那一块
  const settled = await Promise.allSettled([
    fetchAppInfo(),
    fetchSystemInfo(),
    fetchAboutPackages(),
    fetchFrontendPackages(),
  ])
  if (settled[0].status === 'fulfilled') appInfo.value = settled[0].value || {}
  else appError.value = '应用信息读取失败'
  if (settled[1].status === 'fulfilled') sysInfo.value = settled[1].value || {}
  else sysError.value = '系统信息读取失败'
  if (settled[2].status === 'fulfilled') backendDeps.value = settled[2].value || { runtime: [], dev: [] }
  else backendError.value = '后端依赖清单读取失败'
  if (settled[3].status === 'fulfilled') frontendDeps.value = settled[3].value || { packages: [], components: [] }
  else frontendError.value = '前端依赖清单未生成，请先执行 npm run build'
})
</script>

<template>
  <div class="about-panel" data-about-panel>
    <div class="about-brand" data-testid="about-brand">
      <img
        src="/pymud-logo.svg"
        alt="PyMUD"
        class="about-brand__logo"
        draggable="false"
        data-testid="about-logo"
      />
      <div class="about-brand__text">
        <div class="about-brand__name">{{ appInfo.appname || 'PyMUD' }}</div>
        <div v-if="appInfo.appdesc" class="about-brand__desc">{{ appInfo.appdesc }}</div>
      </div>
    </div>
    <!-- 应用信息 -->
    <section class="about-block">
      <h3 class="about-block__title">应用信息</h3>
      <p v-if="appError" class="about-block__error">{{ appError }}</p>
      <dl v-else class="about-facts">
        <template v-for="entry in appEntries" :key="entry.key">
          <dt class="about-facts__key">{{ entry.label }}</dt>
          <dd
            class="about-facts__value"
            :data-testid="entry.key === 'version' ? 'about-version-value' : undefined"
          >
            <div v-if="entry.key === 'version'" class="about-version-line">
              <a
                v-if="entry.href"
                class="about-link"
                :data-about-link="entry.key"
                :href="entry.href"
                :target="entry.external ? '_blank' : undefined"
                :rel="entry.external ? 'noopener noreferrer' : undefined"
              >{{ entry.value }}</a>
              <span v-else>{{ entry.value }}</span>
              <button
                type="button"
                class="about-update__button"
                data-testid="about-check-update"
                :disabled="updateChecking"
                @click="runUpdateCheck"
              >{{ updateChecking ? '检查中…' : '检查更新' }}</button>
            </div>
            <template v-else>
              <a
                v-if="entry.href"
                class="about-link"
                :data-about-link="entry.key"
                :href="entry.href"
                :target="entry.external ? '_blank' : undefined"
                :rel="entry.external ? 'noopener noreferrer' : undefined"
              >{{ entry.value }}</a>
              <span v-else>{{ entry.value }}</span>
            </template>
            <div
              v-if="entry.key === 'version' && (updateError || updateResult)"
              class="about-version-result"
            >
              <p v-if="updateError" class="about-block__error" data-testid="about-update-error">{{ updateError }}</p>
              <template v-else-if="updateResult">
                <p v-if="updateResult.has_update" class="about-update__text" data-testid="about-update-result">
                  发现新版本 {{ updateResult.latest_version }}（当前 {{ updateResult.current_version }}）：
                  <a
                    class="about-link"
                    data-testid="about-update-link"
                    :href="updateResult.url"
                    target="_blank"
                    rel="noopener noreferrer"
                  >前往 PyPI 查看该版本</a>
                </p>
                <p v-else class="about-update__text" data-testid="about-update-result">
                  已是最新版本{{ updateResult.latest_version ? `（${updateResult.latest_version}）` : '' }}
                </p>
              </template>
            </div>
          </dd>
        </template>
      </dl>
    </section>

    <!-- 系统信息 -->
    <section class="about-block">
      <h3 class="about-block__title">系统信息</h3>
      <p v-if="sysError" class="about-block__error">{{ sysError }}</p>
      <dl v-else class="about-facts">
        <template v-for="[key, value] in sysEntries" :key="key">
          <dt class="about-facts__key">{{ labelOf(sysLabels, key) }}</dt>
          <dd class="about-facts__value">{{ value }}</dd>
        </template>
      </dl>
    </section>

    <!-- 后端 Python 依赖 -->
    <section class="about-block">
      <h3 class="about-block__title">后端 Python 依赖</h3>
      <p v-if="backendError" class="about-block__error">{{ backendError }}</p>
      <template v-else>
        <h4 class="about-block__subtitle">运行时依赖</h4>
        <table class="about-table">
          <thead>
            <tr><th>包名</th><th>版本</th><th>LICENSE</th></tr>
          </thead>
          <tbody>
            <tr v-for="pkg in backendRuntime" :key="pkg.name">
              <td>{{ pkg.name }}</td>
              <td>{{ pkg.version }}</td>
              <td>{{ pkg.license }}</td>
            </tr>
            <tr v-if="!backendRuntime.length"><td colspan="3">（无）</td></tr>
          </tbody>
        </table>

        <h4 class="about-block__subtitle">开发依赖</h4>
        <table class="about-table">
          <thead>
            <tr><th>包名</th><th>版本</th><th>LICENSE</th></tr>
          </thead>
          <tbody>
            <tr v-for="pkg in backendDev" :key="pkg.name">
              <td>{{ pkg.name }}</td>
              <td>{{ pkg.version }}</td>
              <td>{{ pkg.license }}</td>
            </tr>
            <tr v-if="!backendDev.length"><td colspan="3">（无）</td></tr>
          </tbody>
        </table>

        <div data-testid="about-backend-optional">
          <h4 class="about-block__subtitle">可选依赖</h4>
          <table class="about-table">
            <thead>
              <tr><th>包名</th><th>版本</th><th>LICENSE</th></tr>
            </thead>
            <tbody>
              <tr v-for="pkg in backendOptional" :key="pkg.name">
                <td>{{ pkg.name }}</td>
                <td>{{ pkg.version }}</td>
                <td>{{ pkg.license }}</td>
              </tr>
              <tr v-if="!backendOptional.length"><td colspan="3">（无）</td></tr>
            </tbody>
          </table>
        </div>
      </template>
    </section>

    <!-- 前端内置组件（非 npm，随前端产物分发的引擎 / 资产） -->
    <section class="about-block" data-testid="about-frontend-components">
      <h3 class="about-block__title">前端内置组件</h3>
      <p v-if="frontendError" class="about-block__error">{{ frontendError }}</p>
      <table v-else class="about-table">
        <thead>
          <tr><th>组件</th><th>版本</th><th>LICENSE</th></tr>
        </thead>
        <tbody>
          <tr v-for="item in frontendComponents" :key="item.name">
            <td>{{ item.name }}</td>
            <td>{{ item.version }}</td>
            <td>{{ item.license }}</td>
          </tr>
          <tr v-if="!frontendComponents.length"><td colspan="3">（无）</td></tr>
        </tbody>
      </table>
    </section>

    <!-- 前端 npm 依赖 -->
    <section class="about-block">
      <h3 class="about-block__title">前端 npm 依赖</h3>
      <p v-if="frontendError" class="about-block__error">{{ frontendError }}</p>
      <template v-else>
        <h4 class="about-block__subtitle">运行时依赖</h4>
        <table class="about-table">
          <thead>
            <tr><th>包名</th><th>版本</th><th>LICENSE</th></tr>
          </thead>
          <tbody>
            <tr v-for="pkg in frontendRuntime" :key="pkg.name">
              <td>{{ pkg.name }}</td>
              <td>{{ pkg.version }}</td>
              <td>{{ pkg.license }}</td>
            </tr>
            <tr v-if="!frontendRuntime.length"><td colspan="3">（无）</td></tr>
          </tbody>
        </table>

        <h4 class="about-block__subtitle">开发依赖</h4>
        <table class="about-table">
          <thead>
            <tr><th>包名</th><th>版本</th><th>LICENSE</th></tr>
          </thead>
          <tbody>
            <tr v-for="pkg in frontendDev" :key="pkg.name">
              <td>{{ pkg.name }}</td>
              <td>{{ pkg.version }}</td>
              <td>{{ pkg.license }}</td>
            </tr>
            <tr v-if="!frontendDev.length"><td colspan="3">（无）</td></tr>
          </tbody>
        </table>
      </template>
    </section>
  </div>
</template>

<style scoped>
.about-panel {
  max-width: 860px;
}
.about-brand {
  display: flex;
  align-items: center;
  gap: 14px;
  margin-bottom: 22px;
}
.about-brand__logo {
  width: 64px;
  height: 64px;
  flex: 0 0 auto;
  display: block;
}
.about-brand__text {
  min-width: 0;
}
.about-brand__name {
  font-size: 20px;
  font-weight: 600;
  line-height: 1.2;
  color: var(--pymud-ui-fg-strong);
}
.about-brand__desc {
  margin-top: 4px;
  font-size: 12px;
  color: var(--pymud-ui-dim-2);
}
.about-block {
  margin-bottom: 26px;
}
.about-block__title {
  margin: 0 0 8px;
  font-size: 15px;
  font-weight: 600;
  color: var(--pymud-ui-fg-strong);
}
.about-block__subtitle {
  margin: 12px 0 4px;
  font-size: 12px;
  font-weight: 400;
  color: var(--pymud-ui-dim-2);
}
.about-block__error {
  margin: 0;
  font-size: 12px;
  color: var(--pymud-ui-warning);
}
.about-facts {
  display: grid;
  grid-template-columns: 140px 1fr;
  gap: 4px 12px;
  margin: 0;
  font-size: 13px;
}
.about-facts__key {
  margin: 0;
  color: var(--pymud-ui-dim-2);
}
.about-facts__value {
  margin: 0;
  color: var(--pymud-ui-fg-strong);
  word-break: break-all;
}
.about-link {
  color: var(--pymud-ui-accent);
  text-decoration: none;
  word-break: break-all;
}
.about-link:hover {
  color: var(--pymud-ui-accent);
  text-decoration: underline;
}
.about-version-line {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.about-version-result {
  margin-top: 4px;
}
.about-update__button {
  border: 1px solid var(--pymud-ui-border);
  background: var(--pymud-ui-surface);
  color: var(--pymud-ui-fg);
  padding: 2px 10px;
  font-size: 12px;
  cursor: pointer;
}
.about-update__button:disabled {
  opacity: 0.6;
  cursor: default;
}
.about-update__text {
  margin: 0;
  color: var(--pymud-ui-fg-strong);
}
.about-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.about-table th,
.about-table td {
  padding: 4px 10px;
  border-bottom: 1px solid var(--pymud-ui-border);
  text-align: left;
  color: var(--pymud-ui-fg-strong);
}
.about-table th {
  color: var(--pymud-ui-dim-2);
  font-weight: 400;
}
</style>
