<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  createSession,
  fetchNetworkLists,
  fetchPresetServers,
  fetchPresetSessions,
  fetchSessionConnected,
  fetchSessionParams,
  fetchSessions,
} from '../api/sessions.js'
import { fetchAppInfo } from '../api/appinfo.js'
import { backendBase } from '../api/backend.js'
import { linkFor } from '../components/config/aboutFields.js'
import { restartServer } from '../api/lifecycle.js'
import { useSessionStore } from '../stores/session.js'
import { usePanesStore } from '../stores/panes.js'
import { markLocalLoginDismissed, useAuthStore } from '../stores/auth.js'
import { useLayoutStore } from '../stores/layout.js'
import { useConfigStore } from '../stores/config.js'
import { usePanelsStore } from '../stores/panels.js'
import { useMessageDialogStore } from '../stores/messageDialog.js'
import { useMudSocket, setCloseRequestHandler } from '../composables/useMudSocket.js'
import { useSessionNavigator } from '../composables/useSessionNavigator.js'
import { getTerminal } from '../composables/terminalRegistry.js'
import { copyWithFeedback } from '../composables/copyFeedback.js'
import { matchesShortcut, shortcutLabel, altShortcutLabel, isInEditor } from '../utils/shortcuts.js'
import {
  isFullscreen as isBrowserFullscreen,
  toggleFullscreen,
  onFullscreenChange,
  fullscreenErrorMessage,
} from '../utils/fullscreen.js'
import { useKeyBindings } from '../composables/useKeyBindings.js'
import { useThemeVars } from '../composables/useThemeVars.js'
import { useTypographyVars } from '../composables/useTypographyVars.js'
import {
  TERM_FONT_SIZE_MAX,
  TERM_FONT_SIZE_MIN,
  ensureDefaultFontLoaded,
  loadTermFontList,
  selectTermFont,
  stepTermFontSize,
  termFont,
  termFontSize,
  termFonts,
} from '../termFont.js'
import {
  TERM_LINE_HEIGHT_OPTIONS,
  selectTermLineHeight,
  termLineHeight,
} from '../termMetrics.js'
import AppShell from '../components/AppShell.vue'
import MenuBar from '../components/MenuBar.vue'
import GlobalToolbar from '../components/GlobalToolbar.vue'
import MainWorkspace from '../components/MainWorkspace.vue'
import LoginDialog from '../components/LoginDialog.vue'
import DefaultAccountDialog from '../components/DefaultAccountDialog.vue'
import NewSessionDialog from '../components/NewSessionDialog.vue'
import FontSizeDialog from '../components/FontSizeDialog.vue'
import TriggerTestDialog from '../components/TriggerTestDialog.vue'
import SearchBar from '../components/SearchBar.vue'
import ImagePreviewOverlay from '../components/ImagePreviewOverlay.vue'
import MessageDialog from '../components/MessageDialog.vue'
import CommandLineInput from '../components/CommandLineInput.vue'
import RightSidebar from '../components/RightSidebar.vue'
import StatusBar from '../components/StatusBar.vue'

const store = useSessionStore()
const panes = usePanesStore()
const auth = useAuthStore()
const layout = useLayoutStore()
const config = useConfigStore()
const panels = usePanelsStore()
const messageDialog = useMessageDialogStore()
const { connect, disconnect, subscribe, unsubscribe, sendCommand, sendCloseConfirm } = useMudSocket()
useKeyBindings()

// 主窗体配色跟随终端主题：背景 / 前景 + 16 色板 + UI 中性色，投影成 CSS 变量，
// 挂在**本视图的根 div**上（含 AppShell 与触发器浮窗，见模板里的注释）。
// 作用域只到主窗体 —— 编辑器页不在这棵子树里，保持原样。
const themeVars = useThemeVars()
// 主页面 UI 字号（跟随终端字号档位；字体用系统 UI 栈，只有终端/状态窗口跟随所选终端字体）。
const typographyVars = useTypographyVars()

const closeRequests = new Set()
setCloseRequestHandler(async (frame) => {
  if (!frame.request_id || closeRequests.has(frame.request_id)) return
  closeRequests.add(frame.request_id)
  const sessions = Array.isArray(frame.sessions) ? frame.sessions : []
  const exiting = frame.action === 'exit'
  const message = exiting
    ? `尚有 ${sessions.length} 个会话 ${sessions.join('、')} 还处于连接状态，确认要关闭？`
    : `当前会话 ${sessions[0]} 还处于连接状态，确认要关闭？`
  let confirmed = false
  try {
    await ElMessageBox.confirm(message, exiting ? '退出程序' : '关闭会话', {
      type: 'warning', confirmButtonText: '关闭', cancelButtonText: '取消',
    })
    confirmed = true
  } catch {
    // 取消和 ESC 都必须答复 false，不能让后端一直等待。
  }
  sendCloseConfirm(frame.request_id, confirmed)
})

const loginVisible = ref(false)
const helpLinks = ref({ site: '', forum: '' })
// 默认账号重设弹窗：系统菜单「修改用户名/密码」打开。
// 授权走请求体凭据，因此未登录也能用（不先弹登录框）。
const accountVisible = ref(false)
// 创建新会话弹窗：世界菜单「创建新会话...」打开。
const newSessionVisible = ref(false)
// 触发器测试浮窗（非模态）：会话菜单「触发器测试」打开，结果由后端经 WS 推回终端。
const triggerTestVisible = ref(false)
// 浮窗实例：⌘/Ctrl+/ 需要聚焦它的「测试内容」输入框
const triggerTestRef = ref(null)
// 搜索面板（M5 S5.6-b）：会话菜单「搜索消息」打开；跨会话搜前端消息缓存。
const searchVisible = ref(false)
// 浏览器全屏状态（「视图 → 全屏」菜单的标签与切换依据）。
const isFullscreen = ref(false)
let stopFullscreenWatch = null

// 已登录判据含 refresh：access 只在内存，刷新页面后必然为 null，
// 但 refresh 还在 localStorage，此时点重启应该直接走续期而不是弹登录框。
const isLoggedIn = computed(() => !!(auth.access || auth.refresh))

// 右侧消息 / 顶部 Overview 点击共用的会话跳转逻辑（含后端会话打开）。
const { activateOrOpenSession } = useSessionNavigator({ refreshServerSessions })
// 页内图片预览（原尺寸）：右侧面板点图 → 打开；关闭后恢复原界面。
const previewImage = ref(null)
// 字号设置步进弹窗（视图 → 字号设置）
const fontSizeDialogVisible = ref(false)
function openImagePreview(payload) {
  const src = typeof payload?.src === 'string' ? payload.src : ''
  if (!src) return
  previewImage.value = { src, alt: typeof payload?.alt === 'string' ? payload.alt : '' }
}
function closeImagePreview() {
  previewImage.value = null
}

