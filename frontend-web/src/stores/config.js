import { defineStore } from 'pinia'
import { fetchConfigValues, postConfigValues } from '../api/config.js'

const STYLE_KEYS = ['INFO_STYLE', 'WARN_STYLE', 'ERR_STYLE', 'CMD_STYLE', 'CLR_STYLE']
const CLIENT_KEYS = ['echo_input', 'cmd_prefix', 'beautify']
// client.frontend 携带右侧面板集合（right_panels）等前端配置，面板初始化依赖它（L1）
const CONFIG_KEYS = [
  ...STYLE_KEYS.map((key) => `styles.${key}`),
  ...CLIENT_KEYS.map((key) => `client.${key}`),
  'client.frontend',
]

export const useConfigStore = defineStore('config', {
  state: () => ({ values: {}, loaded: false, loading: null }),
  getters: {
    styles: (state) => Object.fromEntries(
      STYLE_KEYS.filter((key) => key !== 'CMD_STYLE').map((key) => [key, state.values[`styles.${key}`] ?? '']),
    ),
    frameConfig: (state) => ({
      ...Object.fromEntries(STYLE_KEYS.map((key) => [key, state.values[`styles.${key}`] ?? ''])),
      ...Object.fromEntries(CLIENT_KEYS.map((key) => [key, state.values[`client.${key}`] ?? (key === 'beautify' ? true : key === 'echo_input' ? false : '')])),
    }),
    echoInput: (state) => !!state.values['client.echo_input'],
    // beautify 的后端默认是 true：未加载配置时也要按美化模式渲染。
    beautify: (state) => !!(state.values['client.beautify'] ?? true),
    // 右侧面板集合；未加载 / 形状不对时为空数组（右栏空白属正常，L1）
    rightPanels: (state) => {
      const frontend = state.values['client.frontend']
      return frontend && Array.isArray(frontend.right_panels) ? frontend.right_panels : []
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
    async setBeautify(value) {
      const result = await postConfigValues({ 'client.beautify': value })
      this.values = { ...this.values, ...(result || {}), 'client.beautify': value }
    },
  },
})
