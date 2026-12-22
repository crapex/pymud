// 会话状态（Pinia）：WS 协议里每个 session_id 的本地镜像。
// eachSession[session_id] = { status, lastSeq, bufferLines, lineSources, rawEvents, renderEpoch }
// wsStatus 是传输层状态（connecting / open / closed / error），与 session.status 无关。
import { defineStore } from 'pinia'

// ponytail: 每会话只留最近 N 行，超出丢最旧；真要做全量回放就找后端 ring buffer 拉历史。
//
// N 的权威值是后端 client.buffer_lines（默认 5000），由 Home 启动时调 setBufferLimit
// 写入 store；配置缺失 / 非法时回落下面这个兜底值。
// 三处必须同源：服务端 TraceHistory 容量、前端每会话缓存上限、xterm scrollback
// （见 pymud/docs/design/terminal-split.md §5.4）—— 否则「翻页看得到的历史」会比重连后补回的多。
const DEFAULT_BUFFER_LIMIT = 5000

/** 上限归一化：只接受正数并向下取整；其余一律回落兜底值。 */
function normalizeBufferLimit(value) {
  const n = Number(value)
  return Number.isFinite(n) && n > 0 ? Math.floor(n) : DEFAULT_BUFFER_LIMIT
}

// 渲染上下文由 composable 在收帧时写入（样式 + renderEvents），
// 供「终端宽度变化 → 该会话自行重排」使用。放模块级而非 state：函数不适合进 Pinia state，
// 也让 store 不必 import composable（避免循环依赖）。
let layoutContext = null

