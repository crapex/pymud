import { defineStore } from 'pinia'
import {
  fetchConfigValues,
  postConfigValues,
  fetchConfigSchema,
  saveConfigValues,
  removeConfigValue,
  postConfigReload,
} from '../api/config.js'
import { PAD_LIMITS } from '../utils/directionConst.js'

const STYLE_KEYS = ['INFO_STYLE', 'WARN_STYLE', 'ERR_STYLE', 'CMD_STYLE', 'CLR_STYLE']
const CLIENT_KEYS = ['echo_input', 'cmd_prefix', 'beautify', 'gmcp_info']
const CLIENT_DEFAULTS = { echo_input: false, beautify: true, cmd_prefix: '', gmcp_info: true }
// client.frontend 携带右侧面板集合（right_panels）等前端配置，面板初始化依赖它（L1）
const CONFIG_KEYS = [
  ...STYLE_KEYS.map((key) => `styles.${key}`),
  ...CLIENT_KEYS.map((key) => `client.${key}`),
  'client.frontend',
]

// Pad 数值兜底+clamp：非法/NaN 用默认值，超界截到上下界。
function clampPadNumber(value, limit) {
  const n = typeof value === 'number' ? value : Number(value)
  if (!Number.isFinite(n)) return limit.default
  if (n < limit.min) return limit.min
  if (n > limit.max) return limit.max
  return n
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
    showTriggerMarks: (state) => !!state.values['client.frontend']?.show_trigger_marks,
    // watcher 命中调试行开关：未加载 / 缺省时按后端默认 true（默认显示，可关）
    watcherDebug: (state) => state.values['client.frontend']?.watcher_debug ?? true,
    // beautify 的后端默认是 true：未加载配置时也要按美化模式渲染。
    beautify: (state) => !!(state.values['client.beautify'] ?? true),
    // 右侧面板集合；未加载 / 形状不对时为空数组（右栏空白属正常，L1）
    rightPanels: (state) => {
      const frontend = state.values['client.frontend']
      return frontend && Array.isArray(frontend.right_panels) ? frontend.right_panels : []
    },
    // 方向 Pad 配置：后端 client.frontend.pad 整块下发（GET 已含 client.frontend）。
    // 范围由前端 clamp —— 后端写入路径不校验范围（见 docs/direction-pad.md §8.6）。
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
  },
  actions: {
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

    /** 写入一个配置项（点号路径 → 值）；成功后刷新 schema（来源徽标会变）。 */
    async saveValue(path, value) {
      const result = await saveConfigValues({ [path]: value })
      await this.loadSchema(true)
      return result
    },

    /** 删除一个配置项；成功后刷新 schema。 */
    async removeValue(path) {
      const result = await removeConfigValue(path)
      await this.loadSchema(true)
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
    },

    async setEchoInput(value) {
      const result = await postConfigValues({ 'client.echo_input': value })
      this.values = { ...this.values, ...(result || {}), 'client.echo_input': value }
    },
    async setGmcpInfo(value) {
      const result = await postConfigValues({ 'client.gmcp_info': value })
      this.values = { ...this.values, ...(result || {}), 'client.gmcp_info': value }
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
  },
})