// 「布局」的 5 个动作：2026-11-30 从顶级菜单降级为「视图 → 布局」二级子项。
// 菜单结构（staticMenus）与分发（onMenuClick）共用这一份，避免两处 key 漂移。
const LAYOUT_MENU_ITEMS = [
  { key: 'split_current', label: '并排打开当前会话' },
  { key: 'tab_left', label: '当前标签左移' },
  { key: 'tab_right', label: '当前标签右移' },
  { key: 'pane_left', label: '当前标签移到左侧分栏' },
  { key: 'pane_right', label: '当前标签移到右侧分栏' },
]

const staticMenus = computed(() => {
  // 会话菜单的可用性随「当前会话 + 该会话连接状态」联动。
  const hasSession = !!store.activeSessionId
  const connected = !!store.eachSession[store.activeSessionId]?.connected
  const helpBase = backendBase()
  const helpDocsHref = `${helpBase}/help/`
  return [
    // 世界：动态数据来自 store.presetSessions（pkuxkx / 风云 / ... 一级项 + char 二级项）。
    // 「订阅会话」也在这个菜单里（第二个分组），不再是顶级菜单。
    { key: 'world', label: '世界', shortcut: 'W' },
    // 系统：分「账号」「服务」两组（灰字组标题，不可点）。
    // 日志项做成 toggle：在日志页时它就是唯一的返回入口（否则用户会被困在日志页）。
    {
      key: 'service',
      label: '系统',
      shortcut: 'C',
      items: [
        { key: 'group_account', label: '账号', group: true },
        // 后端连接入口（2026-12-12）：未登录 = 登录，已登录 = 切换后端地址。
        // 两者是同一个 LoginDialog —— 原本「连接到远程」在世界菜单、「登录」在系统菜单，
        // 指向同一个弹窗；现在合并成一项，放在账号组里语义才对。
        { key: 'connect-remote', label: isLoggedIn.value ? '切换后端地址' : '连接到远程' },
        // 已登录才有「退出登录」
        ...(isLoggedIn.value ? [{ key: 'logout', label: '退出登录' }] : []),
        // 默认账号重设：调框架 PUT /api/v1/auth/default-account（只对默认账号生效），
        // 走请求体凭据授权，所以不随登录态 disabled。
        { key: 'account', label: '修改用户名/密码' },
        { key: 'group_service', label: '服务', group: true },
        { key: 'restart', label: '重启服务器' },
        { key: 'logs', label: '服务端日志', disabled: !isLoggedIn.value },
        { key: 'editor', label: '脚本编辑器' },
        // 配置页：新标签页打开（与脚本编辑器同款）。
        { key: 'config', label: '配置' },
        // 重新加载配置：后端重读用户配置文件 → 合并 → 校验 → 写回内存 → 广播。
        { key: 'reload_config', label: '重新加载配置' },
         // 日志回放：新标签页打开 /replay；与当前是否打开会话无关，只受登录约束。
        { key: 'replay', label: '日志回放', disabled: !isLoggedIn.value },
      ],
    },
    // 会话：全是**会话级**动作。原先放在这里的 4 个开关（输入回显 / 触发标记 /
    // 美化 / 命中调试）写的是全局配置（client.* 与 client.frontend.*），
    // 对所有会话同时生效 —— 已移到「视图 → 显示」。
    { key: 'session', label: '会话', items: [
      { key: 'connect', label: '连接/重新连接', disabled: !hasSession },
      { key: 'disconnect', label: '断开连接', disabled: !hasSession || !connected },
      // 关闭当前会话：发内嵌命令 #close（会话仍连着时后端会回关闭确认请求）
      { key: 'close', label: '关闭当前会话', disabled: !hasSession },
      { key: 'copy_text', label: '复制文本', shortcut: shortcutLabel('copyText') },
      { key: 'copy_ansi', label: '复制ANSI', shortcut: shortcutLabel('copyAnsi') },
      { key: 'clear_buffer', label: '清空会话缓冲', disabled: !hasSession },
      // 搜索消息（M5 S5.6-b）：**跨会话**搜前端消息缓存 → 命中可跳过去。
      // 不限当前会话（搜的就是所有会话的缓存）→ 不按 hasSession 禁用。
      { key: 'search', label: '搜索消息' },
      { key: 'reload', label: '重新加载脚本配置', disabled: !hasSession },
      { key: 'trigger_test', label: '触发器测试', shortcut: shortcutLabel('triggerTest'), disabled: !hasSession },
    ] },
    // 视图：显示开关 / 字体 / 字号 / 布局四个子菜单。
    {
      key: 'view',
      label: '视图',
      shortcut: 'V',
      items: [
        {
          // 「显示」：7 个全局开关（对所有会话生效并落盘）。checked → 菜单项右侧打 √。
          key: 'display',
          label: '显示',
          children: [
            { key: 'echo_input', label: '输入回显', checked: config.echoInput },
            { key: 'show_trigger_marks', label: '触发标记', checked: config.showTriggerMarks },
            { key: 'watcher_debug', label: 'Watcher调试', checked: config.watcherDebug },
            // GMCP 信息：控制后端推送的 GMCP 内容是否显示到终端（默认开）。
            { key: 'gmcp_info', label: 'GMCP信息', checked: config.gmcpInfo },
            // MSDP / MSSP 信息：与 GMCP 同机制，各自独立（默认开）。
            { key: 'msdp_info', label: 'MSDP信息', checked: config.msdpInfo },
            { key: 'mssp_info', label: 'MSSP信息', checked: config.msspInfo },
            // 光标：终端内是否画光标（terminal.show_cursor，默认**不画** ——
            // 终端是只读显示面，见渲染层规范 D-R11）。
            // ⚠️ 渲染层的「画光标」分支尚未实现（TODO）→ 因此，不显示此行配置
            // { key: 'show_cursor', label: '光标', checked: config.showCursor },
          ],
        },
        {
          // 终端主题：与 /config 的 terminal.theme 同源，便于快速切换。
          key: 'theme',
          label: '主题',
          children: [
            ...Object.entries(config.themeCatalog?.themes || { default: { label: '默认' } }).map(([name, item]) => ({
              key: `theme:${name}`,
              label: item?.label || name,
              checked: config.terminalThemeName === name,
            })),
          ],
        },
        {
          key: 'term_font',
          // 标题用通用的「字体」而不是「终端字体」：这个选择同时作用于
          // 终端、状态面板（LinkedSessionStatus）与右侧面板（RightSidebar）三处。
          label: '字体',
          children: [
            // 默认字体写死为映射第一项；实际 @font-face 的 family 是 'PymudMono SC'
            // （无空格，见 fonts.js），后端内置字体不进入 termFonts 清单。
            { key: 'font:default', label: 'Pymud Mono SC（默认）', checked: !termFont.value },
            ...termFonts.value.map((font, index) => ({
              key: `font:${index}`,
              label: `${font.family} · ${font.subfamily}`,
              checked:
                termFont.value?.family === font.family &&
                termFont.value?.subfamily === font.subfamily,
            })),
          ],
        },
        {
          key: 'term_size',
          label: '字号',
          children: [
            // 字号快捷项：点击后菜单保持展开，方便连续点按；边界禁用。
            // 精确输入走「字号设置…」的步进输入框弹窗。
            {
              key: 'font_dec',
              label: '减小字号',
              shortcut: altShortcutLabel('-'),
              disabled: termFontSize.value <= TERM_FONT_SIZE_MIN,
              keepOpen: true,
            },
            {
              key: 'font_inc',
              label: '增大字号',
              shortcut: altShortcutLabel('='),
              disabled: termFontSize.value >= TERM_FONT_SIZE_MAX,
              keepOpen: true,
            },
            {
              key: 'font_size',
              label: `字号设置（${termFontSize.value} px）…`,
            },
          ],
        },
        {
          // 行高倍数：**只作用于终端网格**（格子高 = 字号 × 倍数）。
          // 1.0 = 原口径（格子 2:1）；调大 = 行与行之间留白更多。
          key: 'term_line_height',
          label: '行高',
          children: TERM_LINE_HEIGHT_OPTIONS.map((value) => ({
            key: `lineHeight:${value}`,
            label: `${value.toFixed(1)}×`,
            checked: termLineHeight.value === value,
          })),
        },
        // 布局（2026-11-30 从顶级菜单降级而来）：结构与「终端字体」的 children 同款，
        // 5 个动作条目原样搬入，文案不变。
        { key: 'layout', label: '布局', children: LAYOUT_MENU_ITEMS },
        {
          // 「终端滚动」：连续 / 分屏两种模式，互斥单选（checked 打 √）。
          // 落盘 terminal.scroll_mode（见 docs/design/terminal/terminal-split.md §6.9）。
          key: 'scroll',
          label: '终端滚动',
          children: [
            { key: 'scroll:continuous', label: '连续滚动', checked: config.scrollMode === 'continuous' },
            { key: 'scroll:split', label: '分屏滚动', checked: config.scrollMode === 'split' },
          ],
        },
        {
          // 「取消分屏」：等价于滚轮下滚回到初始锚点的合并动作（docs/design/terminal/terminal-split.md §4.3）。
          // 不做 disabled：未分屏时点了没有副作用，禁用态反而要额外维护响应式状态。
          key: 'split_collapse',
          label: '取消分屏',
          shortcut: shortcutLabel('splitCollapse'),
        },
        {
          // 浏览器全屏：标准 / webkit / moz / ms 前缀由 utils/fullscreen.js 统一兼容；
          // 已全屏时标签切换为「退出全屏」，再次点击退出。
          key: 'fullscreen',
          label: isFullscreen.value ? '退出全屏' : '全屏',
        },
      ],
    },
    {
      key: 'help',
      label: '帮助',
      items: [
        { key: 'help-docs', label: '帮助文档', href: helpDocsHref, external: true },
        { key: 'help-site', label: '主站', href: helpLinks.value.site, external: true, disabled: !helpLinks.value.site },
        { key: 'help-forum', label: '论坛', href: helpLinks.value.forum, external: true, disabled: !helpLinks.value.forum },
      ],
    },
  ]
})

