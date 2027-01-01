// 回放状态（Pinia）：/replay 页专用，与实时会话 store 完全隔离。
//
// 三平行数组（bufferLines / lineSources / lineSegments）与实时 session store 同形，
// 但回放是静态回看：每次变化整体重渲染（renderEpoch 推进），不做增量写游标。
//
// **本 store 是数据层**（M6 / 专文 §7.6）：只管「取数据 + 排版成行」，
// **不含任何终端语义**（宽度矫正 / 折行推算 / 走位）—— 那些由替换层与
// 行来源层承担（见 `terminal/source/replaySource.ts`）。
import { defineStore } from 'pinia'
import { fetchSessionEvents, fetchSessionLoggerLogIndex, fetchSessionLoggerLogs } from '../api/events.js'
import { fetchSessionParams } from '../api/sessions.js'
import { renderReplayItems, searchLoadedItems } from '../utils/replayRender.js'

//: 单页拉取条数（与后端默认 limit 一致）
export const REPLAY_PAGE_LIMIT = 500
//: 回放终端最多保留的行（与 store 裁剪同源）
export const REPLAY_SCROLLBACK = 5000
//: 回放窗口最多保留的记录数：超出后窗口向两端滑动（内存与重渲染成本都有界）
export const REPLAY_WINDOW = 5000

const DEFAULT_DISPLAY = {
  client_input: true,
  watcher_debug: true,
  gmcp_info: true,
  msdp_info: true,
  mssp_info: true,
}

// 渲染上下文（样式 + 实时渲染函数）：函数不适合进 Pinia state，走模块级（同 session store 先例）
let renderContext = { styles: {}, renderEvents: null }

/** 注入渲染上下文（ReplayView 在 loadStyles 之后调用）。 */
export function setReplayRenderContext(styles, renderEvents) {
  renderContext = { styles: styles || {}, renderEvents: renderEvents || null }
}

function initialSearch() {
  return {
    query: '',
    mode: 'text',
    scope: 'loaded',
    results: [],
    hits: [],
    index: -1,
    total: 0,
    searching: false,
    error: '',
  }
}