export const useSessionStore = defineStore('session', {
  state: () => ({
    activeSessionId: null,
    wsStatus: 'closed',
    sessions: [], // [{ id, label, overview }]（overview = session.overview 扁平 dict，概览表用）
    overviewKeys: [], // 概览表列顺序：各会话 overview 的键按全局首次出现追加（CONNECTED 除外）
    serverSessionIds: [],
    knownServerIds: [],
    eachSession: {}, // { [session_id]: { status, lastSeq, bufferLines } }
    presetSessions: {},
    // 世界菜单的网络列表：{ ipList: string[], proxyList: [{name, url}], multiport: bool }
    // multiport = 「是否支持多出口选择」（Settings.network.multiport）：
    // 关时世界菜单不展开「本地地址 / 代理服务器」三级项。
    networkLists: { ipList: [], proxyList: [], multiport: false },
    // 世界菜单「创建新会话…」弹窗的预设服务器：[{name, host, port, encoding, encoding_errors}]
    presetServers: [],
    sessionParams: {},
    // 每会话历史缓存上限（跟随后端 client.buffer_lines）。见文件头的 DEFAULT_BUFFER_LIMIT。
    bufferLimit: DEFAULT_BUFFER_LIMIT,
  }),
  getters: {
    activeSession: (state) =>
      state.activeSessionId ? state.eachSession[state.activeSessionId] || null : null,
    activeBufferLines: (state) =>
      (state.activeSessionId && state.eachSession[state.activeSessionId]?.bufferLines) || [],
    lineCount: (state) => (id) => state.eachSession[id]?.bufferLines.length || 0,
  },
  actions: {
    ensureSession(id, label) {
      if (!id) return null
      if (!this.eachSession[id]) {
        // epochKind 记 renderEpoch 这次推进的**原因**：'clear' = 清空缓冲（换内容，应贴底）、
        // 'reflow' = 按新列数重排（同内容换排版，应保住用户正在浏览的历史位置）。
        // 两者都推进 renderEpoch，前端要靠它区分「重建后一律贴底」还是「保留浏览位置」。
        // viewportFollow/viewportOffset 记住该会话的视口意图（距底行数的相对位置），
        // 供切换 tab / 分栏移动后恢复（需求 2b）；清空缓冲时重置为跟随底部。
        this.eachSession[id] = { status: 'unknown', lastSeq: 0, bufferLines: [], lineSources: [], lineSegments: [], rawEvents: [], renderEpoch: 0, epochKind: 'clear', tabstop: 8, cols: 0, droppedLines: 0, statusContent: null, lastTraceSeq: -1, backfillPending: false, backfillQueue: [], viewportFollow: true, viewportOffset: 0, splitState: { expanded: false, anchorAbs: -1, baseAbs: -1 } }
      }
      if (label && !this.sessions.some((s) => s.id === id)) {
        // overview 初始化用 undefined 而非 null：toEqual 忽略 undefined 值的键，
        // 既有断言（session.spec 对 sessions 的整体 toEqual）才不会被这个新字段打破。
        this.sessions.push({ id, label, overview: undefined })
      }
      return this.eachSession[id]
    },
    /** 记住渲染上下文：composable 收帧时写入，终端宽度变化后据此重排。 */
    rememberLayoutContext(styles, renderEvents) {
      if (typeof renderEvents === 'function') layoutContext = { styles, renderEvents }
    },
    /**
     * 记录该会话终端列数；列数变化时立即按新宽度重排（help 等实时跟随）。
     * 相同列数直接跳过，避免 rebuild → 渲染 → resize 的重复触发。
     */
    setTerminalCols(id, cols) {
      const target = this.ensureSession(id)
      if (!target) return
      if (target.cols === cols) return
      target.cols = cols
      this.rebuildSession(id)
    },
    setPresetSessions(dict) {
      this.presetSessions = dict && typeof dict === 'object' ? dict : {}
    },
    /**
     * 写世界菜单的网络列表（本地地址 + 代理服务器 + 出口选择总开关）。
     *
     * ``multiport`` = ``Settings.network.multiport``：关时世界菜单不展开
     * 「本地地址 / 代理服务器」三级项（菜单观感）；列表本身照常保留——
     * 「创建新会话…」弹窗仍可选出口。
     */
    setNetworkLists(lists) {
      this.networkLists = {
        ipList: Array.isArray(lists?.ipList) ? lists.ipList : [],
        proxyList: Array.isArray(lists?.proxyList) ? lists.proxyList : [],
        multiport: lists?.multiport === true,
      }
    },
    /** 写「创建新会话…」弹窗的预设服务器列表。 */
    setPresetServers(list) {
      this.presetServers = Array.isArray(list) ? list : []
    },
    /**
     * 清空世界菜单的全部数据（会话组 + 网络列表 + 预设服务器）。
     *
     * 退出登录必须调它：菜单内容来自后端，登出后不该还留在界面上。
     */
    clearWorldData() {
      this.presetSessions = {}
      this.networkLists = { ipList: [], proxyList: [], multiport: false }
      this.presetServers = []
    },
    setSessionParams(name, params) {
      if (!name) return
      this.sessionParams = { ...this.sessionParams, [name]: params || null }
      // 美化开关走全局 config store；会话只留 tabstop，失败时回落后端默认值 8。
      const client = params?.client || {}
      const target = this.ensureSession(name)
      target.tabstop = client.tabstop > 0 ? client.tabstop : 8
    },
    /**
     * 用服务端列表（GET /api/v1/pymud/session）增量同步本地 sessions。
     * 合并而不是另开字段，是为了让『订阅会话』菜单和工具栏下拉框共用一份真相
     * —— 后者此前刷新后必然为空，因为没有任何代码往 sessions 里填过服务端列表。
     *
     * 从未出现在快照的本地新会话保留；消失的活动会话暂留，
     * 由 Home 先关闭标签、切换焦点，再 dropSession 收尾。
     */
    setServerSessions(list) {
      const incoming = Array.isArray(list) ? list : []
      const keep = new Set(incoming.map((s) => s && s.id).filter(Boolean))
      this.serverSessionIds = [...keep]
      this.knownServerIds = [...new Set([...this.knownServerIds, ...keep])]
      const known = new Set(this.knownServerIds)
      const alive = (id) => keep.has(id) || !known.has(id) || id === this.activeSessionId

      this.sessions = this.sessions.filter((s) => alive(s.id))
      // 缓冲一并清掉：后端没有历史回放，重建也是空的，留着只会白占内存
      for (const id of Object.keys(this.eachSession)) {
        if (!alive(id)) delete this.eachSession[id]
      }

      for (const s of incoming) {
        if (!s || !s.id) continue
        // ensureSession 只在 label 存在时登记；这里 label 必有值，故登记必然成功。
        // 已有同名项时 ensureSession 不覆盖 label（先到先得），故本地 label 会胜出。
        this.ensureSession(s.id, s.label || s.id)
        const connected = !!s.connected
        this.eachSession[s.id].connected = connected
        const entry = this.sessions.find((x) => x.id === s.id)
        if (entry) entry.connected = connected
      }

      // 服务端列表是同步后的权威会话快照，但**不**兜底选中第一个：
      // 重开页面（后端 session 还在）时 activeSessionId 保持 null = 未订阅，
      // WS onopen 的 if (store.activeSessionId) 才不会自动发订阅帧。
      // 要订阅由用户显式动作触发（点标签 / 下拉框选会话）。
    },
    dropSession(id) {
      this.sessions = this.sessions.filter((s) => s.id !== id)
      delete this.eachSession[id]
      if (this.activeSessionId === id) this.activeSessionId = null
    },
    setActive(id, label) {
      if (!id) return
      // label 透传给 ensureSession，工具栏下拉框用 label 显示（无 label 时回落到 id）
      this.ensureSession(id, label || id)
      this.activeSessionId = id
    },
    /** 切换后端：清掉旧后端留下的会话镜像；字体/面板/分栏不在此 store，天然保留。 */
    resetSessions() {
      this.activeSessionId = null
      this.sessions = []
      this.overviewKeys = []
      this.serverSessionIds = []
      this.knownServerIds = []
      this.eachSession = {}
      this.sessionParams = {}
      this.clearWorldData()
    },
    setWsStatus(status) {
      this.wsStatus = status
    },
    appendLines(id, lines, sources, segments) {
      const target = this.ensureSession(id)
      if (!target || !lines || !lines.length) return
      // 来源缺失或长度不匹配时用 null 补齐，保证数组始终等长同下标。
      const normalized = Array.isArray(sources) && sources.length === lines.length
        ? sources
        : lines.map(() => null)
      const normalizedSegments = Array.isArray(segments) && segments.length === lines.length
        ? segments
        : lines.map(() => null)
      target.bufferLines.push(...lines)
      target.lineSources.push(...normalized)
      target.lineSegments.push(...normalizedSegments)
      // 每收到一条事件推进 lastSeq（状态窗口的近似值，与真 seq 无关）
      target.lastSeq += lines.length
      this.trimSession(target)
    },
    /**
     * 按当前上限裁剪单个会话的平行数组；返回裁掉的 bufferLines 条数。
     *
     * bufferLines / lineSources / lineSegments 必须同下标等长 ——
     * 三者错位会让「复制 ANSI」取到别人的 raw。裁掉的条数要记进 droppedLines：
     * XtermView 的写游标是绝对计数，不记账就会在到达旧上限后冻结。
     */
    trimSession(target) {
      if (!target) return 0
      const limit = this.bufferLimit
      let excess = 0
      if (target.bufferLines.length > limit) {
        excess = target.bufferLines.length - limit
        target.bufferLines.splice(0, excess)
        target.lineSources.splice(0, excess)
        target.lineSegments.splice(0, excess)
        target.droppedLines += excess
      }
      // rawEvents 是重排的原料，同样不该无限增长；裁掉的条数不进 droppedLines
      // （droppedLines 只描述「终端里少了多少行」，与重排原料不是一回事）。
      if (target.rawEvents.length > limit) {
        target.rawEvents.splice(0, target.rawEvents.length - limit)
      }
      return excess
    },
    /**
     * 设置每会话历史缓存上限（跟随后端 client.buffer_lines）。
     *
     * 变小要**立即裁剪已有缓存**并记账 —— 否则当前会话会一直停在旧上限，
     * 直到下次 append 才生效。
     * @returns {number} 生效后的上限（非法输入回落兜底值）
     */
    setBufferLimit(value) {
      this.bufferLimit = normalizeBufferLimit(value)
      for (const id of Object.keys(this.eachSession)) {
        this.trimSession(this.eachSession[id])
      }
      return this.bufferLimit
    },
    appendRawEvents(id, events) {
      const target = this.ensureSession(id)
      if (!target || !events) return
      const list = Array.isArray(events) ? events : [events]
      target.rawEvents.push(...list)
      for (const e of list) {
        // 水位跟随已收到的最新 trace seq；补发帧会先 setLastTraceSeq 显式回退，这里只做单调推进
        if (e && typeof e.seq === 'number' && e.seq > target.lastTraceSeq) {
          target.lastTraceSeq = e.seq
        }
      }
      if (target.rawEvents.length > this.bufferLimit) {
        target.rawEvents.splice(0, target.rawEvents.length - this.bufferLimit)
      }
    },
    clearSessionBuffer(id) {
      const target = this.eachSession[id]
      if (!target) return false
      target.bufferLines = []
      target.lineSources = []
      target.lineSegments = []
      target.rawEvents = []
      target.droppedLines = 0
      target.renderEpoch += 1
      target.epochKind = 'clear'
      // 清空是换内容：视口应回到底部，分屏也收起。
      target.viewportFollow = true
      target.viewportOffset = 0
      target.splitState = { expanded: false, anchorAbs: -1, baseAbs: -1 }
      // lastTraceSeq 保留：清空的是显示内容，不是已读水位——
      // 否则下次订阅会把用户刚清掉的历史又灌回来
      return true
    },
    /** 全局切回连续模式：清掉所有会话的分屏快照，避免切回分屏时旧分屏复活。 */
    clearAllSplitStates() {
      for (const target of Object.values(this.eachSession)) {
        target.splitState = { expanded: false, anchorAbs: -1, baseAbs: -1 }
      }
    },
    /**
     * 写 seq 水位（直接赋值，不取 max）：纪元重置（后端重启导致 seq 归零）时要能调低。
     */
    setLastTraceSeq(id, seq) {
      const target = this.ensureSession(id)
      if (!target) return
      target.lastTraceSeq = seq
    },
    /** 标记「已发 subscribe、等补发帧」。 */
    beginBackfill(id) {
      const target = this.ensureSession(id)
      if (target) target.backfillPending = true
    },
    isBackfillPending(id) {
      return !!this.eachSession[id]?.backfillPending
    },
    /** 补发到达前，把实时事件排进队列（不直接进终端）。 */
    queueEvents(id, events) {
      const target = this.ensureSession(id)
      if (!target || !events) return
      target.backfillQueue.push(...(Array.isArray(events) ? events : [events]))
    },
    /** 取出并清空队列（补发落地后冲刷）。 */
    takeBackfillQueue(id) {
      const target = this.eachSession[id]
      if (!target) return []
      const queued = target.backfillQueue
      target.backfillQueue = []
      return queued
    },
    endBackfill(id) {
      const target = this.eachSession[id]
      if (target) target.backfillPending = false
    },
    /** 断开时清 pending 与队列；水位保留（重连后由后端补发对齐）。 */
    clearBackfillState(id) {
      const target = this.eachSession[id]
      if (!target) return
      target.backfillPending = false
      target.backfillQueue = []
    },
    clearAllBackfillState() {
      for (const id of Object.keys(this.eachSession)) this.clearBackfillState(id)
    },
    /** 按当前渲染上下文重排单个会话；无 rawEvents 或未注册渲染函数时跳过。 */
    rebuildSession(id) {
      const target = this.eachSession[id]
      if (!target || !target.rawEvents.length || !layoutContext) return
      const { styles, renderEvents } = layoutContext
      const rendered = renderEvents(target.rawEvents, styles, {
        tabstop: target.tabstop,
        cols: target.cols > 0 ? target.cols : 80,
      })
      const lines = []
      const sources = []
      const segments = []
      for (const item of rendered) {
        if (item && typeof item === 'object' && typeof item.text === 'string') {
          lines.push(item.text)
          sources.push({ seq: item.seq ?? null, raw: item.raw ?? null, triggered: item.triggered ?? [] })
          segments.push(Array.isArray(item.segments) && item.segments.length ? item.segments : null)
        } else {
          // 兼容既有 toLines 的字符串返回值
          lines.push(item)
          sources.push({ seq: null, raw: null })
          segments.push(null)
        }
      }
      const limit = this.bufferLimit
      const keptLines = lines.slice(-limit)
      const keptSources = sources.slice(-limit)
      const keptSegments = segments.slice(-limit)
      // 与 appendLines 同理：裁剪量要记下来，XtermView 才知道游标该回退多少
      target.droppedLines += Math.max(0, lines.length - keptLines.length)
      target.bufferLines = keptLines
      target.lineSources = keptSources
      target.lineSegments = keptSegments
      target.renderEpoch++
      // 重排不是「换内容」：前端要保住用户正在浏览的那段历史位置，而不是一律贴底
      target.epochKind = 'reflow'
    },
    rebuildBuffers(config, renderEvents) {
      this.rememberLayoutContext(config, renderEvents)
      for (const id of Object.keys(this.eachSession)) this.rebuildSession(id)
    },
    setStatus(id, status) {
      const target = this.ensureSession(id)
      if (target) target.status = status
    },
    /**
     * 写状态窗口内容 { layout, data }；传 null 表示「没有状态」。
     *
     * 单独开字段而不复用 status：status 已被连接状态（'unknown' 等）占用。
     * 组件按 null / 非 null 决定是显示三行指标还是显示状态内容。
     */
    setStatusContent(id, content) {
      const target = this.ensureSession(id)
      if (target) target.statusContent = content || null
    },
    /** 写当前会话的可走方向（session.directions 点键）。 */
    setDirections(id, directions) {
      const target = this.ensureSession(id)
      if (target) target.directions = Array.isArray(directions) ? directions : []
    },
    /**
     * 写会话概览（session.overview 扁平 dict，全局概览表的数据源）。
     *
     * 只写已登记的 sessions 行 —— 概览事件不能凭空造行；
     * 形状校验由 useMudSocket.applyOverviewEvent 负责，这里照 setStatusContent 只落值。
     * 新键追加到 overviewKeys 列尾：按会话顺序算并集会把「先到会话后到的新键」插到中间。
     */
    setOverview(id, overview) {
      const entry = this.sessions.find((s) => s.id === id)
      if (!entry) return
      entry.overview = overview || null
      for (const key of Object.keys(overview || {})) {
        if (key === 'CONNECTED' || this.overviewKeys.includes(key)) continue
        this.overviewKeys.push(key)
      }
    },
    /**
     * 记录会话的连接状态（后端 session_data 事件 / REST connected 端点）。
     * eachSession 与 sessions 里同 id 的项都要同步 —— 前者给会话菜单的可用性判断用，
     * 后者给「订阅会话」菜单的连接圆点用。
     */
    setConnected(id, connected) {
      const target = this.ensureSession(id)
      if (!target) return
      const value = !!connected
      target.connected = value
      const entry = this.sessions.find((s) => s.id === id)
      if (entry) entry.connected = value
    },
  },
})
