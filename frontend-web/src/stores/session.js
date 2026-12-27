// 会话状态（Pinia）：WS 协议里每个 session_id 的本地镜像。
// eachSession[session_id] = { status, lastSeq, bufferLines, lineSources, rawEvents, renderEpoch }
// wsStatus 是传输层状态（connecting / open / closed / error），与 session.status 无关。
import { defineStore } from 'pinia'
import { markRaw } from 'vue'
import {
  appendTwoSegment,
  createTwoSegmentState,
  freezeTwoSegment,
  thawTwoSegment,
  trimTwoSegment,
} from '../terminal/source/twoSegmentCache.ts'
import {
  createSplitState,
  enterSplit as enterSplitState,
  moveAnchor,
  shiftSplit,
  unitRowGeometry,
} from '../terminal/view/splitState.ts'
import { searchSessions } from '../terminal/view/search.ts'

// ponytail: 每会话只留最近 N 行，超出丢最旧；真要做全量回放就找后端 ring buffer 拉历史。
//
// N 的权威值是后端 terminal.buffer_lines（默认 5000），由 Home 启动时调 setBufferLimit
// 写入 store；配置缺失 / 非法时回落下面这个兜底值。
// 三处必须同源：服务端 TraceHistory 容量、前端每会话缓存上限、xterm scrollback
// （见 pymud/docs/design/terminal/terminal-split.md §5.4）—— 否则「翻页看得到的历史」会比重连后补回的多。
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

// 待跳转请求的全局序号（M5 S5.6-b）：同一条消息连跳两次也要能被认出来 →
// 序号递增即可（组件侧记住「已消费的序号」就不会重复跳）。
let gotoSeq = 0

/**
 * 某条消息的**身份**：seq（跨三级容量的稳定坐标，专文 §5.2）+ 原文兜底。
 *
 * 重建缓冲时缓存整体换新 → 锚点下标不再指向同一条消息 → 重建前后靠这个身份
 * 把锚点搬回去（known-defects.md D3）。
 *
 * @param target 会话状态
 * @param index  消息下标
 */
function messageIdentity(target, index) {
  const source = target?.lineSources?.[index]
  const seq = source && typeof source.seq === 'number' ? source.seq : null
  const text = typeof target?.bufferLines?.[index] === 'string' ? target.bufferLines[index] : null
  return { seq, text }
}

/**
 * 在（重建后的）缓存里找**同一条消息**的下标；找不到 → -1。
 *
 * seq 优先（稳定坐标）；seq 缺失时用原文兜底。
 *
 * @param target   会话状态
 * @param identity 目标消息的身份
 */
