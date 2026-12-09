<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { createSession, fetchPresetSessions, fetchSessionConnected, fetchSessionParams, fetchSessions } from '../api/sessions.js'
import { restartServer } from '../api/lifecycle.js'
import { useSessionStore } from '../stores/session.js'
import { usePanesStore } from '../stores/panes.js'
import { useAuthStore } from '../stores/auth.js'
import { useLayoutStore } from '../stores/layout.js'
import { useConfigStore } from '../stores/config.js'
import { usePanelsStore } from '../stores/panels.js'
import { useMudSocket, setCloseRequestHandler } from '../composables/useMudSocket.js'
import { getTerminal } from '../composables/terminalRegistry.js'
import { copyWithFeedback } from '../composables/copyFeedback.js'
import { matchesShortcut, shortcutLabel, isInEditor } from '../utils/shortcuts.js'
import {
  TERM_FONT_SIZE_OPTIONS,
  loadTermFontList,
  selectTermFont,
  selectTermFontSize,
  termFont,
  termFontSize,
  termFonts,
} from '../termFont.js'
import AppShell from '../components/AppShell.vue'
import MenuBar from '../components/MenuBar.vue'
import GlobalToolbar from '../components/GlobalToolbar.vue'
import MainWorkspace from '../components/MainWorkspace.vue'
import LogPanel from '../components/LogPanel.vue'
import LoginDialog from '../components/LoginDialog.vue'
import TriggerTestDialog from '../components/TriggerTestDialog.vue'
import CommandLineInput from '../components/CommandLineInput.vue'
import RightSidebar from '../components/RightSidebar.vue'
import StatusBar from '../components/StatusBar.vue'

const store = useSessionStore()
const panes = usePanesStore()
const auth = useAuthStore()
const layout = useLayoutStore()
const config = useConfigStore()
const panels = usePanelsStore()
const { connect, disconnect, subscribe, unsubscribe, sendCommand, sendCloseConfirm } = useMudSocket()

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

// 主工作区视图：终端（默认）/ 服务端日志。
// 用 view 切换而非新增路由——顶栏菜单与状态栏常驻，不重构布局。
const activeView = ref('terminal')
const loginVisible = ref(false)
// 触发器测试浮窗（非模态）：会话菜单「触发器测试」打开，结果由后端经 WS 推回终端。
const triggerTestVisible = ref(false)
// 浮窗实例：⌘/Ctrl+/ 需要聚焦它的「测试内容」输入框
const triggerTestRef = ref(null)

// 已登录判据含 refresh：access 只在内存，刷新页面后必然为 null，
// 但 refresh 还在 localStorage，此时点重启应该直接走续期而不是弹登录框。
const isLoggedIn = computed(() => !!(auth.access || auth.refresh))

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
  return [
    // 世界：动态数据来自 store.presetSessions（pkuxkx / 风云 / ... 一级项 + char 二级项）
    { key: 'world', label: '世界', shortcut: 'W' },
    // 订阅会话：items 不是静态项，来自服务端会话列表（GET /api/v1/pymud/session）
    { key: 'subscribe', label: '订阅会话', shortcut: 'S' },
    // 系统：重启 / 登录 / 视图入口，都依赖登录态或视图状态，统一收在这里分发。
    // 日志项做成 toggle：在日志页时它就是唯一的返回入口（否则用户会被困在日志页）。
    {
      key: 'service',
      label: '系统',
      shortcut: 'C',
      items: [
        { key: 'restart', label: '重启服务器' },
        isLoggedIn.value
          ? { key: 'logout', label: '退出登录' }
          : { key: 'login', label: '登录' },
        activeView.value === 'logs'
          ? { key: 'terminal', label: '返回会话窗口' }
          : { key: 'logs', label: '服务端日志' },
        { key: 'editor', label: '脚本编辑器' },
      ],
    },
    { key: 'session', label: '会话', items: [
      { key: 'connect', label: '连接/重新连接', disabled: !hasSession },
      { key: 'disconnect', label: '断开连接', disabled: !hasSession || !connected },
      { key: 'echo_input', label: `输入回显：${config.echoInput ? '开' : '关'}` },
      { key: 'show_trigger_marks', label: `触发标记：${config.showTriggerMarks ? '开' : '关'}` },
      { key: 'beautify', label: `美化：${config.beautify ? '开' : '关'}` },
      { key: 'copy_text', label: '复制文本', shortcut: shortcutLabel('copyText') },
      { key: 'copy_ansi', label: '复制ANSI', shortcut: shortcutLabel('copyAnsi') },
      { key: 'clear_buffer', label: '清空会话缓冲', disabled: !hasSession },
      { key: 'reload', label: '重新加载脚本配置', disabled: !hasSession },
      { key: 'trigger_test', label: '触发器测试', shortcut: shortcutLabel('triggerTest'), disabled: !hasSession },
    ] },
    // 视图：布局 / 字体 / 字号三个子菜单。字体与勾选都直接读 termFont.js 的全局选择，
    // 字体列表来自 GET /api/v1/pymud/fonts（失败为 []，子菜单只剩「默认」）。
    {
      key: 'view',
      label: '视图',
      shortcut: 'V',
      items: [
        {
          key: 'term_font',
          // 标题用通用的「字体」而不是「终端字体」：这个选择同时作用于
          // 终端、状态面板（LinkedSessionStatus）与右侧面板（RightSidebar）三处。
          label: '字体',
          children: [
            // 展示名用用户拍板的文案；实际 @font-face 的 family 是 'PymudMono SC'（无空格，见 fonts.js）
            { key: 'font:default', label: '默认（Pymud Mono SC）', checked: !termFont.value },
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
          // 同上：字号也同时作用于终端与两处面板。
          label: '字号',
          children: TERM_FONT_SIZE_OPTIONS.map((size) => ({
            key: `size:${size}`,
            label: String(size),
            checked: termFontSize.value === size,
          })),
        },
        // 布局（2026-11-30 从顶级菜单降级而来）：结构与「终端字体」的 children 同款，
        // 5 个动作条目原样搬入，文案不变。
        { key: 'layout', label: '布局', children: LAYOUT_MENU_ITEMS },
      ],
    },
  ]
})

