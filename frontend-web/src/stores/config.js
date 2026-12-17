import { defineStore } from 'pinia'
import {
  fetchConfigValues,
  postConfigValues,
  fetchConfigSchema,
  saveConfigValues,
  removeConfigValue,
  postConfigReload,
} from '../api/config.js'
import { fetchThemeCatalog } from '../api/styles.js'
import { PAD_LIMITS } from '../utils/directionConst.js'
import { resolveTheme } from '../terminalTheme.js'
import { setAnsiBlinkStyle } from '../utils/ansiToHtml.js'

const STYLE_KEYS = ['INFO_STYLE', 'WARN_STYLE', 'ERR_STYLE', 'CMD_STYLE', 'CLR_STYLE']
const THEME_KEYS = ['theme', 'theme_custom', 'blink_style']
const CLIENT_KEYS = ['echo_input', 'cmd_prefix', 'beautify', 'gmcp_info', 'msdp_info', 'mssp_info']
// 终端滚动相关（分屏）：不进渲染管线，故**不并进 CLIENT_KEYS** —— 否则会污染
// frameConfig（它会被原样喂给 toLineRecords）。见 pymud/docs/design/terminal-split.md §6.8。
const TERMINAL_SCROLL_KEYS = ['buffer_lines', 'scroll_mode', 'split_ratio']
const CLIENT_DEFAULTS = {
  echo_input: false, beautify: true, cmd_prefix: '',
  gmcp_info: true, msdp_info: true, mssp_info: true,
}
// client.frontend 携带右侧面板集合（right_panels）等前端配置，面板初始化依赖它（L1）
const CONFIG_KEYS = [
  ...STYLE_KEYS.map((key) => `styles.${key}`),
  ...THEME_KEYS.map((key) => `styles.${key}`),
  ...CLIENT_KEYS.map((key) => `client.${key}`),
  ...TERMINAL_SCROLL_KEYS.map((key) => `client.${key}`),
  'client.frontend',
]

// 终端滚动配置的兜底值（与后端 client.* 默认值一致）
const BUFFER_LIMIT_DEFAULT = 5000
const SPLIT_RATIO_DEFAULT = 0.5
const SPLIT_RATIO_MIN = 0.05
const SPLIT_RATIO_MAX = 0.95

/** 分屏比例归一化：缺省 / 非法 → 默认；合法数值 clamp 到 [MIN, MAX]。 */
function clampSplitRatio(value) {
  if (value === null || value === undefined || value === '') return SPLIT_RATIO_DEFAULT
  const n = Number(value)
  if (!Number.isFinite(n)) return SPLIT_RATIO_DEFAULT
  return Math.min(SPLIT_RATIO_MAX, Math.max(SPLIT_RATIO_MIN, n))
}

// Pad 数值兜底+clamp：非法/NaN 用默认值，超界截到上下界。
function clampPadNumber(value, limit) {
  const n = typeof value === 'number' ? value : Number(value)
  if (!Number.isFinite(n)) return limit.default
  if (n < limit.min) return limit.min
  if (n > limit.max) return limit.max
  return n
}

/**
 * 把一个点号路径的值写进 values。
 *
 * values 是**扁平 map**（键 = 点号路径，如 'styles.theme'），但值本身可以是对象
 * （如 'styles.theme_custom' → { colors, foreground, background }）。
 * 所以写嵌套路径（'styles.theme_custom.colors.red'）时要落到**已存在的前缀键内部**，
 * 而不是新建嵌套层级——否则 getter 读 'styles.theme_custom' 时看不到改动。
 */
function setValueAtPath(values, path, value) {
  const parts = String(path || '').split('.').filter(Boolean)
  if (!parts.length) return
  // 从最长前缀开始找「已存在的扁平键」，把剩余路径写进它内部
  for (let i = parts.length - 1; i >= 1; i--) {
    const holder = values[parts.slice(0, i).join('.')]
    if (!holder || typeof holder !== 'object') continue
    let node = holder
    for (let j = i; j < parts.length - 1; j++) {
      const key = parts[j]
      if (!node[key] || typeof node[key] !== 'object') node[key] = {}
      node = node[key]
    }
    node[parts[parts.length - 1]] = value
    return
  }
  values[parts.join('.')] = value
}