onMounted(async () => {
  layout.start()
  layout.hydrate()
  // 浏览器全屏状态同步（含全屏变化事件：Esc 退出也要把菜单标签改回「全屏」）。
  isFullscreen.value = isBrowserFullscreen()
  stopFullscreenWatch = onFullscreenChange(() => {
    isFullscreen.value = isBrowserFullscreen()
  })
  // 右侧面板集合由 client.frontend.right_panels 决定：配置可能登录后才到达
  // （未登录 GET /config 401），所以跟随 rightPanels 变化建面板；
  // immediate 覆盖「挂载时已登录」，未登录时 rightPanels 为 [] → 右栏空属正常（L1）。
  // 终端历史缓存上限跟随后端 terminal.buffer_lines（三处同源，见 docs/design/terminal/terminal-split.md §6.8）：
  // 配置异步到达 → 写入 session store，已挂载的 XtermView 会把新值同步给 xterm scrollback。
  void config.loadStyles().then(() => store.setBufferLimit(config.bufferLines))
  // 字体清单（「视图 → 字体」菜单用）。
  void loadTermFontList()
  // 「往宽回落」的目标字体（后端内置 PymudMono SC，按 backendBase() 用 FontFace 动态加载）必须就位：
  // 没有它，四象限的往宽回落没有目标 → 框线被画成断续虚线。
  // ⚠️ 与字体清单**解耦**：默认项写死在前端菜单第一项，清单只列运行目录自定义字体。
  void ensureDefaultFontLoaded()
  watch(() => config.rightPanels, (list) => panels.initFromConfig(list), { immediate: true })
  window.addEventListener('keydown', onSplitCollapseShortcut)
  // 比例 / 字号快捷键用捕获阶段：焦点常在命令行 INPUT，需要在输入框处理前接管
  // （Firefox 下事件冒泡到 window 前 defaultPrevented 可能已被置 true）。
  window.addEventListener('keydown', onSplitRatioShortcut, true)
  window.addEventListener('keydown', onFontSizeShortcut, true)
  window.addEventListener('keydown', onCopyShortcut)
  window.addEventListener('keydown', onTriggerTestShortcut)
  void loadWorldData()
  void loadAppInfo()
  connect()
})

/**
 * 加载世界菜单的数据：预设会话组 + 网络列表 + 预设服务器。
 *
 * **竞态防护**：加载是异步的，await 回来时用户可能已经登出 —— 那时把结果写回
 * store 就等于「退出登录后还留着旧菜单」。做法是给每次加载领一个代号
 * （worldLoadSeq）：回来时代号已被覆盖，说明期间发生了新的加载或登出
 * （登出路径会 worldLoadSeq++ 并清空数据），本次结果直接作废。
 */
let worldLoadSeq = 0

async function loadWorldData() {
  const seq = ++worldLoadSeq
  const [sessions, lists, servers] = await Promise.all([
    fetchPresetSessions(),
    fetchNetworkLists(),
    fetchPresetServers(),
  ])
  // 期间发生了更新的加载或登出 → 本次结果作废
  if (seq !== worldLoadSeq) return
  store.setPresetSessions(sessions)
  store.setNetworkLists(lists)
  store.setPresetServers(servers)
}

