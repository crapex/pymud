// #message 全局模态提示队列（mud.app.message.show 驱动，不绑定会话订阅）。
//
// 多端各自维护一份队列：同一 dialog_id 在当前页只展示一次；多条消息 FIFO 串行展示；
// 离线不缓存、不补发，畸形载荷静默忽略。
import { defineStore } from 'pinia'

export const MAX_DIALOG_QUEUE = 50
export const MAX_SEEN_DIALOG_IDS = 200

/** 校验并归一帧载荷；畸形返回 null。 */
export function normalizeMessageDialog(frame) {
  if (!frame || typeof frame !== 'object' || Array.isArray(frame)) return null
  if (frame.type !== 'mud.app.message.show') return null
  if (typeof frame.dialog_id !== 'string' || !frame.dialog_id) return null
  if (typeof frame.session !== 'string') return null
  if (typeof frame.title !== 'string') return null
  if (typeof frame.text !== 'string') return null
  return {
    dialogId: frame.dialog_id,
    session: frame.session,
    title: frame.title,
    text: frame.text,
  }
}

export const useMessageDialogStore = defineStore('messageDialog', {
  state: () => ({
    queue: [],
    seen: [],
  }),
  getters: {
    current: (state) => state.queue[0] || null,
  },
  actions: {
    enqueue(frame) {
      const dialog = normalizeMessageDialog(frame)
      if (!dialog) return false
      if (this.seen.includes(dialog.dialogId)) return false
      this.seen.push(dialog.dialogId)
      if (this.seen.length > MAX_SEEN_DIALOG_IDS) {
        this.seen.splice(0, this.seen.length - MAX_SEEN_DIALOG_IDS)
      }
      this.queue.push(dialog)
      if (this.queue.length > MAX_DIALOG_QUEUE) {
        this.queue.splice(0, this.queue.length - MAX_DIALOG_QUEUE)
      }
      return true
    },
    dismissCurrent() {
      this.queue.shift()
    },
    reset() {
      this.queue = []
      this.seen = []
    },
  },
})
