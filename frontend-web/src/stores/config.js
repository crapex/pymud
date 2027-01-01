import { defineStore } from 'pinia'
import {
  fetchConfigValues,
  fetchConfigSchema,
  saveConfigValues,
  removeConfigValue,
  postConfigReload,
  convertConfigFormat as postConfigConvert,
} from '../api/config.js'
import { fetchThemeCatalog } from '../api/styles.js'
import { PAD_LIMITS } from '../utils/directionConst.js'
import { resolveTheme } from '../terminalTheme.js'
import { clampSplitRatioSetting } from '../terminal/view/splitLayout.ts'

const TERMINAL_STYLE_KEYS = ['info_style', 'warn_style', 'err_style', 'cmd_style', 'clr_style']
const TERMINAL_THEME_KEYS = ['theme', 'theme_custom', 'blink_mode', 'bold_mode', 'italic_mode']
const TERMINAL_DISPLAY_KEYS = [
  'echo_input', 'gmcp_info', 'msdp_info', 'mssp_info', 'show_trigger_marks', 'watcher_debug',
]
// 终端滚动相关（分屏）：见 pymud/docs/design/terminal/terminal-split.md §6.8 / §6.9。
const TERMINAL_SCROLL_KEYS = ['buffer_lines', 'scroll_mode', 'split_ratio', 'split_anchor_policy']
// 终端渲染类键：光标是否绘制 / 绘制区 padding。
const TERMINAL_RENDER_KEYS = ['show_cursor', 'padding']
// 客户端命令输入相关（仍需进 frameConfig 供 client_input 渲染）。
const CLIENT_KEYS = ['cmd_prefix']
// 客户端运行时全局开关（状态栏 verbatim 等；不进 frameConfig，只供状态展示）。
// 服务端会落盘（重启保留），且 WS 建连 / 重连时强制重拉，避免状态栏与后端漂移。
const CLIENT_RUNTIME_KEYS = ['verbatim']
// 客户端 UI 配置键（不属于终端渲染管线）。
const CLIENT_UI_KEYS = ['status_display']
const TERMINAL_DEFAULTS = {
  echo_input: false,
  gmcp_info: true,
  msdp_info: true,
  mssp_info: true,
  show_trigger_marks: false,
  watcher_debug: true,
  buffer_lines: 5000,
  scroll_mode: 'continuous',
  split_ratio: 0.5,
  split_anchor_policy: 'seam',
  show_cursor: false,
}
const CLIENT_DEFAULTS = { cmd_prefix: '' }
// client.frontend 携带右侧面板集合（right_panels）等前端 UI 配置。
const CONFIG_KEYS = [
  ...TERMINAL_STYLE_KEYS.map((key) => `terminal.${key}`),
  ...TERMINAL_THEME_KEYS.map((key) => `terminal.${key}`),
  ...TERMINAL_DISPLAY_KEYS.map((key) => `terminal.${key}`),
  ...TERMINAL_SCROLL_KEYS.map((key) => `terminal.${key}`),
  ...TERMINAL_RENDER_KEYS.map((key) => `terminal.${key}`),
  ...CLIENT_KEYS.map((key) => `client.${key}`),
  ...CLIENT_RUNTIME_KEYS.map((key) => `client.${key}`),
  ...CLIENT_UI_KEYS.map((key) => `client.${key}`),
  'client.frontend',
]

// 终端滚动配置的兜底值（与后端 client.* 默认值一致）
const BUFFER_LIMIT_DEFAULT = 5000
/** 分屏比例归一化（0.2–0.8，缺省 0.5；与配置页 / schema 同源）。 */
const clampSplitRatio = clampSplitRatioSetting

// Pad 数值兜底+clamp：非法/NaN 用默认值，超界截到上下界。
function clampPadNumber(value, limit) {
  const n = typeof value === 'number' ? value : Number(value)
  if (!Number.isFinite(n)) return limit.default
  if (n < limit.min) return limit.min
  if (n > limit.max) return limit.max
  return n
}

/** 终端绘制区 padding 的像素范围（与后端 TerminalPaddingSettings 的 ge/le 同源）。 */
const PADDING_PX_MIN = 0
const PADDING_PX_MAX = 64
/** 四边默认值（与 default.yaml / ClientSettings 同源）。 */
const PADDING_DEFAULTS = { left: 4, right: 4, top: 0, bottom: 0 }