// 组件卸载时主动断开 WS：避免 useMudSocket 的模块级 socket 单例泄漏到下一次 mount。
// 登出走 watch 路径（access 变 null → disconnect），不会到这里。
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onSplitCollapseShortcut)
  window.removeEventListener('keydown', onSplitRatioShortcut, true)
  window.removeEventListener('keydown', onFontSizeShortcut, true)
  window.removeEventListener('keydown', onCopyShortcut)
  window.removeEventListener('keydown', onTriggerTestShortcut)
  stopFullscreenWatch?.()
  stopFullscreenWatch = null
  setCloseRequestHandler(null)
  messageDialog.reset()
  disconnect()
})

// 只有曾在服务端存在的会话才按快照关标签，避免误关刚创建的本地标签。
watch(
  () => store.serverSessionIds,
  (ids) => {
    for (const sid of store.knownServerIds) {
      if (ids.includes(sid)) continue
      for (const pane of [...panes.panes]) {
        if (pane.tabs.includes(sid)) panes.closeTab(pane.id, sid)
      }
      store.dropSession(sid)
    }
  },
  { immediate: true }
)

// 登录态变化触发 WS 重连：access 从 null→token 立刻 connect，从 token→null 立刻 disconnect。
// 必须在 onMounted 之后再注册 watch —— 默认 immediate:false，初始值的变化不触发，
// onMounted 里的 connect() 已经处理了「挂载时已登录」与「挂载时未登录（早退）」两条路径，
// 这里只接管「挂载后由用户行为（登录/登出）触发的 token 翻转」。
watch(
  () => auth.access,
  async (token) => {
    if (token) {
      layout.hydrate()
      // 字体清单走带鉴权的 GET /fonts：挂载时未登录 401 → []，登录后必须重拉，
      // 否则字体子菜单只剩「默认」一项（与 rightPanels / 世界菜单同类问题）。
      void loadTermFontList()
      void ensureDefaultFontLoaded()
      connect()
      void loadWorldData()
      await refreshServerSessions()
    } else {
      // 作废在途的世界菜单加载：它回来时已经登出，写回 store 就是「登出后还留着旧菜单」
      worldLoadSeq++
      resetRestartReconnectNotice()
      disconnect()
      messageDialog.reset()
      // 注销后不清 sessions，是为了保留终端标签和回滚内容；
      // 但世界菜单的数据来自后端，登出后必须清空。
      store.clearWorldData()
    }
  }
)

// WS 可能先于用户选会话连上（此时不补 subscribe），选中后补发首帧订阅。
watch(
  () => store.activeSessionId,
  async (id) => {
    if (!id) return
    subscribe(id)
    const params = await fetchSessionParams(id)
    store.setSessionParams(id, params)
    // 连接状态：null = 拉取失败（保持旧状态，别误置成「已断开」）。
    const connected = await fetchSessionConnected(id)
    if (connected !== null) store.setConnected(id, connected)
  }
)

// 多栏订阅：上面那条 watch 只订阅「活动会话」（= 焦点栏的当前标签），
// 非焦点栏里打开的标签会话收不到事件 → 那一栏永远是空的，等于半残。
// 这里**新增**一条路径：把分栏里所有标签都订阅一遍。
// 本地记一个已订阅集合，只对没订阅过的 session 发帧（后端是 set.add，幂等，但别刷帧）。
//
// 两个细节：
//   1) 活动会话由上面那条 watch 订阅，这里不重复发帧；
//   2) 断线重连后后端的订阅全没了（框架 manager 在连接断开时清房间），
//      只有活动会话会被自动补订 —— 所以本地集合要在 WS 重连时清空重订，
//      否则其它分栏重连后又是空的。wsStatus 进 watch 源就是为了这个。
const subscribed = new Set()
// 非活动会话也要有 tabstop，渲染链路按会话读它（美化开关走全局配置）。
// 订阅不能等参数：fetchJSON 无超时，接口挂住会让订阅帧永远发不出去 → 终端空白。
// 所以 subscribe 之后才异步补拉，Set 记住已拉过的 id，避免 watcher 反复请求。
const paramsLoaded = new Set()
function loadSessionParams(sid) {
  if (paramsLoaded.has(sid)) return
  paramsLoaded.add(sid)
  void fetchSessionParams(sid).then((params) => store.setSessionParams(sid, params))
}
let wasOpen = false
watch(
  () => `${panes.panes.map((p) => p.tabs.join(',')).join('|')}#${store.wsStatus}`,
  () => {
    const open = store.wsStatus === 'open'
    if (open && !wasOpen) subscribed.clear()
    wasOpen = open
    if (!open) return
    const tabs = new Set(panes.panes.flatMap((p) => p.tabs))
    for (const sid of subscribed) {
      if (!tabs.has(sid) && sid !== store.activeSessionId && unsubscribe(sid)) {
        subscribed.delete(sid)
      }
    }
    for (const pane of panes.panes) {
      for (const sid of pane.tabs) {
        if (subscribed.has(sid)) continue
        // 活动会话由上面那条 watch 订阅，这里不重复发帧
        if (sid === store.activeSessionId) {
          subscribed.add(sid)
          continue
        }
        // WS 没就绪时发不出去（send 会丢弃帧），那就别记进集合，等下次再订
        if (subscribe(sid)) {
          subscribed.add(sid)
          // 订阅已发出，再补拉参数；失败也只回落到后端默认值，不阻塞终端。
          loadSessionParams(sid)
        }
      }
    }
  }
)

/**
 * 拉取服务端会话列表并同步进 store，喂给『订阅会话』菜单。
 * null 表示拉取失败（fetchSessions 用 null 区分失败与「服务端确实没有会话」），
 * 此时**跳过同步**，否则一次网络抖动就会把用户已知的会话全裁掉。
 */
async function refreshServerSessions() {
  const list = await fetchSessions()
  if (list === null) return
  store.setServerSessions(list)
}

// 服务端会话列表以 WS 传输层状态为触发点：握手成功（'open'）才拉，
// 且 3s 固定间隔的自动重连每次都会重新拉一遍，菜单不会停在旧快照上。
// （后端会话是进程内内存 dict，进程重启即清空。）
//
// flush:'sync' 是必需的：默认的 pre-flush 会把「connecting → open」批成同一个 job，
// 回调执行时 oldValue 已是 'open'，比较无变化就不触发 —— 重连若在同一个微任务批次内
// 完成（服务端秒断秒连），列表会静默停在旧快照上。
watch(
  () => store.wsStatus,
  (s) => {
    if (s === 'open') refreshServerSessions()
  },
  { flush: 'sync' }
)

/**
 * 点『订阅会话』里的某一项：订阅该会话并切为主窗口。
 * 无需先让后端创建 —— 后端的 handle_event_subscribe 对已存在的会话直接挂订阅者。
 */