/** 在 schema 树里按点号路径找节点（删除配置项后取回落值用）。 */
function findSchemaNode(sections, path) {
  for (const section of sections || []) {
    const found = findSchemaNodeIn(section, path)
    if (found) return found
  }
  return null
}

function findSchemaNodeIn(node, path) {
  if (!node) return null
  if (node.path === path) return node
  for (const child of node.children || []) {
    const found = findSchemaNodeIn(child, path)
    if (found) return found
  }
  return null
}

export const useConfigStore = defineStore('config', {
  state: () => ({
    values: {},
    loaded: false,
    loading: null,
    // 配置页的字段元数据树（GET /config/schema 的原样结果）
    schema: null,
    schemaLoaded: false,
    schemaLoading: null,
    // 终端主题预设目录（GET /api/v1/pymud/styles/themes）
    themeCatalog: null,
    themeCatalogLoading: null,
  }),
  getters: {
    // 配置页的顶层段（按 category 分类渲染）
    sections: (state) => (state.schema && state.schema.sections) || [],
    // 配置页的元信息（落盘目标路径 / 格式）
    configMeta: (state) => (state.schema && state.schema.meta) || {},
    styles: (state) => Object.fromEntries(
      STYLE_KEYS.filter((key) => key !== 'CMD_STYLE').map((key) => [key, state.values[`styles.${key}`] ?? '']),
    ),
    frameConfig: (state) => ({
      ...Object.fromEntries(STYLE_KEYS.map((key) => [key, state.values[`styles.${key}`] ?? ''])),
      ...Object.fromEntries(CLIENT_KEYS.map((key) => [key, state.values[`client.${key}`] ?? CLIENT_DEFAULTS[key]])),
      show_trigger_marks: !!state.values['client.frontend']?.show_trigger_marks,
      // watcher 命中调试行：默认显示，可关（后端默认 true）
      watcher_debug: state.values['client.frontend']?.watcher_debug ?? true,
    }),
    echoInput: (state) => !!state.values['client.echo_input'],
    // GMCP 信息开关：后端默认开（未加载配置时也按「显示」处理），可关。
    gmcpInfo: (state) => state.values['client.gmcp_info'] ?? true,
    // MSDP / MSSP 信息开关：与 GMCP 同机制，各自独立，后端默认开。
    msdpInfo: (state) => state.values['client.msdp_info'] ?? true,
    msspInfo: (state) => state.values['client.mssp_info'] ?? true,
    // 终端历史缓存上限（每会话）与 xterm scrollback 同源：非法 / 缺失回落 5000。
    bufferLines: (state) => {
      const n = Number(state.values['client.buffer_lines'])
      return Number.isFinite(n) && n > 0 ? Math.floor(n) : BUFFER_LIMIT_DEFAULT
    },
    // 终端滚动模式：连续（默认）/ 分屏。非法值一律按连续处理。
    scrollMode: (state) => (state.values['client.scroll_mode'] === 'split' ? 'split' : 'continuous'),
    // 上下分屏比例 = 上半屏（历史窗）占终端区域的比例。
    splitRatio: (state) => clampSplitRatio(state.values['client.split_ratio']),
    showTriggerMarks: (state) => !!state.values['client.frontend']?.show_trigger_marks,
    // watcher 命中调试行开关：未加载 / 缺省时按后端默认 true（默认显示，可关）
    watcherDebug: (state) => state.values['client.frontend']?.watcher_debug ?? true,
    // beautify 的后端默认是 true：未加载配置时也要按美化模式渲染。
    beautify: (state) => !!(state.values['client.beautify'] ?? true),
    blinkStyle: (state) => {
      const v = state.values['styles.blink_style']
      return Array.isArray(v) ? v : ['italic', 'double_underline']
    },
    terminalThemeName: (state) => state.values['styles.theme'] || 'default',
    terminalThemeCustom: (state) => state.values['styles.theme_custom'] || {},
    terminalTheme: (state) => resolveTheme(
      state.values['styles.theme'] || 'default',
      state.values['styles.theme_custom'] || {},
      state.themeCatalog,
    ),
    // 右侧面板集合；未加载 / 形状不对时为空数组（右栏空白属正常，L1）
    rightPanels: (state) => {
      const frontend = state.values['client.frontend']
      return frontend && Array.isArray(frontend.right_panels) ? frontend.right_panels : []
    },
    // 方向 Pad 配置：后端 client.frontend.pad 整块下发（GET 已含 client.frontend）。
    // 范围由前端 clamp —— 后端写入路径不校验范围（见 docs/design/direction-pad.md §8.6）。
    padConfig: (state) => {
      const pad = state.values['client.frontend']?.pad
      const p = pad && typeof pad === 'object' && !Array.isArray(pad) ? pad : {}
      return {
        enabled: !!p.enabled,
        max_size: clampPadNumber(p.max_size, PAD_LIMITS.max_size),
        right_gap: clampPadNumber(p.right_gap, PAD_LIMITS.right_gap),
        bottom_gap: clampPadNumber(p.bottom_gap, PAD_LIMITS.bottom_gap),
      }
    },
    // 按键绑定：后端 client.frontend.keys 整块下发。
    keyBindings: (state) => {
      const bindings = state.values['client.frontend']?.keys?.bindings
      return Array.isArray(bindings) ? bindings : []
    },
    padNumpadConfig: (state) => {
      const raw = state.values['client.frontend']?.keys?.pad_numpad
      const p = raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : {}
      return { enabled: !!p.enabled, hub: p.hub !== false }
    },
  },
  actions: {
    syncBlinkStyle() {
      const v = this.values['styles.blink_style']
      setAnsiBlinkStyle(Array.isArray(v) ? v : ['italic', 'double_underline'])
    },

    loadThemeCatalog(force = false) {
      if (this.themeCatalog && !force) return Promise.resolve(this.themeCatalog)
      if (this.themeCatalogLoading) return this.themeCatalogLoading
      this.themeCatalogLoading = fetchThemeCatalog()
        .then((data) => { this.themeCatalog = data || null; return this.themeCatalog })
        .catch(() => null)
        .finally(() => { this.themeCatalogLoading = null })
      return this.themeCatalogLoading
    },

    /**
     * 拉首页要用的 styles / client 值。
     * @param {boolean} force true = 绕过「已加载」的一次性标志（配置重载后用）
     */
    loadStyles(force = false) {
      if (this.loaded && !force) return Promise.resolve()
      if (this.loading) return this.loading
      this.loading = fetchConfigValues(CONFIG_KEYS)
        .then((values) => {
          this.values = values || {}
          this.loaded = true
          this.syncBlinkStyle()
          // 主题目录是**静态**资源（内置预设，不随配置变），只拉一次即可。
          // 放在成功分支里：未登录 / 后端不可达时配置本身就没拿到，
          // 再多打一次主题目录请求纯属浪费（也会给挂载路径添时序噪音）。
          this.loadThemeCatalog().catch(() => {})
        })
        .catch(() => {})
        .finally(() => { this.loading = null })
      return this.loading
    },

    // ── 配置页（/config）──

    /**
     * 拉配置页的字段元数据树。
     * @param {boolean} force true = 强制重拉（写入 / 删除 / 重载后用）
     */
    loadSchema(force = false) {
      if (this.schemaLoaded && !force) return Promise.resolve(this.schema)
      if (this.schemaLoading) return this.schemaLoading
      this.schemaLoading = fetchConfigSchema()
        .then((schema) => {
          this.schema = schema || null
          this.schemaLoaded = true
          return this.schema
        })
        .catch(() => null)
        .finally(() => { this.schemaLoading = null })
      return this.schemaLoading
    },

    /**
     * 写入一个配置项（点号路径 → 值）；成功后刷新 schema 并**本地**更新运行时 values。
     *
     * 为什么不再 `loadStyles(true)` 全量重拉：那样每存一个字段都会多一个网络往返，
     * 配置页的反馈（「需重启」提示条等）要等它回来才出现，网络抖动时表现为「保存卡住」；
     * 保存接口的返回值里已经带着生效值，本地更新即可。
     */
    async saveValue(path, value) {
      const result = await saveConfigValues({ [path]: value })
      await this.loadSchema(true)
      setValueAtPath(this.values, path, value)
      return result
    },

    /**
     * 删除一个配置项；成功后刷新 schema 并**本地**回落该键的值。
     *
     * 删除只作用于用户配置层：后端内存会回落到基线 / 模型默认值，
     * 这个回落值从刷新后的 schema 节点上取。
     */
    async removeValue(path) {
      const result = await removeConfigValue(path)
      await this.loadSchema(true)
      const node = findSchemaNode(this.schema?.sections, path)
      if (node) setValueAtPath(this.values, path, node.value)
      return result
    },

    /**
     * 重载配置（后端重读文件 → 合并 → 校验 → 写回内存 → 广播）。
     * 之后要同时刷新 schema 与首页用的 values——两边读的是同一份配置。
     */
    async reloadConfig() {
      const result = await postConfigReload()
      await this.refreshFromServer()
      return result
    },

    /**
     * 只刷新本地缓存，**不**触发服务端重载。
     *
     * 收到 mud.app.config.reload 广播时用这个——广播本身就是「服务端已经
     * 重载完了」，再调一次 POST /config/reload 会自激成环。
     */
    async refreshFromServer() {
      await this.loadSchema(true)
      await this.loadStyles(true)
      // 主题目录是静态资源，loadStyles 成功时已拉过；这里只在还没拿到时补一次
      // （不 force：预设目录不随配置变，每次广播都重拉纯属浪费）。
      this.loadThemeCatalog().catch(() => {})
      this.syncBlinkStyle()
    },

    async setEchoInput(value) {
      const result = await postConfigValues({ 'client.echo_input': value })
      this.values = { ...this.values, ...(result || {}), 'client.echo_input': value }
    },
    async setGmcpInfo(value) {
      const result = await postConfigValues({ 'client.gmcp_info': value })
      this.values = { ...this.values, ...(result || {}), 'client.gmcp_info': value }
    },
    async setMsdpInfo(value) {
      const result = await postConfigValues({ 'client.msdp_info': value })
      this.values = { ...this.values, ...(result || {}), 'client.msdp_info': value }
    },
    async setMsspInfo(value) {
      const result = await postConfigValues({ 'client.mssp_info': value })
      this.values = { ...this.values, ...(result || {}), 'client.mssp_info': value }
    },
    async setShowTriggerMarks(value) {
      const result = await postConfigValues({ 'client.frontend.show_trigger_marks': value })
      this.values = { ...this.values, ...(result || {}) }
      this.values['client.frontend'] = {
        ...(this.values['client.frontend'] || {}),
        show_trigger_marks: value,
      }
    },
    async setWatcherDebug(value) {
      const result = await postConfigValues({ 'client.frontend.watcher_debug': value })
      this.values = { ...this.values, ...(result || {}) }
      this.values['client.frontend'] = {
        ...(this.values['client.frontend'] || {}),
        watcher_debug: value,
      }
    },
    async setBeautify(value) {
      const result = await postConfigValues({ 'client.beautify': value })
      this.values = { ...this.values, ...(result || {}), 'client.beautify': value }
    },
    /**
     * 切换终端滚动模式并**落盘**（视图菜单用）。
     *
     * 走 /config/values（用户配置层）而不是「视图 → 显示」那套只改内存的旧端点：
     * 滚动模式属于长期偏好，重启后应当保持。低频动作，顺手让配置页 schema 失效。
     */
    async setScrollMode(value) {
      const mode = value === 'split' ? 'split' : 'continuous'
      const result = await saveConfigValues({ 'client.scroll_mode': mode })
      this.values = { ...this.values, ...(result || {}), 'client.scroll_mode': mode }
      await this.loadSchema(true).catch(() => {})
      return mode
    },
    /** 写上下分屏比例（拖动分隔线时高频调用）：只落盘 + 更新本地值，不刷 schema。 */
    async setSplitRatio(value) {
      const ratio = clampSplitRatio(value)
      const result = await saveConfigValues({ 'client.split_ratio': ratio })
      this.values = { ...this.values, ...(result || {}), 'client.split_ratio': ratio }
      return ratio
    },

    /**
     * 切换终端主题并**落盘**（视图 → 主题 菜单用）。
     *
     * 走 saveValue：写盘 + 刷 schema + 本地更新 values（终端的 theme watcher 会跟着生效）。
     * 主题目录是静态资源，这里只在还没拿到时补拉一次（不 force）。
     */
    async setTerminalTheme(name) {
      const theme = typeof name === 'string' && name ? name : 'default'
      await this.saveValue('styles.theme', theme)
      this.loadThemeCatalog().catch(() => {})
      this.syncBlinkStyle()
      return theme
    },
  },
})