onMounted(async () => {
  layout.start()
  layout.hydrate()
  // 右侧面板集合由 client.frontend.right_panels 决定：配置可能登录后才到达
  // （未登录 GET /config 401），所以跟随 rightPanels 变化建面板；
  // immediate 覆盖「挂载时已登录」，未登录时 rightPanels 为 [] → 右栏空属正常（L1）。
  void config.loadStyles()
  void loadTermFontList()
  watch(() => config.rightPanels, (list) => panels.initFromConfig(list), { immediate: true })
  window.addEventListener('keydown', onCopyShortcut)
  window.addEventListener('keydown', onTriggerTestShortcut)
  store.setPresetSessions(await fetchPresetSessions())
  connect()
})

// 组件卸载时主动断开 WS：避免 useMudSocket 的模块级 socket 单例泄漏到下一次 mount。
// 登出走 watch 路径（access 变 null → disconnect），不会到这里。
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onCopyShortcut)
  window.removeEventListener('keydown', onTriggerTestShortcut)
  setCloseRequestHandler(null)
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
      connect()
      store.setPresetSessions(await fetchPresetSessions())
      await refreshServerSessions()
    } else {
      disconnect()
      store.setPresetSessions({})
      // 注销后不清 sessions，是为了保留终端标签和回滚内容。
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
  // 日志页下订阅会话 = 用户要看这个会话：必须一起把视图切回终端，
  // 否则 activeSessionId 变了、界面还停在日志页。
  activeView.value = 'terminal'
  // 已经是当前会话：watch 不会触发（id 没变），这里显式补发一次订阅帧。
  // 后端是 set.add，重复订阅幂等。
  if (store.activeSessionId === sessionId) {
    subscribe(sessionId)
    return
  }
  // 换了会话：由上面那个 watch 统一发订阅帧，避免一次点击发两帧。
  store.setActive(sessionId, sessionId)
}

function onSessionPick(e) {
  // 世界菜单的二级项（server → char）：向后端创建会话，成功后才切到该会话。
  // group = 上级 server 名，name = 本级 char 名（用于请求）。
  //
  // session_id 一律取**后端返回的 name**，不在前端拼 `${group}:${name}`：
  // 后端 SessionContext(name=name) 的 name 就是权威 id（如 "admin"），而推送端
  // session.py 用 self.name 作 _subscribers 的 key。前端若拼 "test:admin"，
  // 订阅会挂到错误 key 上，_subscribers.get("admin") 查不到 → 事件全被丢弃。
  if (!e || !e.group || !e.name) return
  createSession(e.group, e.name)
    .then((created) => {
      const id = (created && created.name) || e.name
      store.setActive(id, e.name)
      // 新建会话就是要看它：日志页下也要切回终端
      activeView.value = 'terminal'
      // 新建的会话立刻要在『订阅会话』菜单里带上正确的连接状态点
      refreshServerSessions()
    })
    .catch((err) => {
      console.error('创建会话失败：', err)
      ElMessage.error(err?.message || `创建会话 ${e.group}:${e.name} 失败`)
    })
}

/**
 * 退出登录：菜单「退出登录」与状态栏「退出」共用一条路径。
 */
function doLogout() {
  auth.clear()
  ElMessage.success('已退出登录')
}

/**
 * 顶栏静态菜单分发。「系统」和「视图 → 布局」菜单有真实动作；
 * 其余顶级菜单（世界 / 订阅会话）走各自的专用回调。
 */
