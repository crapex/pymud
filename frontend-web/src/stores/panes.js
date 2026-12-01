// 工作区的分栏 / 标签布局状态（Pinia）。
//
// 不变量：sessionStore.activeSessionId 恒等于「焦点栏的当前标签的 session id」。
// StatusBar / RightSidebar / GlobalToolbar / CommandLineInput / MenuBar 全都只认
// store.activeSessionId —— 守住这个不变量，它们都不用跟着分栏改造。
//
// 一个会话同时只出现在一个栏里：跨栏拖动是「移动」不是「复制」。
import { defineStore } from 'pinia'
import { useSessionStore } from './session.js'

export const usePanesStore = defineStore('panes', {
  state: () => ({
    // 至少留一栏：空栏也是合法状态（工作区不能整个塌掉）
    panes: [{ id: 'p1', tabs: [], activeTabId: null }],
    focusedPaneId: 'p1',
    // 新栏的 id 序号（放 state 里，跟着 store 实例走，测试可预期）
    paneSeq: 1,
    // 正在被拖动的标签：跨组件共享的拖拽态。
    // 浏览器里跨元素拖动靠 dataTransfer 传递，这里兜底（drop 时读不到 dataTransfer 就用它）。
    draggingSessionId: null,
    // 请求把键盘焦点交给底部命令行的请求计数（点某个分栏的 xterm 主体时 +1）。
    // 用递增序号而不是布尔：连点两下也要触发两次 watch。
    commandFocusSeq: 0,
    statusHeight: 0,
  }),
  getters: {
    focusedPane: (state) => state.panes.find((p) => p.id === state.focusedPaneId) || state.panes[0] || null,
    allTabSessions: (state) => state.panes.flatMap((p) => p.tabs),
    paneOfSession: (state) => (sid) => state.panes.find((p) => p.tabs.includes(sid)) || null,
  },
  actions: {
    setStatusHeight(px) {
      if (!Number.isFinite(px)) return
      this.statusHeight = Math.max(40, Math.min(window.innerHeight - 200, px))
    },
    /** 请求把键盘焦点交给底部命令行（点某个分栏的 xterm 主体时触发）。 */
    requestCommandFocus() {
      this.commandFocusSeq++
    },

    /**
     * 把会话 store 的活动会话对齐到「焦点栏的当前标签」。
     * 幂等：值没变就不动 —— 这是「点标签 ↔ 外部 setActive」两个方向收敛的关键。
     */
    syncActive() {
      const session = useSessionStore()
      const sid = this.focusedPane?.activeTabId || null
      if (sid) {
        if (session.activeSessionId !== sid) session.setActive(sid)
      } else if (session.activeSessionId) {
        // setActive(null) 是空操作（store 的入参守卫），清空只能直接写 state
        session.activeSessionId = null
      }
    },

    /** 切焦点栏。焦点栏变了，当前标签就是它的那一个 —— 不变量跟着走。 */
    focusPane(paneId) {
      const pane = this.panes.find((p) => p.id === paneId)
      if (!pane) return
      this.focusedPaneId = paneId
      this.syncActive()
    },

    /** 激活某栏的某个标签，并把焦点切到该栏。 */
    activateTab(paneId, sessionId) {
      const pane = this.panes.find((p) => p.id === paneId)
      if (!pane || !sessionId) return
      if (!pane.tabs.includes(sessionId)) pane.tabs.push(sessionId)
      pane.activeTabId = sessionId
      this.focusedPaneId = paneId
      this.syncActive()
    },

    /**
     * 在目标栏（默认=焦点栏）确保有该会话的标签并激活它。**幂等**。
     * 会话已经开在别的栏里时就地激活，不搬走 —— 搬走会毁掉用户摆好的分栏布局。
     */
    ensureTab(sessionId, paneId) {
      if (!sessionId) return
      const existing = this.panes.find((p) => p.tabs.includes(sessionId))
      if (existing) {
        this.activateTab(existing.id, sessionId)
        return
      }
      const target = this.panes.find((p) => p.id === (paneId || this.focusedPaneId)) || this.panes[0]
      if (!target) return
      target.tabs.push(sessionId)
      this.activateTab(target.id, sessionId)
    },

    /**
     * 栏里没标签了就把它从布局里删掉。返回是否真的删掉了 ——
     * splitOut 靠它决定新栏插到哪个位置。
     *
     * 「最后一栏不能消失」是 closeTab 的规则（工作区不能整个塌掉），
     * 所以 panes.length <= 1 时不删。splitOut 有早返回保证它走到这里时
     * 必然还有别的栏，所以这条例外在那里不会被撞上。
     */
    dropEmptyPane(pane) {
      if (pane.tabs.length || this.panes.length <= 1) return false
      const pos = this.panes.indexOf(pane)
      if (pos < 0) return false // 不在布局里的栏（splice(-1) 会误删最后一栏）
      this.panes.splice(pos, 1)
      // 焦点栏被删了 → 焦点落到还存在的栏上（不能指向已删除的栏 id）
      if (this.focusedPaneId === pane.id) {
        this.focusedPaneId = this.panes[Math.min(pos, this.panes.length - 1)].id
      }
      return true
    },

    /**
     * 关掉一个标签。
     * 栏空了 → 该栏消失；但最后一栏要留着（工作区不能塌掉）。
     */
    closeTab(paneId, sessionId) {
      const pane = this.panes.find((p) => p.id === paneId)
      if (!pane) return
      const idx = pane.tabs.indexOf(sessionId)
      if (idx < 0) return
      pane.tabs.splice(idx, 1)
      if (pane.activeTabId === sessionId) {
        // 关掉当前标签：优先接右边的，没有就接左边的
        pane.activeTabId = pane.tabs[idx] ?? pane.tabs[idx - 1] ?? null
      }
      this.dropEmptyPane(pane)
      this.syncActive()
    },

    /**
     * 跨栏 / 同栏拖动标签（移动，不是复制）。
     * toIndex 是插入位置（按目标栏的标签序），-1 / 越界都落到末尾。
     */
    moveTab(sessionId, toPaneId, toIndex = -1) {
      const target = this.panes.find((p) => p.id === toPaneId)
      if (!target) return
      const from = this.panes.find((p) => p.tabs.includes(sessionId))
      let index = toIndex
      if (from) {
        const oldIdx = from.tabs.indexOf(sessionId)
        from.tabs.splice(oldIdx, 1)
        if (from.id === target.id) {
          // 同栏换序：插入下标是按原数组算的，摘掉源标签后要左移一位
          if (index > oldIdx) index -= 1
        } else if (from.activeTabId === sessionId) {
          from.activeTabId = from.tabs[Math.min(oldIdx, from.tabs.length - 1)] ?? null
        }
      }
      if (index < 0 || index > target.tabs.length) index = target.tabs.length
      target.tabs.splice(index, 0, sessionId)
      // 拖进别的栏 → 它成为那一栏的当前标签；
      // 同栏换序不动当前标签（用户只是调顺序，焦点别跟着乱跳）
      if (!from || from.id !== target.id) target.activeTabId = sessionId
      // 源栏被摘空了 → 源栏消失（空栏留在布局里永远关不掉）。
      // 同栏换序时 from 就是 target，标签马上塞回去，不会空。
      if (from && from.id !== target.id) this.dropEmptyPane(from)
      this.focusedPaneId = target.id
      this.syncActive()
    },

    /** 把会话拆到 fromPaneId **右侧**的新分栏里。 */
    splitOut(sessionId, fromPaneId) {
      const from =
        this.panes.find((p) => p.id === fromPaneId) || this.panes.find((p) => p.tabs.includes(sessionId))
      if (!from) return
      const idx = from.tabs.indexOf(sessionId)
      if (idx < 0) return
      // 退化情形：源栏只有这一个标签，而它就是唯一一栏 —— 拆出去只是把标签从 p1
      // 挪到 p2，视觉毫无变化，却会因为 pane id 变了让 :key 变化 → XtermView 重挂载、
      // term.dispose() 丢掉滚动位置。这种情况下不拆，比拆出个关不掉的空栏强。
      if (from.tabs.length === 1 && this.panes.length === 1) return
      const fromPos = this.panes.indexOf(from)
      from.tabs.splice(idx, 1)
      if (from.activeTabId === sessionId) {
        from.activeTabId = from.tabs[idx] ?? from.tabs[idx - 1] ?? null
      }
      // 源栏被摘空了 → 源栏消失，新栏补上源栏原来的位置（否则会跑到最右边）；
      // 源栏没空 → 新栏照旧插在源栏右边。
      // 走到这里说明「源栏还有别的标签」或「布局里还有别的栏」（上面的早返回），
      // 所以 dropEmptyPane 的「最后一栏不删」例外不会挡路。
      const insertPos = this.dropEmptyPane(from) ? fromPos : fromPos + 1
      const id = `p${++this.paneSeq}`
      this.panes.splice(insertPos, 0, {
        id,
        tabs: [sessionId],
        activeTabId: sessionId,
      })
      this.focusedPaneId = id
      this.syncActive()
    },
  },
})