function findMessageIndex(target, identity) {
  if (!identity) return -1
  if (identity.seq !== null) {
    const sources = target?.lineSources ?? []
    for (let i = 0; i < sources.length; i += 1) {
      const seq = sources[i]?.seq
      if (typeof seq === 'number' && seq === identity.seq) return i
    }
  }
  if (identity.text !== null) {
    const index = (target?.bufferLines ?? []).indexOf(identity.text)
    if (index >= 0) return index
  }
  return -1
}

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
    // 每会话历史缓存上限（跟随后端 terminal.buffer_lines）。见文件头的 DEFAULT_BUFFER_LIMIT。
    bufferLimit: DEFAULT_BUFFER_LIMIT,
  }),
  getters: {
    activeSession: (state) =>
      state.activeSessionId ? state.eachSession[state.activeSessionId] || null : null,
    activeBufferLines: (state) =>
      (state.activeSessionId && state.eachSession[state.activeSessionId]?.bufferLines) || [],
    lineCount: (state) => (id) => state.eachSession[id]?.bufferLines.length || 0,
    /**
     * 某会话当前是否**处于分屏态**（分屏状态机已展开）。
     *
     * 「取消分屏」的入口（菜单项 / Ctrl+Z）用它判断**要不要取消分屏**：
     * 未分屏时也不会拦掉连续滚动模式的回底快捷键（见 Home 的快捷键处理）。
     *
     * 参数化 getter：传会话 id 返回布尔（不存在的会话 → false，不抛）。
     */
    isSplitExpanded: (state) => (id) => state.eachSession[id]?.splitState?.expanded === true,
  },
  actions: {
    ensureSession(id, label) {
      if (!id) return null
      if (!this.eachSession[id]) {
        // splitCache = 两段缓存的结构状态（主区条数 + 是否冻结），
        //   见 terminal/source/twoSegmentCache.ts；
        // splitState = 分屏状态机（展开与否 + 锚点 + 合并阈值），
        //   见 terminal/view/splitState.ts。
        // ⚠️ 四个大数组用 markRaw 保持**原始数组**（不包 Vue 深度 Proxy）：
        //   满 5000 条后每来一行都要头部裁剪，响应式数组 `splice(0, n)` 会
        //   逐索引触发 Proxy set（5000 条时约 5–8ms/行，48 行地图 ≈ 390ms）。
        //   视图刷新改由显式 `bufferRevision` 驱动（追加/裁剪/重建/清空都递增）。
        this.eachSession[id] = {
          status: 'unknown',
          connected: false,
          ignore: false,
          lastSeq: 0,
          bufferLines: markRaw([]),
          lineSources: markRaw([]),
          lineSegments: markRaw([]),
          rawEvents: markRaw([]),
          bufferRevision: 0,
          renderEpoch: 0,
          tabstop: 8,
          cols: 0,
          droppedLines: 0,
          statusContent: null,
          lastTraceSeq: -1,
          backfillPending: false,
          backfillQueue: [],
          splitCache: createTwoSegmentState(),
          splitState: createSplitState(),
          pendingGoto: null,
        }
      }
      if (label && !this.sessions.some((s) => s.id === id)) {
        // overview 初始化用 undefined 而非 null：toEqual 忽略 undefined 值的键，
        // 既有断言（session.spec 对 sessions 的整体 toEqual）才不会被这个新字段打破。
        this.sessions.push({ id, label, overview: undefined })
      }
      return this.eachSession[id]
    },
    /**
     * 跨会话搜索**消息缓存**（M5 S5.6）。
     *
     * ⚠️ **搜的是缓存里的原文** —— 宽度裁决的替身码位是「写入引擎前」才换的
     *   （1:1 码点替换，见 width/replace.ts）→ 缓存里没有替身 → 命中位置
     *   天然落在**原文**上 ✓。
     *
     * @param query   查询串（用户输入的可见文本）
     * @param options 选项（大小写 / 整词 / 上限）
     * @returns 命中列表（含会话 id + 消息下标 + 原文下标）
     */
    searchMessages(query, options = {}) {
      const sessions = []
      for (const id of Object.keys(this.eachSession || {})) {
        const session = this.eachSession[id]
        if (!session) continue
        const meta = this.sessions.find((item) => item.id === id)
        sessions.push({
          id,
          label: meta?.label,
          // ⚠️ **原文**（含 ANSI）；内核负责剥 ANSI 并把命中位置映射回原文。
          messages: (session.bufferLines || []).map((text, index) => ({ index, text })),
        })
      }
      return searchSessions(sessions, query, options)
    },
    /**
     * 请求跳到某条消息（M5 S5.6-b 的搜索跳转）。
     *
     * **为什么走 store 而不是直接调终端**：命中的会话**可能不是当前显示的那一个**
     * （搜索是跨会话的）→ 终端实例可能还不存在 → 请求先落在 store 上，
     * 由那个会话的终端组件**取走**（`takeGoto`）。
     *
     * @param sessionId   目标会话 id
     * @param messageIndex 目标消息在该会话里的下标
     * @returns 是否登记成功
     */
    requestGoto(sessionId, messageIndex) {
      const target = this.ensureSession(sessionId)
      if (!target) return false
      const index = Number(messageIndex)
      if (!Number.isFinite(index) || index < 0) return false
      gotoSeq += 1
      // ⚠️ **带 seq**：同一个消息连跳两次也要能被认出来 → 序号递增即可。
      target.pendingGoto = { messageIndex: Math.floor(index), seq: gotoSeq }
      return true
    },
    /**
     * 取走该会话的待跳转请求（**取走即消费** —— 终端组件取过一次就不再重复跳）。
     *
     * @returns `{ messageIndex, seq }`；没有待跳转时返回 null
     */
    takeGoto(sessionId) {
      const target = this.eachSession[sessionId]
      if (!target || !target.pendingGoto) return null
      const pending = target.pendingGoto
      target.pendingGoto = null
      return pending
    },
    /** 记住渲染上下文：composable 收帧时写入，终端宽度变化后据此重排。 */
    rememberLayoutContext(styles, renderEvents) {
      if (typeof renderEvents === 'function') layoutContext = { styles, renderEvents }
    },
    /**
     * 记录该会话终端列数；列数变化时立即按新宽度重排（help 等实时跟随）。
     * 相同列数直接跳过，避免 rebuild → 渲染 → resize 的重复触发。
     *
     * @returns {boolean} 是否真的触发了重排（调用方据此避免重复 rebuild）
     */
    setTerminalCols(id, cols) {
      const target = this.ensureSession(id)
      if (!target) return false
      const next = Math.floor(Number(cols))
      if (!Number.isFinite(next) || next <= 0) return false
      if (target.cols === next) return false
      target.cols = next
      const epochBefore = target.renderEpoch
      this.rebuildBuffer(id)
      return target.renderEpoch !== epochBefore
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
      // 会话只留 tabstop，失败时回落后端默认值 8。
      const terminal = params?.terminal || {}
      const target = this.ensureSession(name)
      target.tabstop = terminal.tabstop > 0 ? terminal.tabstop : 8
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
        this.eachSession[s.id].ignore = !!s.ignore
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
      const totalBefore = target.bufferLines.length
      target.bufferLines.push(...lines)
      target.lineSources.push(...normalized)
      target.lineSegments.push(...normalizedSegments)
      // 每收到一条事件推进 lastSeq（状态窗口的近似值，与真 seq 无关）
      target.lastSeq += lines.length
      // 两段缓存（专文 §6.4）：分屏冻结态 → 新条目进**增量区**，主区冻结、
      // 一条都不裁 → 上半屏看到的历史不漂移；未冻结 → 进主区，超容量裁最旧的。
      const result = appendTwoSegment(target.splitCache, lines.length, totalBefore, this.bufferLimit)
      target.splitCache = result.state
      if (result.dropped > 0) {
        // 头部裁剪会推进一次 bufferRevision（dropHead 内统一记）
        this.dropHead(id, target, result.dropped)
      } else {
        target.bufferRevision += 1
      }
    },
    /**
     * 裁掉最旧的 `count` 条（三组平行数组必须同步裁 —— 下标错位会让
     * 「复制 ANSI」取到别人的 raw），并把裁掉的条数记进 droppedLines。
     *
     * 裁剪同时**平移分屏锚点**（专文 §5.3：下标是会动的，一律用绝对序号做
     * 不变量）—— 合并阈值被裁掉 → 分屏失效收起（known-defects.md D3）。
     */
    dropHead(id, target, count) {
      if (!target || count <= 0) return 0
      const n = Math.min(count, target.bufferLines.length)
      target.bufferLines.splice(0, n)
      target.lineSources.splice(0, n)
      target.lineSegments.splice(0, n)
      target.droppedLines += n
      if (n > 0) target.bufferRevision += 1
      // 锚点跟着回退（同一条消息的下标要减 n）
      this.shiftSplitAnchor(id, n)
      return n
    },
    /**
     * 进入分屏（专文 §4.3）：锚点与合并阈值钉在初始位置，
     * 同时**冻结**消息缓存的主区（两段结构 → 分屏期间历史不漂移）。
     */
    enterSplitMode(id, initialIndex) {
      const target = this.ensureSession(id)
      if (!target) return false
      target.splitState = enterSplitState(initialIndex)
      this.freezeSplit(id)
      return true
    },
    /**
     * 推进分屏锚点（滚轮一条消息）。返回新状态。
     * 合并回单屏时**自动解冻**缓存（增量区并回主区）。
     */
    moveSplitAnchor(id, delta, options = {}) {
      const target = this.eachSession[id]
      if (!target) return null
      const wasExpanded = target.splitState?.expanded ?? false
      // 方案 A：delta 单位 = 终端行。组件传入真实行来源 geometry；
      // store 单测 / 无布局上下文时退回「一条消息一行」兼容几何。
      const geometry = options?.geometry ?? unitRowGeometry(target.bufferLines.length)
      const next = moveAnchor(target.splitState, delta, geometry, options)
      target.splitState = next
      if (wasExpanded && !next.expanded) this.thawSplit(id)
      return next
    },
    /**
     * **主动收起**分屏（不等滚轮回到合并阈值）。
     *
     * 场景：分屏展开时用户把 `terminal.scroll_mode` 切回「连续」→ 分屏必须
     * 立刻收起，否则缓存一直冻着（新消息全堆进增量区，主区再也不接收）。
     *
     * 收起 = 状态复位 + **解冻**缓存（增量区并回主区，按容量裁剪）。
     */
    collapseSplit(id) {
      const target = this.eachSession[id]
      if (!target) return null
      const wasExpanded = target.splitState?.expanded ?? false
      target.splitState = createSplitState()
      if (wasExpanded) this.thawSplit(id)
      return target.splitState
    },
    /**
     * 缓存头部裁掉 n 条 → 锚点与合并阈值同步回退（专文 §5.3）。
     * 合并阈值已被裁掉 → 分屏失效收起（并解冻缓存）。
     */
    shiftSplitAnchor(id, dropped) {
      const target = this.eachSession[id]
      if (!target) return null
      const wasExpanded = target.splitState?.expanded ?? false
      const next = shiftSplit(target.splitState, dropped)
      target.splitState = next
      if (wasExpanded && !next.expanded) this.thawSplit(id)
      return next
    },
    /**
     * 进入分屏冻结态（主区冻结：不再接收新条目，也不再被裁剪）。
     * 由分屏状态机（M4/S4.4）调用。
     */
    freezeSplit(id) {
      const target = this.ensureSession(id)
      if (!target) return false
      target.splitCache = freezeTwoSegment(target.splitCache, target.bufferLines.length)
      return true
    },
    /**
     * 退出分屏：增量区合并回主区 → 按容量裁掉最旧的（专文 §6.4）。
     * 由分屏状态机（M4/S4.4）调用。
     */
    thawSplit(id) {
      const target = this.eachSession[id]
      if (!target) return false
      const result = thawTwoSegment(target.splitCache, target.bufferLines.length, this.bufferLimit)
      target.splitCache = result.state
      if (result.dropped > 0) this.dropHead(id, target, result.dropped)
      return true
    },
    /**
     * 按当前上限裁剪单个会话的平行数组；返回裁掉的 bufferLines 条数。
     *
     * bufferLines / lineSources / lineSegments 必须同下标等长 ——
     * 三者错位会让「复制 ANSI」取到别人的 raw。裁掉的条数要记进 droppedLines：
     * 终端组件的写游标是绝对计数，不记账就会在到达旧上限后冻结。
     */
    trimSession(id, target) {
      if (!target) return 0
      const limit = this.bufferLimit
      // 两段缓存（专文 §6.4）：冻结态（分屏）→ 主区冻结，**不裁**；
      // 未冻结 → 超出容量就裁掉最旧的。
      const result = trimTwoSegment(target.splitCache, target.bufferLines.length, limit)
      target.splitCache = result.state
      const excess = result.dropped
      if (excess > 0) this.dropHead(id, target, excess)
      // rawEvents 是重排的原料，同样不该无限增长；裁掉的条数不进 droppedLines
      // （droppedLines 只描述「终端里少了多少行」，与重排原料不是一回事）。
      if (target.rawEvents.length > limit) {
        target.rawEvents.splice(0, target.rawEvents.length - limit)
      }
      return excess
    },
    /**
     * 设置每会话历史缓存上限（跟随后端 terminal.buffer_lines）。
     *
     * 变小要**立即裁剪已有缓存**并记账 —— 否则当前会话会一直停在旧上限，
     * 直到下次 append 才生效。
     * @returns {number} 生效后的上限（非法输入回落兜底值）
     */
    setBufferLimit(value) {
      this.bufferLimit = normalizeBufferLimit(value)
      for (const id of Object.keys(this.eachSession)) {
        this.trimSession(id, this.eachSession[id])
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
      target.bufferLines = markRaw([])
      target.lineSources = markRaw([])
      target.lineSegments = markRaw([])
      target.rawEvents = markRaw([])
      target.droppedLines = 0
      target.splitCache = createTwoSegmentState()
      // 清屏 → 上半屏立即关闭并回到 collapsed（专文 §4.6）
      target.splitState = createSplitState()
      target.bufferRevision += 1
      target.renderEpoch += 1
      // lastTraceSeq 保留：清空的是显示内容，不是已读水位——
      // 否则下次订阅会把用户刚清掉的历史又灌回来
      return true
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
    /**
     * 按当前渲染上下文重排单个会话；无 rawEvents 或未注册渲染函数时跳过。
     *
     * 名字刻意避开专文 §2.3 列的**滚动补丁层标记名** —— 结构断言
     * （tests/m3/no-scroll-patch.test.ts）要求那组名字在源码里一个都不剩，
     * 连注释里也不留（省得 grep 误报）。
     */
    rebuildBuffer(id) {
      const target = this.eachSession[id]
      if (!target || !target.rawEvents.length || !layoutContext) return
      const { styles, renderEvents } = layoutContext
      // 重建 = 内容整体换新 → 锚点下标不再指向同一条消息（known-defects.md D3）。
      // 重建**前**记住锚点与合并阈值的身份（seq 优先），重建后搬回同一条消息。
      const splitBefore = target.splitState
      const anchorIdentity = splitBefore?.expanded
        ? messageIdentity(target, splitBefore.anchorIndex)
        : null
      const baseIdentity = splitBefore?.expanded
        ? messageIdentity(target, splitBefore.baseIndex)
        : null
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
      // 整段重建 = **新的一代**：终端被 RIS 复位后全量重写 → 终端里一条都不少
      // → droppedLines 归零（**不是**累加）。累加会把「重排时被裁掉的条数」与
      // 「终端里少了多少行」两个语义混进同一个计数器，写游标就算不准了
      // （known-defects.md D1 的两条前置）。
      target.droppedLines = 0
      target.bufferLines = markRaw(keptLines)
      target.lineSources = markRaw(keptSources)
      target.lineSegments = markRaw(keptSegments)
      target.bufferRevision += 1
      // 整段重建 → 主区条数跟着换新（冻结态保留：分屏期间仍不许新条目进主区）
      target.splitCache = {
        mainCount: keptLines.length,
        frozen: target.splitCache?.frozen ?? false,
      }
      // 分屏锚点：搬到新缓存里的**同一条消息**上（专文 §4.6「reflow 不影响上半屏」）。
      // 找不到那条消息 → **收起分屏**（宁可不显示，也不显示错位的内容）。
      if (anchorIdentity) {
        const anchorIndex = findMessageIndex(target, anchorIdentity)
        const baseIndex = findMessageIndex(target, baseIdentity)
        const anchorOffset =
          Number.isFinite(splitBefore?.anchorOffset) && splitBefore.anchorOffset > 0
            ? Math.floor(splitBefore.anchorOffset)
            : 1
        const baseOffset =
          Number.isFinite(splitBefore?.baseOffset) && splitBefore.baseOffset > 0
            ? Math.floor(splitBefore.baseOffset)
            : 1
        // 方案 A：同一个消息 + 消息内行偏移（find 不到消息或顺序越界 → 收起）。
        // 允许 anchorIndex === 0（单条超大消息内也能分屏）。
        const valid =
          anchorIndex >= 0 &&
          baseIndex >= 0 &&
          (anchorIndex < baseIndex ||
            (anchorIndex === baseIndex && anchorOffset <= baseOffset))
        if (valid) {
          target.splitState = {
            expanded: true,
            anchorIndex,
            anchorOffset,
            baseIndex,
            baseOffset,
          }
        } else {
          target.splitState = createSplitState()
          target.splitCache = { ...target.splitCache, frozen: false }
        }
      }
      target.renderEpoch++
    },
    rebuildBuffers(config, renderEvents) {
      this.rememberLayoutContext(config, renderEvents)
      for (const id of Object.keys(this.eachSession)) this.rebuildBuffer(id)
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