function onSubscribePick(sessionId) {
  if (!sessionId) return
  // 已经是当前会话：watch 不会触发（id 没变），这里显式补发一次订阅帧。
  // 后端是 set.add，重复订阅幂等。
  if (store.activeSessionId === sessionId) {
    subscribe(sessionId)
    return
  }
  // 换了会话：由上面那个 watch 统一发订阅帧，避免一次点击发两帧。
  store.setActive(sessionId, sessionId)
}

/**
 * 建会话并切过去：世界菜单三级（角色）与四级（网络项）共用一条路径。
 *
 * session_id 一律取**后端返回的 name**，不在前端拼 `${group}:${name}`：
 * 后端 SessionContext(name=name) 的 name 就是权威 id（如 "admin"），而推送端
 * session.py 用 self.name 作 _subscribers 的 key。前端若拼 "test:admin",
 * 订阅会挂到错误 key 上，_subscribers.get("admin") 查不到 → 事件全被丢弃。
 */
function openSession(group, name, network) {
  // 点三级（角色）时不带网络参数：调用形态与从前一致（两参），
  // 点四级（网络项）才把 network 带上。
  const pending = network ? createSession(group, name, network) : createSession(group, name)
  return pending
    .then((created) => {
      const id = (created && created.name) || name
      store.setActive(id, name)
      // 新建的会话立刻要在『订阅会话』菜单里带上正确的连接状态点
      refreshServerSessions()
      return created
    })
    .catch((err) => {
      console.error('创建会话失败：', err)
      ElMessage.error(err?.message || `创建会话 ${group}:${name} 失败`)
      // 不再往上抛：调用方不关心返回值，抛出去只会变成 unhandled rejection
      return null
    })
}

function onSessionPick(e) {
  // 世界菜单的三级项（server → char）：向后端创建会话，成功后才切到该会话。
  // group = 上级 server 名，name = 本级 char 名（用于请求）。
  if (!e || !e.group || !e.name) return
  openSession(e.group, e.name, null)
}

/** 世界菜单的四级项（网络项）：建会话时带上选中的出口地址 / 代理。 */
function onNetworkPick(e) {
  if (!e || !e.group || !e.name || !e.network) return
  openSession(e.group, e.name, e.network)
}

/**
 * 「创建新会话…」弹窗建好会话：切到新会话 + 刷新会话列表。
 * （弹窗自己发请求，这里只处理后置动作。）
 */
function onSessionCreated(created) {
  const id = (created && created.name) || ''
  if (!id) return
  store.setActive(id, id)
  refreshServerSessions()
}

/**
 * 退出登录：菜单「退出登录」与状态栏「退出」共用一条路径。
 */
function doLogout() {
  auth.clear()
  // 显式退出后本标签页不再自动尝试本机免密登录（新标签页/新会话仍可自动登录）
  markLocalLoginDismissed()
  ElMessage.success('已退出登录')
}

/**
 * 默认账号重设成功（系统 → 修改用户名/密码）。
 * 新令牌已由 DefaultAccountDialog 写回 auth store，access 变化会触发上面那条
 * watch 重新建连，这里只负责提示。
 */
function onAccountReset(data) {
  ElMessage.success(data?.username ? `默认账号已重设（当前用户名：${data.username}）` : '默认账号已重设')
}

/**
 * 视图 → 显示（全局）的 8 个全局开关。
 *
 * 它们写的是 client.* / client.frontend.* 全局配置（落盘到用户配置层），
 * **对所有会话同时生效**（含之后新建的会话）→ 放在「视图」而不是「会话」菜单下。
 * 切换后要重建会话缓冲：已渲染的行要按新开关重画。
 */
const displayToggles = {
  echo_input: {
    read: () => config.echoInput,
    write: (v) => config.setEchoInput(v),
    error: '更新输入回显设置失败',
  },
  show_trigger_marks: {
    read: () => config.showTriggerMarks,
    write: (v) => config.setShowTriggerMarks(v),
    error: '更新触发标记设置失败',
  },
  watcher_debug: {
    read: () => config.watcherDebug,
    write: (v) => config.setWatcherDebug(v),
    error: '更新命中调试设置失败',
  },
  // GMCP 信息：后端推送的 GMCP 内容是否显示到终端（terminal.gmcp_info，默认开）。
  gmcp_info: {
    read: () => config.gmcpInfo,
    write: (v) => config.setGmcpInfo(v),
    error: '更新GMCP信息设置失败',
  },
  // MSDP / MSSP 信息：与 GMCP 同机制，各自独立（terminal.msdp_info / terminal.mssp_info，默认开）。
  msdp_info: {
    read: () => config.msdpInfo,
    write: (v) => config.setMsdpInfo(v),
    error: '更新MSDP信息设置失败',
  },
  mssp_info: {
    read: () => config.msspInfo,
    write: (v) => config.setMsspInfo(v),
    error: '更新MSSP信息设置失败',
  },
  // 光标：终端内是否画光标（terminal.show_cursor，默认 false）。
  show_cursor: {
    read: () => config.showCursor,
    write: (v) => config.setShowCursor(v),
    error: '更新光标设置失败',
  },
}

/** 切换某个显示开关；返回 false 表示这个 item 不是显示开关。 */
function applyDisplayToggle(item) {
  const toggle = displayToggles[item]
  if (!toggle) return false
  const enabled = !toggle.read()
  toggle.write(enabled)
    .then(() => import('../composables/useMudSocket.js'))
    .then(({ toLineRecords }) => store.rebuildBuffers(config.frameConfig, toLineRecords))
    .catch((err) => ElMessage.error(err?.message || toggle.error))
  return true
}

function safeHttpHref(value) {
  const link = linkFor('website', String(value || ''))
  return link && link.external ? link.href : ''
}

async function loadAppInfo() {
  try {
    const info = await fetchAppInfo()
    helpLinks.value = {
      site: safeHttpHref(info?.website),
      forum: safeHttpHref(info?.forum),
    }
  } catch {
    helpLinks.value = { site: '', forum: '' }
  }
}

/**
 * 顶栏静态菜单分发。「系统」和「视图」菜单有真实动作；
 * 其余顶级菜单（世界）走各自的专用回调。
 */
