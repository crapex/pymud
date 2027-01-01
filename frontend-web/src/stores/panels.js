// 面板 id 是 WS 帧寻址面板的键：
//  - 初始集合来自配置 client.frontend.right_panels（L1），配置到达前右栏为空；
//  - 运行期收到不在集合里的 panel 时由 openPanel(id) 动态创建，标题取 id（L2）。
import { defineStore } from 'pinia'

export const MAX_PANELS = 8

// 每面板本地保留的消息条数，超出丢最旧（L7）
export const MAX_PANEL_MESSAGES = 200

// 消息自增 id：作为渲染 key，头插时保证每行 DOM 不被按位重排重建（图片不闪烁）
let nextMessageId = 1

export const usePanelsStore = defineStore('panels', {
  state: () => ({
    // [{ id, title, short, open }]，无内置面板
    panels: [],
    // 最近一次 initFromConfig 建立的配置面板 id：用于区分配置面板与 openPanel 建的动态面板
    configIds: [],
    // { [panelId]: [消息...] }：与面板开关解耦，面板被关闭后消息照常写入（L6）
    messages: {},
    // { [panelId]: { [message_id]: true } }：重连补发去重
    seenMessageIds: {},
    // { [panelId]: sessionName }：右栏面板按会话筛选；未设置/空串 = 全部会话
    sessionFilters: {},
    activeId: null,
    collapsed: false,
    width: 320,
    panelSizes: {},
  }),
  getters: {
    openPanels: state => state.panels.filter(panel => panel.open),
  },
  actions: {
    /**
     * 按配置初始化面板集合；同 id 保留既有开关状态（重复挂载不丢状态），activeId 兜到第一个面板。
     * 配置可能晚于 L2 动态面板到达（广播先到、配置后到）：不在新配置、也不在上次配置里的
     * 动态面板必须保留，追加在配置面板之后，否则会被 `this.panels = next` 丢掉。
     */
    initFromConfig(list) {
      const items = (Array.isArray(list) ? list : [])
        .filter(item => item && typeof item.id === 'string' && item.id)
      const ids = items.map(item => item.id)
      const next = items.map(item => {
        const title = item.title || item.id
        const existing = this.panels.find(panel => panel.id === item.id)
        return existing
          ? { ...existing, title, short: title }
          : { id: item.id, title, short: title, open: true }
      })
      // 上次配置里的面板若这次不在配置中，按「配置决定集合」照常移除（见 panels.spec）
      const prevConfigIds = new Set(this.configIds)
      for (const panel of this.panels) {
        if (!ids.includes(panel.id) && !prevConfigIds.has(panel.id)) next.push(panel)
      }
      this.panels = next
      this.configIds = ids
      if (!next.some(panel => panel.id === this.activeId)) {
        this.activeId = next[0]?.id ?? null
      }
    },
    setWidth(px) {
      if (!Number.isFinite(px)) return
      this.width = Math.min(Math.max(0, window.innerWidth - 320), Math.max(200, px))
    },
    openPanel(id, title) {
      let panel = this.panels.find(panel => panel.id === id)
      if (!panel) {
        if (this.panels.length >= MAX_PANELS) return null
        this.panels.push({ id, title: title || id, short: title || id, open: true })
        panel = this.panels[this.panels.length - 1]
      }
      panel.open = true
      this.activeId = id
      return panel
    },
    closePanel(id) {
      const panel = this.panels.find(panel => panel.id === id)
      if (!panel) return
      panel.open = false
      delete this.panelSizes[id]
      if (this.activeId === id) {
        this.activeId = this.openPanels[this.openPanels.length - 1]?.id || null
      }
    },
    /**
     * 写入一条面板消息（不改变面板开关状态）：插入到列表最前端，列表按新→旧排列；
     * 超过 MAX_PANEL_MESSAGES 丢最旧（数组尾部）。
     */
    appendMessage(id, message) {
      const list = this.messages[id] || (this.messages[id] = [])
      const messageId = typeof message?.message_id === 'string' ? message.message_id : ''
      if (messageId) {
        const seen = this.seenMessageIds[id] || (this.seenMessageIds[id] = {})
        if (seen[messageId]) return list
        seen[messageId] = true
      }
      list.unshift({ ...message, id: nextMessageId++ })
      if (list.length > MAX_PANEL_MESSAGES) {
        const dropped = list.splice(MAX_PANEL_MESSAGES)
        const seen = this.seenMessageIds[id]
        if (seen) {
          for (const item of dropped) {
            if (item?.message_id) delete seen[item.message_id]
          }
        }
      }
      return list
    },
    setPanelSize(id, px) {
      this.panelSizes[id] = px
    },
    setSessionFilter(id, session) {
      const value = typeof session === 'string' ? session.trim() : ''
      if (value) this.sessionFilters[id] = value
      else delete this.sessionFilters[id]
    },
    toggleCollapse() {
      this.collapsed = !this.collapsed
    },
    setCollapsed(v) {
      this.collapsed = !!v
    },
  },
})
