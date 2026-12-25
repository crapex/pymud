// 最近一次复制的内容（Pinia）：供触发器测试窗口预填 / 跟随替换。
//
// 复制有两条路径（菜单、快捷键、右键菜单），最终都收口到 copyWithFeedback ——
// 那里把内容写进本 store，浮窗 watch 它即可。
//
// 语义：
// - lastText：最近一次「复制文本」的纯文本内容
// - lastAnsi：最近一次「复制ANSI」/「复制为VT」的原始内容（含转义序列）
// - last：两者中最近发生的那一次的内容（浮窗预填优先用它）
import { defineStore } from 'pinia'

export const useClipboardStore = defineStore('clipboard', {
  state: () => ({
    lastText: '',
    lastAnsi: '',
    last: '',
    lastKind: '', // 'text' | 'ansi' | 'vt' | ''
  }),
  getters: {
    /** 是否有过一次成功的复制。 */
    hasCopy: (state) => !!state.last,
    /** 最近一次复制的内容（浮窗预填用）。 */
    lastCopied: (state) => state.last,
  },
  actions: {
    /**
     * 记录一次复制。
     * @param {'text'|'ansi'|'vt'} kind 复制种类
     * @param {string} content 复制到的内容
     */
    record(kind, content) {
      const text = String(content ?? '')
      if (!text) return
      // ⚠️ 'vt'（引擎重建的 VT 序列）也**含转义序列** → 与 'ansi' 同槽。
      if (kind === 'ansi' || kind === 'vt') this.lastAnsi = text
      else this.lastText = text
      this.last = text
      this.lastKind = kind === 'ansi' || kind === 'vt' ? kind : 'text'
    },
    clear() {
      this.lastText = ''
      this.lastAnsi = ''
      this.last = ''
      this.lastKind = ''
    },
  },
})