/** 单边 padding 归一：非法值回落默认、越界夹到 0–64、取整。 */
function normalizePaddingPx(value, fallback) {
  const n = typeof value === 'number' ? value : Number(value)
  if (!Number.isFinite(n)) return fallback
  return Math.max(PADDING_PX_MIN, Math.min(PADDING_PX_MAX, Math.round(n)))
}

/**
 * 把一个点号路径的值写进 values。
 *
 * values 是**扁平 map**（键 = 点号路径，如 'terminal.theme'），但值本身可以是对象
 * （如 'terminal.theme_custom' → { colors, foreground, background }）。
 * 所以写嵌套路径（'terminal.theme_custom.colors.red'）时要落到**已存在的前缀键内部**，
 * 而不是新建嵌套层级——否则 getter 读 'terminal.theme_custom' 时看不到改动。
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
      TERMINAL_STYLE_KEYS.filter((key) => key !== 'cmd_style').map((key) => [key, state.values[`terminal.${key}`] ?? '']),
    ),
    frameConfig: (state) => ({
      ...Object.fromEntries(TERMINAL_STYLE_KEYS.map((key) => [key, state.values[`terminal.${key}`] ?? ''])),
      ...Object.fromEntries(CLIENT_KEYS.map((key) => [key, state.values[`client.${key}`] ?? CLIENT_DEFAULTS[key]])),
      ...Object.fromEntries(TERMINAL_DISPLAY_KEYS.map((key) => [
        key,
        key === 'echo_input' || key === 'show_trigger_marks'
          ? !!state.values[`terminal.${key}`]
          : state.values[`terminal.${key}`] ?? TERMINAL_DEFAULTS[key],
      ])),
    }),
    echoInput: (state) => !!state.values['terminal.echo_input'],
    // 运行时全局开关 client.verbatim（状态栏可点击切换，后端通过 config.reload 同步）
    verbatim: (state) => state.values['client.verbatim'] === true,
    // GMCP 信息开关：后端默认开（未加载配置时也按「显示」处理），可关。
    gmcpInfo: (state) => state.values['terminal.gmcp_info'] ?? true,
    // MSDP / MSSP 信息开关：与 GMCP 同机制，各自独立，后端默认开。
    msdpInfo: (state) => state.values['terminal.msdp_info'] ?? true,
    msspInfo: (state) => state.values['terminal.mssp_info'] ?? true,
    // 终端历史缓存上限（每会话）与 xterm scrollback 同源：非法 / 缺失回落 5000。
    bufferLines: (state) => {
      const n = Number(state.values['terminal.buffer_lines'])
      return Number.isFinite(n) && n > 0 ? Math.floor(n) : BUFFER_LIMIT_DEFAULT
    },
    // 终端滚动模式：连续（默认）/ 分屏。非法值一律按连续处理。
    scrollMode: (state) => (state.values['terminal.scroll_mode'] === 'split' ? 'split' : 'continuous'),
    // 上下分屏比例 = 上半屏（历史窗）占终端区域的比例。
    splitRatio: (state) => clampSplitRatio(state.values['terminal.split_ratio']),
    // 分屏锚点策略：seam（默认，接缝合并）/ bottom（首次在底部，可下翻到底）。
    splitAnchorPolicy: (state) =>
      state.values['terminal.split_anchor_policy'] === 'bottom' ? 'bottom' : 'seam',
    // 终端内是否画光标（terminal.show_cursor）：缺省 **false** —— 终端是只读显示面
    // → 不画光标是设计决定（渲染层规范 D-R11 / §12.5）。
    showCursor: (state) => !!state.values['terminal.show_cursor'],
    // 终端绘制区四边内边距（terminal.padding）：左右默认 4px、上下默认 0px。
    // 非法/缺失字段回落各自默认，越界夹到 0–64。
    terminalPadding: (state) => {
      const raw = state.values['terminal.padding']
      const p = raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : {}
      return {
        left: normalizePaddingPx(p.left, PADDING_DEFAULTS.left),
        right: normalizePaddingPx(p.right, PADDING_DEFAULTS.right),
        top: normalizePaddingPx(p.top, PADDING_DEFAULTS.top),
        bottom: normalizePaddingPx(p.bottom, PADDING_DEFAULTS.bottom),
      }
    },
    showTriggerMarks: (state) => !!state.values['terminal.show_trigger_marks'],
    // watcher 命中调试行开关：未加载 / 缺省时按后端默认 true（默认显示，可关）
    watcherDebug: (state) => state.values['terminal.watcher_debug'] ?? true,
    // 闪烁（SGR 5/6）的**视觉形态**（M5 S5.1；配置项 `terminal.blink_mode`）。
    // 缺省「前景/背景互换」—— 与后端缺省一致；未知形态一律按缺省画
    // （后端已把非法值回落成缺省，这里再兜一层：配置未加载时 values 里没有该键）。
    blinkMode: (state) => {
      const v = state.values['terminal.blink_mode']
      return v === 'hidden' || v === 'background' || v === 'inverse' ? v : 'inverse'
    },
    // 粗体显示形态（terminal.bold_mode）：缺省「高亮粗体」（保持现观感）。
    boldMode: (state) => {
      const v = state.values['terminal.bold_mode']
      return v === 'none' || v === 'bold' || v === 'bright' || v === 'bright_bold'
        ? v
        : 'bright_bold'
    },
    // 斜体显示形态（terminal.italic_mode）：缺省「斜体」。
    italicMode: (state) => {
      const v = state.values['terminal.italic_mode']
      return v === 'none' || v === 'italic' ? v : 'italic'
    },
    terminalThemeName: (state) => state.values['terminal.theme'] || 'default',
    terminalThemeCustom: (state) => state.values['terminal.theme_custom'] || {},
    terminalTheme: (state) => resolveTheme(
      state.values['terminal.theme'] || 'default',
      state.values['terminal.theme_custom'] || {},
      state.themeCatalog,
    ),
    // 状态窗口显示位置（client.status_display）：0=不显示，1=下方（默认），2=右侧。
    statusDisplay: (state) => {
      const raw = state.values['client.status_display']
      const n = typeof raw === 'number' ? raw : Number(raw)
      return n === 0 || n === 2 ? n : 1
    },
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
     * 转换配置文件格式（yaml ↔ json）。
     *
     * 配置值保持不变、原格式文件由后端移除；刷新 schema 以更新
     * 落盘目标路径 / 格式（后续保存自动写入新文件）。
     */
    async convertFormat(format) {
      const result = await postConfigConvert(format)
      await this.loadSchema(true)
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
    },

    /**
     * 写一个「视图 → 显示（全局）」开关：**落盘**（配置页同一条 `/config/values`
     * 通道 → 校验/生效/广播），成功后就地更新本地 values。
     *
     * 作用域 = **全局**（所有会话立即生效，含之后新建的会话；重启/多标签一致）。
     */
    async saveDisplayToggle(path, value) {
      await saveConfigValues({ [path]: value })
      setValueAtPath(this.values, path, value)
      return value
    },
    setEchoInput(value) {
      return this.saveDisplayToggle('terminal.echo_input', value)
    },
    setGmcpInfo(value) {
      return this.saveDisplayToggle('terminal.gmcp_info', value)
    },
    setMsdpInfo(value) {
      return this.saveDisplayToggle('terminal.msdp_info', value)
    },
    setMsspInfo(value) {
      return this.saveDisplayToggle('terminal.mssp_info', value)
    },
    setShowCursor(value) {
      return this.saveDisplayToggle('terminal.show_cursor', value)
    },
    setShowTriggerMarks(value) {
      return this.saveDisplayToggle('terminal.show_trigger_marks', value)
    },
    setWatcherDebug(value) {
      return this.saveDisplayToggle('terminal.watcher_debug', value)
    },
    /**
     * 切换终端滚动模式并**落盘**（视图菜单用）。
     *
     * 走 /config/values（用户配置层）而不是「视图 → 显示」那套只改内存的旧端点：
     * 滚动模式属于长期偏好，重启后应当保持。低频动作，顺手让配置页 schema 失效。
     */
    async setScrollMode(value) {
      const mode = value === 'split' ? 'split' : 'continuous'
      const result = await saveConfigValues({ 'terminal.scroll_mode': mode })
      this.values = { ...this.values, ...(result || {}), 'terminal.scroll_mode': mode }
      await this.loadSchema(true).catch(() => {})
      return mode
    },
    /** 写上下分屏比例（拖动分隔线时高频调用）：只落盘 + 更新本地值，不刷 schema。 */
    async setSplitRatio(value) {
      const ratio = clampSplitRatio(value)
      const result = await saveConfigValues({ 'terminal.split_ratio': ratio })
      this.values = { ...this.values, ...(result || {}), 'terminal.split_ratio': ratio }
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
      await this.saveValue('terminal.theme', theme)
      this.loadThemeCatalog().catch(() => {})
      return theme
    },
  },
})