function onMenuClick({ menu, item }) {
  if (menu === 'session' && ['connect', 'disconnect', 'reload', 'close'].includes(item)) {
    // 「关闭当前会话」走内嵌命令 #close：会话仍连着时后端会回关闭确认请求，
    // 前端弹确认框，用户确认后才真正关闭（与命令行敲 #close 完全同一条路径）。
    const command = { connect: '#connect', disconnect: '#disconnect', reload: '#reload', close: '#close' }[item]
    if (!sendCommand(store.activeSessionId ?? '', command)) {
      ElMessage.warning('WebSocket 未就绪，命令未发送')
    }
    return
  }
  if (menu === 'session' && (item === 'copy_text' || item === 'copy_ansi')) {
    void runCopy(item === 'copy_ansi' ? 'ansi' : 'text')
    return
  }
  if (menu === 'session' && item === 'clear_buffer') {
    store.clearSessionBuffer(store.activeSessionId)
    return
  }
  if (menu === 'session' && item === 'trigger_test') {
    triggerTestVisible.value = true
    return
  }
  if (menu === 'session' && item === 'search') {
    searchVisible.value = true
    return
  }
  if (menu === 'service' && item === 'editor') {
    window.open('/editor', '_blank')
    return
  }
  if (menu === 'service' && item === 'config') {
    window.open('/config', '_blank')
    return
  }
  if (menu === 'service' && item === 'replay') {
    if (!isLoggedIn.value) return
    window.open('/replay', '_blank')
    return
  }
  if (menu === 'service' && item === 'reload_config') {
    void handleReloadConfig()
    return
  }
  // 视图：显示开关（8 个全局开关）/ 字体 / 字号。
  // MenuBar emit 的 menu 是**顶级 key**，「显示」是视图的子项 → item 就是子项的 key。
  // 显示开关必须排在 font:/size: 分支之前 —— 那两个分支结尾有无条件 return，
  // 放后面就永远轮不到显示开关。
  if (menu === 'view' && typeof item === 'string' && applyDisplayToggle(item)) {
    return
  }
  // 视图：布局 / 字体 / 字号。MenuBar emit 的 menu 是**顶级 key**，
  // 「布局」2026-11-30 降级为视图子项后这里收到的是 'view'。
  // 布局 key 无前缀、font:/size: 带前缀，两类天然不冲突 —— 布局分支必须放在最前，
  // 否则会被下面 font: 分支之后的无条件 return 挡住（永远到不了）。
  if (menu === 'view' && typeof item === 'string' && LAYOUT_MENU_ITEMS.some((i) => i.key === item)) {
    const pane = panes.panes.find((p) => p.id === panes.focusedPaneId) || panes.panes[0]
    const sid = pane?.activeTabId || store.activeSessionId
    const idx = pane?.tabs.indexOf(sid) ?? -1
    if (!sid || idx < 0) return
    const pos = panes.panes.indexOf(pane)
    switch (item) {
      case 'split_current':
        panes.splitOut(sid, pane.id)
        break
      case 'tab_left':
        if (idx > 0) panes.moveTab(sid, pane.id, idx - 1)
        break
      case 'tab_right':
        if (idx < pane.tabs.length - 1) panes.moveTab(sid, pane.id, idx + 2)
        break
      case 'pane_left':
        if (pos > 0) panes.moveTab(sid, panes.panes[pos - 1].id, -1)
        break
      case 'pane_right':
        if (pos < panes.panes.length - 1) panes.moveTab(sid, panes.panes[pos + 1].id, -1)
        break
    }
    return
  }
  // 视图：终端滚动模式（连续 / 分屏）。落盘到 terminal.scroll_mode 并立即生效
  // （见 docs/design/terminal/terminal-split.md §6.9）。必须排在下面「字体 / 字号」分支之前 ——
  // 那个分支对任意 view 子项都无条件 return，放后面就永远轮不到。
  // 视图：取消分屏（等价于滚轮下滚回到初始锚点）。
  // ⚠️ 走**会话 store** 的接口，不走 v1 时代的终端注册表 —— v2 的自研终端
  // 没有注册进去，注册表里零条目 → 走它必然是死路径（点了没反应）。
  if (menu === 'view' && item === 'split_collapse') {
    store.collapseSplit(store.activeSessionId)
    return
  }
  if (menu === 'view' && typeof item === 'string' && item.startsWith('theme:')) {
    const name = item.slice('theme:'.length)
    config.setTerminalTheme(name).catch((err) => ElMessage.error(err?.message || '更新终端主题失败'))
    return
  }
  if (menu === 'view' && typeof item === 'string' && item.startsWith('scroll:')) {
    const mode = item.slice('scroll:'.length)
    config
      .setScrollMode(mode)
      .catch((err) => ElMessage.error(err?.message || '更新终端滚动模式失败'))
    return
  }
  // 视图：浏览器全屏（标准 / 各浏览器前缀由 utils/fullscreen.js 兼容；
  // 必须在点击事件同步调用链里发起请求，满足用户手势要求）。
  if (menu === 'view' && item === 'fullscreen') {
    void toggleFullscreen()
      .then((result) => {
        if (result?.ok) {
          isFullscreen.value = result.active === true
        } else {
          ElMessage.warning(fullscreenErrorMessage(result))
        }
      })
      .catch((err) => ElMessage.error(err?.message || '全屏操作失败'))
    return
  }
  // 视图：字体 / 字号。子菜单 emit 的 item 是 font:<下标>；字号项是 font_dec / font_inc / font_size。
  if (menu === 'view' && typeof item === 'string') {
    if (item === 'font_dec') {
      stepTermFontSize(-1)
      return
    }
    if (item === 'font_inc') {
      stepTermFontSize(1)
      return
    }
    if (item === 'font_size') {
      fontSizeDialogVisible.value = true
      return
    }
    if (item === 'font:default') {
      void selectTermFont(null)
      return
    }
    if (item.startsWith('font:')) {
      const font = termFonts.value[Number(item.slice(5))]
      if (font) {
        // 加载失败时 selectTermFont 保持原字体不动，只提示一下
        void selectTermFont(font).then((loaded) => {
          if (!loaded) ElMessage.warning('字体加载失败，已保持当前字体')
        })
      }
      return
    }
    // 视图：行高倍数（以字体行框标准值为基准 0.8–1.2 倍）。只影响终端网格（src/termMetrics.js）。
    if (item.startsWith('lineHeight:')) {
      selectTermLineHeight(Number(item.slice('lineHeight:'.length)))
      return
    }
    return
  }
  // 世界菜单：创建新会话弹窗（表单按后端 SessionCreateByInputModel）。
  // 「连接到远程」已移到「系统 → 账号」组（connect-remote）。
  if (menu === 'world' && item === 'create-session') {
    newSessionVisible.value = true
    return
  }
  if (menu !== 'service') return
  switch (item) {
    case 'connect-remote':
      // 未登录 = 登录，已登录 = 切换后端地址 —— 同一个 LoginDialog。
      // 与状态栏「点击登录」共用同一个窗。
      loginVisible.value = true
      break
    case 'logout':
      doLogout()
      break
    case 'account':
      accountVisible.value = true
      break
    case 'logs':
      if (!isLoggedIn.value) break
      window.open('/replay?src=logs', '_blank')
      break
    case 'restart':
      handleRestart()
      break
  }
}

/**
 * 复制：菜单与快捷键共用一条路径。当前会话 = store.activeSessionId，
 * 终端实例从注册表按 sid 取（选中行与内容都在那一侧的 xterm 里）。
 */
async function runCopy(kind) {
  return copyWithFeedback(kind, getTerminal(store.activeSessionId), { sessionId: store.activeSessionId })
}

