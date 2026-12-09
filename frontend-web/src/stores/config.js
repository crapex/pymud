import { defineStore } from 'pinia'
import { fetchConfigValues, postConfigValues } from '../api/config.js'
import { PAD_LIMITS } from '../utils/directionConst.js'

const STYLE_KEYS = ['INFO_STYLE', 'WARN_STYLE', 'ERR_STYLE', 'CMD_STYLE', 'CLR_STYLE']
const CLIENT_KEYS = ['echo_input', 'cmd_prefix', 'beautify']
const CLIENT_DEFAULTS = { echo_input: false, beautify: true, cmd_prefix: '' }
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
  state: () => ({ values: {}, loaded: false, loading: null }),
  getters: {
    styles: (state) => Object.fromEntries(
      STYLE_KEYS.filter((key) => key !== 'CMD_STYLE').map((key) => [key, state.values[`styles.${key}`] ?? '']),
    ),
    frameConfig: (state) => ({
      ...Object.fromEntries(STYLE_KEYS.map((key) => [key, state.values[`styles.${key}`] ?? ''])),
      ...Object.fromEntries(CLIENT_KEYS.map((key) => [key, state.values[`client.${key}`] ?? CLIENT_DEFAULTS[key]])),
      show_trigger_marks: !!state.values['client.frontend']?.show_trigger_marks,
    }),
    echoInput: (state) => !!state.values['client.echo_input'],
    showTriggerMarks: (state) => !!state.values['client.frontend']?.show_trigger_marks,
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
    loadStyles() {
      if (this.loaded) return Promise.resolve()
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
    async setEchoInput(value) {
      const result = await postConfigValues({ 'client.echo_input': value })
      this.values = { ...this.values, ...(result || {}), 'client.echo_input': value }
    },
    async setShowTriggerMarks(value) {
      const result = await postConfigValues({ 'client.frontend.show_trigger_marks': value })
      this.values = { ...this.values, ...(result || {}) }
      this.values['client.frontend'] = {
        ...(this.values['client.frontend'] || {}),
        show_trigger_marks: value,
      }
    },
    async setBeautify(value) {
      const result = await postConfigValues({ 'client.beautify': value })
      this.values = { ...this.values, ...(result || {}), 'client.beautify': value }
    },
  },
})