function onMenuClick({ menu, item }) {
  if (menu === 'session' && ['connect', 'disconnect', 'reload'].includes(item)) {
    const command = { connect: '#connect', disconnect: '#disconnect', reload: '#reload' }[item]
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
  if (menu === 'session' && item === 'echo_input') {
    const enabled = !config.echoInput
    config.setEchoInput(enabled)
      .then(() => import('../composables/useMudSocket.js'))
      .then(({ toLineRecords }) => store.rebuildBuffers(config.frameConfig, toLineRecords))
      .catch((err) => ElMessage.error(err?.message || '更新输入回显设置失败'))
    return
  }
  if (menu === 'session' && item === 'show_trigger_marks') {
    const enabled = !config.showTriggerMarks
    config.setShowTriggerMarks(enabled)
      .then(() => import('../composables/useMudSocket.js'))
      .then(({ toLineRecords }) => store.rebuildBuffers(config.frameConfig, toLineRecords))
      .catch((err) => ElMessage.error(err?.message || '更新触发标记设置失败'))
    return
  }
  if (menu === 'session' && item === 'beautify') {
    const enabled = !config.beautify
    config.setBeautify(enabled)
      .then(() => import('../composables/useMudSocket.js'))
      .then(({ toLineRecords }) => store.rebuildBuffers(config.frameConfig, toLineRecords))
      .catch((err) => ElMessage.error(err?.message || '更新美化设置失败'))
    return
  }
  if (menu === 'session' && item === 'trigger_test') {
    triggerTestVisible.value = true
    return
  }
  if (menu === 'service' && item === 'editor') {
    window.open('/editor', '_blank')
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
  // 视图：字体 / 字号。子菜单 emit 的 item 是 font:<下标> / size:<档位>。
  if (menu === 'view' && typeof item === 'string') {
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
    if (item.startsWith('size:')) {
      selectTermFontSize(Number(item.slice(5)))
    }
    return
  }
  // 世界菜单第一项：与状态栏「点击登录」、系统菜单「登录」共用同一个登录窗。
  if (menu === 'world' && item === 'connect-remote') {
    loginVisible.value = true
    return
  }
  if (menu !== 'service') return
  switch (item) {
    case 'login':
      loginVisible.value = true
      break
    case 'logout':
      doLogout()
      break
    case 'logs':
      activeView.value = 'logs'
      break
    case 'terminal':
      activeView.value = 'terminal'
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
  return copyWithFeedback(kind, getTerminal(store.activeSessionId))
}

/** ⌘/Ctrl+C 复制文本、⌘/Ctrl+R 复制 ANSI；平台由快捷键表判定，带 Alt 一律忽略。 */
function onCopyShortcut(event) {
  const 复制ANSI = matchesShortcut(event, 'copyAnsi')
  const 复制文本 = matchesShortcut(event, 'copyText')
  if (!复制ANSI && !复制文本) return
  if (复制ANSI) {
    // 浏览器默认会把 Ctrl+R 当刷新，必须无条件拦掉
    event.preventDefault()
    void runCopy('ansi')
    return
  }
  const terminal = getTerminal(store.activeSessionId)
  // 没有选区就不拦：命令输入框里选中文字仍要走浏览器默认复制
  if (!terminal || (typeof terminal.hasSelection === 'function' ? !terminal.hasSelection() : false)) return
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
  } catch (err) {
    ElMessage.error(err?.message || '重启失败')
  }
}
</script>

<template>
  <AppShell>
    <template #menu>
      <MenuBar
        :staticMenus="staticMenus"
        :presetSessions="store.presetSessions"
        :serverSessions="store.sessions"
        :activeSessionId="store.activeSessionId"
        @session-pick="onSessionPick"
        @subscribe-pick="onSubscribePick"
        @refresh-sessions="refreshServerSessions"
        @menu-click="onMenuClick"
      />
    </template>
    <template #toolbar>
      <GlobalToolbar />
    </template>
    <template #workspace>
      <LogPanel v-if="activeView === 'logs'" @back="activeView = 'terminal'" />
      <MainWorkspace v-else />
    </template>
    <!-- 日志视图下隐藏终端专属控件：命令行对日志页没有意义 -->
    <template v-if="activeView !== 'logs'" #command>
      <CommandLineInput />
    </template>
    <template v-if="activeView !== 'logs'" #sidebar>
      <RightSidebar />
    </template>
    <template #status>
      <StatusBar @login="loginVisible = true" @logout="doLogout" />
    </template>
  </AppShell>

  <LoginDialog v-model="loginVisible" @success="ElMessage.success('登录成功')" />
  <TriggerTestDialog ref="triggerTestRef" v-model="triggerTestVisible" :session-name="store.activeSessionId || ''" />
</template>