/**
 * 搜索面板点了某条命中（M5 S5.6-b）→ **切到那个会话**并跳过去。
 *
 * ⚠️ **顺序要紧**：先把会话开出来（`ensureTab` 幂等 —— 已经在某一栏里就就地激活），
 *   再登记跳转请求 —— 终端组件换会话后会重建（RIS + 全量重写），
 *   跳转请求必须在**重建之后**被消费，否则算出来的绝对行号是旧内容的。
 *   登记在 store 上、由那个会话的终端组件取走 → 天然满足这个顺序。
 */
function onSearchGoto({ sessionId, messageIndex } = {}) {
  if (!sessionId) return
  panes.ensureTab(sessionId)
  store.requestGoto(sessionId, messageIndex)
}

/** ⌘/Ctrl+C 复制文本、⌘/Ctrl+R 复制 ANSI；平台由快捷键表判定，带 Alt 一律忽略。 */
/**
 * Ctrl+Z：
 *   · 分屏态 → 取消当前会话的上下分屏（等价于滚轮下滚回初始锚点）；
 *   · 连续滚动模式且视口离开底部 → 回到最底部；
 *   · 已在底部 / 分屏未展开 → 不拦截（仍是终端 / 输入框里的一个按键）。
 */
function onSplitCollapseShortcut(event) {
  if (!matchesShortcut(event, 'splitCollapse')) return
  if (isInEditor(event)) return
  // 对话框里的输入框仍归它自己（弹窗内的撤销不能被抢）
  if (event.target?.closest?.('.el-dialog, [role="dialog"]')) return
  const sid = store.activeSessionId
  // 分屏态下**连命令输入框也让路**：点终端后焦点一定在命令行（TerminalPane 会把焦点交回去），
  // 若继续按「输入框内不抢」的老规则，快捷键实际永远按不响（2026-12-14 实测）。
  // 只在分屏态才拦，其余时刻输入框的撤销行为不变。
  if (store.isSplitExpanded(sid)) {
    event.preventDefault()
    store.collapseSplit(sid)
    return
  }
  // 连续滚动模式：Ctrl+Z 回到最底部（仅视口确实离开底部时接管）。
  if (config.scrollMode !== 'continuous') return
  const terminal = getTerminal(sid)
  if (typeof terminal?.returnToLatest !== 'function') return
  if (!terminal.returnToLatest()) return
  event.preventDefault()
}

/**
 * 全局面板快捷键的目标守卫：编辑器 / 弹窗 / contentEditable / 普通表单控件不抢键。
 *
 * 命令行输入框（焦点通常常驻这里）可按调用方决定放行：
 * - 分屏比例（Shift+↑/↓）与字号（Alt+= / Alt+-）都需要在命令行聚焦时生效；
 * - 其它输入框（搜索 / 表单 / 弹窗）保留原生行为。
 */
function isPanelShortcutBlocked(event, { allowCommandLine = false } = {}) {
  if (isInEditor(event)) return true
  const target = event.target
  if (!target) return false
  if (target.isContentEditable) return true
  if (typeof target.closest !== 'function') return false
  if (target.closest('[contenteditable="true"]')) return true
  if (target.closest('.el-dialog, [role="dialog"]')) return true
  const field = target.closest('input, textarea, select')
  if (field && !(allowCommandLine && field.closest('[data-command-line]'))) return true
  return false
}

/**
 * Shift+↑ / Shift+↓：调整上半屏占比（分屏展开时由活动终端按实际行数每次 ±1 行）。
 *
 * 方向：↑ 分屏线上移（上半屏变小，direction=-1）；↓ 分屏线下移（上半屏变大，direction=+1）。
 * 分屏展开时即使焦点在命令行输入框也优先给分屏（捕获阶段接管并 stopPropagation，
 * 避免命令行的 ↑/↓ 历史处理器再收到）；非分屏时 API 返回 false → 放行给输入框。
 *
 * 按 `event.code` 匹配（物理键位稳定），以捕获阶段注册。
 */
function onSplitRatioShortcut(event) {
  if (!event || event.defaultPrevented || event.isComposing) return
  if (!event.shiftKey || event.altKey || event.ctrlKey || event.metaKey) return
  if (event.repeat) return
  let direction = 0
  if (event.code === 'ArrowUp') direction = -1
  else if (event.code === 'ArrowDown') direction = 1
  else if (!event.code && event.key === 'ArrowUp') direction = -1
  else if (!event.code && event.key === 'ArrowDown') direction = 1
  if (!direction) return
  if (isPanelShortcutBlocked(event, { allowCommandLine: true })) return
  const sid = store.activeSessionId
  const terminal = sid ? getTerminal(sid) : null
  if (typeof terminal?.adjustSplitRatio !== 'function') return
  if (terminal.adjustSplitRatio(direction)) {
    event.preventDefault()
    event.stopPropagation()
  }
}

/**
 * Alt+= / Alt+-：增大 / 减小字号（每次 1px，6–20 钳制）。
 *
 * 按 `event.code` 匹配（macOS Option 组合下 `event.key` 可能是 `≠` / `–`）；
 * 命令行输入框放行（焦点常驻）；编辑器 / 弹窗 / 其它输入框不抢键。
 * 以捕获阶段注册：避免 Firefox 下输入框先置 defaultPrevented 导致漏判。
 */
function onFontSizeShortcut(event) {
  if (!event || event.defaultPrevented || event.isComposing) return
  if (!event.altKey || event.ctrlKey || event.metaKey) return
  if (event.repeat) return
  let direction = 0
  if (event.code === 'Equal' || event.code === 'NumpadAdd') direction = 1
  else if (event.code === 'Minus' || event.code === 'NumpadSubtract') direction = -1
  else if (event.key === '=' || event.key === '+') direction = 1
  else if (event.key === '-') direction = -1
  if (!direction) return
  if (isPanelShortcutBlocked(event, { allowCommandLine: true })) return
  event.preventDefault()
  stepTermFontSize(direction)
}

function onCopyShortcut(event) {
  const copyAnsiHit = matchesShortcut(event, 'copyAnsi')
  const copyTextHit = matchesShortcut(event, 'copyText')
  if (!copyAnsiHit && !copyTextHit) return
  if (copyAnsiHit) {
    // 浏览器默认会把 Ctrl+R 当刷新，必须无条件拦掉
    event.preventDefault()
    void runCopy('ansi')
    return
  }
  const terminal = getTerminal(store.activeSessionId)
  // 没有选区就不拦：命令输入框里选中文字仍要走浏览器默认复制
  if (!terminal || (typeof terminal.hasSelection === 'function' ? !terminal.hasSelection() : false)) return
  // 选区在上半屏（分屏历史窗）→ 不拦，交给浏览器原生 copy：HistoryPane 的 @copy 会同时写
  // text/plain 与 text/html（粘贴到富文本保留颜色），走 runCopy 只剩纯文本。
  if (typeof terminal.selectionInPane === 'function' && terminal.selectionInPane()) return
  event.preventDefault()
  void runCopy('text')
}