export const useReplayStore = defineStore('replay', {
  state: () => ({
    session: null,
    //: 回放数据源：'events'（traces 事件）/ 'logger'（命名 Logger 日志）/ 'logs'（服务端日志）/ 'broadcast'（广播数据库历史）
    source: 'events',
    logger: '',
    loggerRun: '',
    loggerIndex: [],
    filters: { since: '', until: '', kinds: [] },
    timestamps: 'ms', // 'ms' | 's' | 'off'
    rawView: false,
    // 回放页触发标记：独立于全局 Settings 的 terminal.show_trigger_marks，
    // 默认开、仅本次回放页打开期间生效（不落盘、不同步 URL）。
    showTriggerMarks: true,
    display: { ...DEFAULT_DISPLAY },
    items: [],
    total: 0,
    hasMore: false,
    //: 是否还有更新的记录没载入（跳转到较早 seq、或窗口滑动掉尾部后出现）
    hasNewer: false,
    //: 库内最新 seq（首屏取最新一页时确定）—— hasNewer 的判定基准
    newestSeq: null,
    loading: false,
    loaded: false,
    persistence: true,
    error: '',
    tabstop: 8,
    cols: 80,
    // 渲染结果（三平行数组）
    bufferLines: [],
    lineSources: [],
    lineSegments: [],
    renderEpoch: 0,
    renderKind: 'clear',
    droppedLines: 0,
    search: initialSearch(),
  }),
  getters: {
    seqRange: (state) => {
      if (!state.items.length) return { min: null, max: null }
      return {
        min: state.items[0]?.seq ?? null,
        max: state.items[state.items.length - 1]?.seq ?? null,
      }
    },
  },
  actions: {
    /** 切换会话：清空全部状态并拉首屏；options 用于从 URL / 切换前现场恢复筛选与视图开关。 */
    async open(name, options = {}) {
      this.$reset()
      this.session = name || null
      if (!name) return
      if (['events', 'logger', 'logs', 'broadcast'].includes(options.source)) {
        this.source = options.source
      }
      if (typeof options.logger === 'string') this.logger = options.logger
      if (typeof options.loggerRun === 'string') this.loggerRun = options.loggerRun
      if (options.filters) {
        this.filters = {
          since: options.filters.since || '',
          until: options.filters.until || '',
          kinds: Array.isArray(options.filters.kinds) ? [...options.filters.kinds] : [],
        }
      }
      if (['ms', 's', 'off'].includes(options.timestamps)) this.timestamps = options.timestamps
      if (typeof options.rawView === 'boolean') this.rawView = options.rawView
      if (typeof options.showTriggerMarks === 'boolean') this.showTriggerMarks = options.showTriggerMarks
      if (options.display && typeof options.display === 'object') {
        this.display = { ...this.display, ...options.display }
      }
      this.search = initialSearch()
      if (this.source === 'logs' || this.source === 'broadcast') {
        // 服务端日志 / 广播历史由各自面板取数，不加载会话库
        this.loaded = true
        return
      }
      await this.loadTabstop()
      if (this.source === 'logger') await this.loadLoggerIndex()
      await this.loadInitial()
    },

    async loadLoggerIndex() {
      if (!this.session) {
        this.loggerIndex = []
        return
      }
      const data = await fetchSessionLoggerLogIndex(this.session)
      this.loggerIndex = Array.isArray(data) ? data : []
    },

    /** 当前来源使用的取数函数。 */
    _fetchPage(params) {
      return this.source === 'logger'
        ? fetchSessionLoggerLogs(this.session, params)
        : fetchSessionEvents(this.session, params)
    },

    /** 切换数据源：终端类（events/logger）重新加载会话库；logs/broadcast 由各自面板取数。 */
    async setSource(source) {
      const next = ['events', 'logger', 'logs', 'broadcast'].includes(source) ? source : 'events'
      if (next === this.source) return
      this.source = next
      this.items = []
      this.total = 0
      this.hasMore = false
      this.hasNewer = false
      this.newestSeq = null
      this.loaded = false
      this.error = ''
      this.search = initialSearch()
      if (next === 'logs' || next === 'broadcast') {
        this.logger = ''
        this.loggerRun = ''
        this.loggerIndex = []
        this.loaded = true
        return
      }
      if (next === 'logger') {
        this.filters = { ...this.filters, kinds: [] }
        this.logger = ''
        this.loggerRun = ''
        await this.loadLoggerIndex()
      } else {
        this.logger = ''
        this.loggerRun = ''
        this.loggerIndex = []
      }
      await this.loadInitial()
    },

    async setLogger(name) {
      this.logger = name || ''
      this.loggerRun = ''
      this.search = initialSearch()
      await this.loadInitial()
    },

    async setLoggerRun(run) {
      this.loggerRun = run || ''
      this.search = initialSearch()
      await this.loadInitial()
    },

    async loadTabstop() {
      if (!this.session) return
      // 会话已销毁时 params 端点可能失败 → 回落 8（与实时默认一致）
      const params = await fetchSessionParams(this.session).catch(() => null)
      const value = Number(params?.terminal?.tabstop)
      this.tabstop = Number.isFinite(value) && value > 0 ? value : 8
    },

    _filterParams() {
      const params = {}
      if (this.filters.since) params.since = this.filters.since
      if (this.filters.until) params.until = this.filters.until
      if (this.source === 'logger') {
        if (this.logger) params.logger = this.logger
        if (this.loggerRun) params.run = this.loggerRun
      } else if (Array.isArray(this.filters.kinds) && this.filters.kinds.length) {
        params.kind = this.filters.kinds
      }
      return params
    },

    /** 把当前上下文（styles + 渲染函数）与显示项合成为 toLineRecords 认得的 styles。 */
    _effectiveStyles() {
      return {
        ...renderContext.styles,
        echo_input: !!this.display.client_input,
        watcher_debug: !!this.display.watcher_debug,
        gmcp_info: !!this.display.gmcp_info,
        msdp_info: !!this.display.msdp_info,
        mssp_info: !!this.display.mssp_info,
      }
    },

    /** 重渲染全部已载入 items；kind='clear' 表示换内容（贴底），'reflow' 表示同内容换排版。 */
    render(kind = 'reflow') {
      const styles = this._effectiveStyles()
      const opts = {
        tabstop: this.tabstop,
        cols: this.cols,
        timestamps: this.timestamps,
        rawView: this.rawView,
      }
      const records = renderReplayItems(this.items, styles, opts, renderContext.renderEvents)
      const lines = records.map((r) => r.text)
      const sources = records.map((r) => ({
        seq: r.seq,
        raw: r.raw,
        triggered: r.triggered,
        ts: r.ts,
        kind: r.kind,
      }))
      const segments = records.map((r) => r.segments || null)
      let dropped = 0
      if (lines.length > REPLAY_SCROLLBACK) {
        dropped = lines.length - REPLAY_SCROLLBACK
        lines.splice(0, dropped)
        sources.splice(0, dropped)
        segments.splice(0, dropped)
      }
      this.bufferLines = lines
      this.lineSources = sources
      this.lineSegments = segments
      this.droppedLines += dropped
      this.renderEpoch += 1
      this.renderKind = kind
    },

    async loadInitial() {
      if (!this.session) return
      this.loading = true
      this.error = ''
      try {
        const data = await this._fetchPage({
          ...this._filterParams(),
          order: 'desc',
          limit: REPLAY_PAGE_LIMIT,
        })
        if (!data) {
          this.error = '加载事件失败'
          return
        }
        this.persistence = !!data.persistence
        if (!data.persistence) {
          this.items = []
          this.total = 0
          this.hasMore = false
          this.loaded = true
          this.render('clear')
          return
        }
        const items = Array.isArray(data.items) ? [...data.items].reverse() : []
        this.items = items
        this.total = Number.isFinite(data.total) ? data.total : items.length
        this.hasMore = items.length < this.total
        // 首屏取的是最新一页 → 库内最新 seq 就是窗口尾部，后面没有更新的记录
        this.newestSeq = items.length ? items[items.length - 1].seq : null
        this.hasNewer = false
        this.loaded = true
        this.render('clear')
      } finally {
        this.loading = false
      }
    },

    /** 滚到顶部时向前加载一批更早的记录（until_seq = 当前最小 seq - 1）。 */
    async loadOlder() {
      if (this.loading || !this.hasMore || !this.items.length || !this.session) return
      const minSeq = this.items[0].seq
      this.loading = true
      try {
        const data = await this._fetchPage({
          ...this._filterParams(),
          until_seq: minSeq - 1,
          order: 'desc',
          limit: REPLAY_PAGE_LIMIT,
        })
        if (!data) {
          // 请求失败 ≠ 没有更早记录：保持 hasMore，让用户能重试（否则一次网络抖动
          // 就把「向上滚动可加载更早记录」提示永久关掉）
          this.error = '加载更早记录失败'
          return
        }
        const older = Array.isArray(data.items) ? [...data.items].reverse() : []
        if (!older.length) {
          this.hasMore = false
          return
        }
        let items = [...older, ...this.items]
        // 窗口滑动：超出上限丢掉**尾部**（最新的那些）—— 保留刚载回来的更早内容，
        // 往下滚动会用 loadNewer 把尾部重新载回。这样「已载入」始终有界：
        // 库里几十万行也不会把前端内存和重渲染成本拖垮。
        let droppedTail = false
        if (items.length > REPLAY_WINDOW) {
          items = items.slice(0, REPLAY_WINDOW)
          droppedTail = true
        }
        this.items = items
        // 后端 total 的口径随 until_seq 变：带 until_seq 时它是「窗口内」的条数
        // （= 还有多少条更早记录没载入），不带时才是全局筛选命中数。
        // 这里只用它判断「还能不能继续往上翻」，**不能**覆盖 store.total ——
        // total 是 loadInitial 算出的全局命中数，被窗口计数覆盖后翻两三页就会
        // 误判成「已到最早」，向上滚动再也拉不动（2026-12-16 修）。
        const olderTotal = Number(data?.total)
        this.hasMore = Number.isFinite(olderTotal)
          ? older.length < olderTotal
          : older.length >= REPLAY_PAGE_LIMIT
        if (droppedTail) this.hasNewer = true
        else this.hasNewer = this._hasNewerBeyondWindow()
        this.render('reflow')
      } finally {
        this.loading = false
      }
    },

    /** 窗口尾部是否还落后于库内最新 seq（= 还有更新的记录没载入）。 */
    _hasNewerBeyondWindow() {
      if (this.newestSeq == null || !this.items.length) return false
      return this.items[this.items.length - 1].seq < this.newestSeq
    },

    /** 跳到指定 seq：已载入直接返回 true；否则按 until_seq 载入以该 seq 结尾的一页。 */
    async jumpToSeq(seq) {
      const target = Number(seq)
      if (!Number.isFinite(target) || !this.session) return false
      if (
        this.items.length &&
        target >= this.items[0].seq &&
        target <= this.items[this.items.length - 1].seq
      ) {
        // 已在窗口内：窗口后面可能还有更新的记录没载入
        this.hasNewer = this._hasNewerBeyondWindow()
        return this.items.some((item) => item.seq === target)
      }
      this.loading = true
      try {
        const data = await this._fetchPage({
          ...this._filterParams(),
          until_seq: target,
          order: 'desc',
          limit: REPLAY_PAGE_LIMIT,
        })
        if (!data || !data.persistence) return false
        const items = Array.isArray(data.items) ? [...data.items].reverse() : []
        this.persistence = true
        this.items = items
        // 同 loadOlder：until_seq 窗口的 total 不是全局命中数，不覆盖 store.total。
        this.hasMore = items.length < this.total
        // 窗口停在 target 上 → 后面还有更新的记录（向下滚到底可继续加载）
        this.hasNewer = this._hasNewerBeyondWindow()
        this.loaded = true
        this.render('clear')
        return items.some((item) => item.seq === target)
      } finally {
        this.loading = false
      }
    },

    /**
     * 向下翻页：载入比当前最大 seq 更新的记录（since_seq = 当前最大 seq，后端按「大于」取）。
     *
     * 只在「窗口停在某个旧 seq 上」（跳转到旧 seq 之后）才有更新的记录可载 ——
     * 首屏取的是最新一页，那一路恒为 false。
     * 与 loadOlder 同样的口径坑：带 since_seq 的 total 是窗口内条数，
     * 只能用来判断「还有没有更新的」，不能覆盖 store.total。
     */
    async loadNewer() {
      if (this.loading || !this.hasNewer || !this.items.length || !this.session) return
      const maxSeq = this.items[this.items.length - 1].seq
      this.loading = true
      try {
        const data = await this._fetchPage({
          ...this._filterParams(),
          since_seq: maxSeq,
          order: 'asc',
          limit: REPLAY_PAGE_LIMIT,
        })
        if (!data) {
          this.error = '加载更新记录失败'
          return
        }
        const newer = Array.isArray(data.items) ? data.items : []
        if (!newer.length) {
          this.hasNewer = false
          return
        }
        let items = [...this.items, ...newer]
        // 窗口滑动：超出上限丢掉**头部**（最旧的那些）—— 保留刚载回来的更新内容，
        // 往上滚动会用 loadOlder 把头部重新载回
        let droppedHead = false
        if (items.length > REPLAY_WINDOW) {
          items = items.slice(items.length - REPLAY_WINDOW)
          droppedHead = true
        }
        this.items = items
        const newerTotal = Number(data.total)
        // 后端说「窗口内还有更新的」 或 窗口尾部落后于库内最新 seq → 还有更新的可载
        const moreByBackend = Number.isFinite(newerTotal)
          ? newer.length < newerTotal
          : newer.length >= REPLAY_PAGE_LIMIT
        this.hasNewer = moreByBackend || this._hasNewerBeyondWindow()
        if (droppedHead) this.hasMore = true
        this.render('reflow')
      } finally {
        this.loading = false
      }
    },

    setFilters(next = {}) {
      this.filters = {
        since: next.since ?? this.filters.since,
        until: next.until ?? this.filters.until,
        kinds: Array.isArray(next.kinds) ? [...next.kinds] : this.filters.kinds,
      }
      this.search = initialSearch()
      return this.loadInitial()
    },

    setCols(cols) {
      const value = Number(cols)
      if (!Number.isFinite(value) || value <= 0 || value === this.cols) return
      this.cols = value
      if (this.items.length) this.render('reflow')
    },

    setTimestamps(precision) {
      const next = ['ms', 's', 'off'].includes(precision) ? precision : 'ms'
      if (next === this.timestamps) return
      this.timestamps = next
      if (this.items.length) this.render('reflow')
    },

    setRawView(value) {
      const next = !!value
      if (next === this.rawView) return
      this.rawView = next
      if (this.items.length) this.render('reflow')
    },

    /** 回放页局部开关：控制渲染层触发标记；只改本次页面状态，不写 Settings。 */
    setShowTriggerMarks(value) {
      const next = !!value
      if (next === this.showTriggerMarks) return
      this.showTriggerMarks = next
    },

    setDisplay(key, value) {
      if (!Object.prototype.hasOwnProperty.call(this.display, key)) return
      const next = !!value
      if (this.display[key] === next) return
      this.display = { ...this.display, [key]: next }
      if (this.items.length) this.render('reflow')
    },

    /**
     * 搜索：scope='loaded' 只在已载入窗口内匹配；scope='global' 调后端全库检索。
     * 结果 seq 数组写入 search.results。
     */
    async searchFor(query, mode = 'text', scope = 'loaded') {
      const text = String(query ?? '')
      const nextMode = mode === 'raw' ? 'raw' : 'text'
      const nextScope = scope === 'global' ? 'global' : 'loaded'
      this.search = {
        ...initialSearch(),
        query: text,
        mode: nextMode,
        scope: nextScope,
      }
      if (!text) return []
      if (nextScope === 'loaded') {
        const results = searchLoadedItems(this.items, text, nextMode)
        this.search.results = results
        this.search.total = results.length
        return results
      }
      this.search.searching = true
      try {
        const data = await this._fetchPage({
          ...this._filterParams(),
          q: text,
          q_mode: nextMode,
          order: 'asc',
          limit: REPLAY_PAGE_LIMIT,
        })
        if (!data) {
          this.search.error = '全库检索失败'
          return []
        }
        const hits = Array.isArray(data.items) ? data.items : []
        this.search.hits = hits
        this.search.results = hits.map((item) => item.seq)
        this.search.total = Number.isFinite(data.total) ? data.total : hits.length
        return this.search.results
      } finally {
        this.search.searching = false
      }
    },

    clearSearch() {
      this.search = initialSearch()
    },
  },
})