/**
 * ⌘/Ctrl+/ 打开触发器测试浮窗（已打开则聚焦「测试内容」输入框）。
 *
 * 输入框 / CodeMirror 内**不拦截**：那里 '/' 就是个普通字符，
 * 抢走会打乱用户正在写的东西（触发器测试的浮窗自己也有输入框）。
 */
function onTriggerTestShortcut(event) {
  if (!matchesShortcut(event, 'triggerTest')) return
  if (isInEditor(event)) return
  const target = event.target
  if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable)) {
    return
  }
  event.preventDefault()
  void openOrFocusTriggerTest()
}

/** 打开浮窗；已经开着就把焦点送进「测试内容」输入框。 */
async function openOrFocusTriggerTest() {
  if (!triggerTestVisible.value) {
    triggerTestVisible.value = true
    await nextTick()
  }
  triggerTestRef.value?.focusText()
}

/**
 * 重新加载配置：后端重读用户配置文件 → 合并 → 校验 → 写回内存 → 广播。
 *
 * 首页读的是 terminal.* / client.*，所以重载后要把首页这份缓存也刷新掉
 * （store.loadStyles 的一次性 loaded 标志要能被绕过）。
 */
async function handleReloadConfig() {
  if (!isLoggedIn.value) {
    loginVisible.value = true
    return
  }
  try {
    await config.reloadConfig()
    ElMessage.success('配置已重新加载')
  } catch (err) {
    ElMessage.error(err?.message || '重新加载配置失败')
  }
}

// 重启后的重连成功提示：重启请求返回时旧 WS 仍可能是 open，必须观察到一次
// 非 open（断开 / 重连中）后的下一次 open 才算真正重连成功，避免把旧连接误判成功。
let restartReconnectPending = false
let restartSawDisconnect = false

function armRestartReconnectNotice() {
  restartReconnectPending = true
  restartSawDisconnect = store.wsStatus !== 'open'
}

function resetRestartReconnectNotice() {
  restartReconnectPending = false
  restartSawDisconnect = false
}

watch(
  () => store.wsStatus,
  (status) => {
    if (!restartReconnectPending) return
    if (status !== 'open') {
      restartSawDisconnect = true
      return
    }
    if (!restartSawDisconnect) return
    resetRestartReconnectNotice()
    ElMessage.success('服务端重启完成，重连成功')
  }
)

/**
 * 重启服务端。
 * 1) 没登录先弹登录框——restart 端点有 get_current_user 依赖，直接打过去只会 401。
 * 2) 二次确认：这会断开所有 MUD 连接并清空服务端会话。
 * 3) 成功后服务端 os.execv 原地重启，WS 由 useMudSocket 的 3s 自动重连接管。
 */
async function handleRestart() {
  if (!isLoggedIn.value) {
    loginVisible.value = true
    return
  }
  try {
    await ElMessageBox.confirm(
      '重启会断开所有 MUD 连接并清空服务端会话，确定继续吗？',
      '重启服务器',
      { type: 'warning', confirmButtonText: '重启', cancelButtonText: '取消' }
    )
  } catch {
    return // 用户取消
  }
  try {
    await restartServer()
    ElMessage.success('服务端重启中，正在重连…')
    armRestartReconnectNotice()
  } catch (err) {
    ElMessage.error(err?.message || '重启失败')
  }
}
</script>

<template>
  <div :style="[themeVars, typographyVars]" class="pymud-main h-screen w-screen">
    <!--
      主题变量挂在**这一层**（主窗体根节点）上，而不是只挂 AppShell：
      触发器测试浮窗是 AppShell 的**兄弟**节点（浮窗要盖在终端上、不能被 AppShell
      的 overflow-hidden 裁掉），只给 AppShell 挂变量的话浮窗拿不到 var(--pymud-window-bg)
      —— 它的底色会退回 :root 的默认值（等于不跟随主题）。
      作用域仍限于本组件：路由切到 /editor / /replay / /config 时本节点被卸载，
      变量随之消失，那几页不受影响。
    -->
    <AppShell>
      <template #menu>
        <MenuBar
          :staticMenus="staticMenus"
          :presetSessions="store.presetSessions"
          :serverSessions="store.sessions"
          :activeSessionId="store.activeSessionId"
          :ipList="store.networkLists.ipList"
          :proxyList="store.networkLists.proxyList"
          :multiport="store.networkLists.multiport"
          :canCreateSession="isLoggedIn"
          @session-pick="onSessionPick"
          @subscribe-pick="onSubscribePick"
          @refresh-sessions="refreshServerSessions"
          @network-pick="onNetworkPick"
          @menu-click="onMenuClick"
        />
      </template>
      <template #toolbar>
        <GlobalToolbar @session-picked="activateOrOpenSession" />
      </template>
      <template #workspace>
        <MainWorkspace />
      </template>
      <template #command>
        <CommandLineInput />
      </template>
      <template #sidebar>
        <RightSidebar
          @session-picked="activateOrOpenSession"
          @image-open="openImagePreview"
        />
      </template>
      <template #status>
        <StatusBar @login="loginVisible = true" @logout="doLogout" />
      </template>
    </AppShell>

    <LoginDialog v-model="loginVisible" @success="ElMessage.success('登录成功')" />
    <DefaultAccountDialog v-model="accountVisible" @success="onAccountReset" />
    <NewSessionDialog
      v-model="newSessionVisible"
      :ipList="store.networkLists.ipList"
      :proxyList="store.networkLists.proxyList"
      :presetServers="store.presetServers"
      @created="onSessionCreated"
    />
    <FontSizeDialog v-model="fontSizeDialogVisible" />
    <TriggerTestDialog ref="triggerTestRef" v-model="triggerTestVisible" :session-name="store.activeSessionId || ''" />
    <!-- 全局消息弹窗（#message / #mess 经 WS mud.app.message.show 触发） -->
    <MessageDialog />
    <!--
      搜索面板（M5 S5.6-b）：AppShell 的**兄弟**节点 —— 浮在终端之上，
      不能被 AppShell 的 overflow-hidden 裁掉（与触发器测试浮窗同款）。
    -->
    <SearchBar v-if="searchVisible" @goto="onSearchGoto" @close="searchVisible = false" />
    <!-- 图片预览弹窗：与 AppShell 同层，继承根节点主题变量并盖住整个主界面。 -->
    <ImagePreviewOverlay
      v-if="previewImage"
      :src="previewImage.src"
      :alt="previewImage.alt"
      @close="closeImagePreview"
    />
  </div>
</template>
