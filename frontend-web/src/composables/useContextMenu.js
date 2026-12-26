import { ref } from 'vue'

/**
 * 右键菜单（D17）—— 实时终端与回放页共用。
 *
 * **为什么抽成 composable**：两处的行为完全一样（点外面收起 / Esc 收起 /
 * 摆位钳制）→ 抄两份必然漂。
 *
 * ⚠️ **收起靠 window 的 click**：菜单自身的点击要 `@click.stop` 挡住，
 *   否则「点菜单项」会同时触发 window 的 click → 菜单刚打开就被关掉
 *   （菜单项的点击处理就跑不到了）。
 */

/** 「复制文本」菜单项。 */
const ITEM_TEXT = { kind: 'text', label: '复制文本' }
/** 「复制 ANSI」菜单项（服务端原文，逐字节原样）。 */
const ITEM_ANSI = { kind: 'ansi', label: '复制ANSI' }

/**
 * 右键菜单的复制项（文本 / ANSI）。
 *
 * ⚠️ 复制 VT 的 UI 入口已移除（2026-12-25）：终端仍保留 `copyVT` API，
 *   但下拉菜单与右键/弹出菜单都不再展示该操作项。
 */
export const COPY_MENU_ITEMS = [ITEM_TEXT, ITEM_ANSI]

/** 回放页菜单项（沿用旧导出名；与实时终端同为文本 / ANSI 两项）。 */
export const COPY_MENU_ITEMS_NO_VT = COPY_MENU_ITEMS

/**
 * 右键菜单的开合状态。
 *
 * @returns `{ menu, open, close }` —— `menu` 是 `{ open, x, y }`（视口坐标）。
 */
export function useContextMenu() {
  const menu = ref({ open: false, x: 0, y: 0 })

  /** 关掉菜单（并摘掉全局监听）。 */
  function close() {
    if (typeof window !== 'undefined') {
      window.removeEventListener('click', close)
      window.removeEventListener('keydown', onKeydown)
    }
    if (!menu.value.open) return
    menu.value = { ...menu.value, open: false }
  }

  /** Esc → 关掉菜单。 */
  function onKeydown(event) {
    if (event.key === 'Escape') close()
  }

  /**
   * 在视口坐标 `(clientX, clientY)` 处打开菜单。
   *
   * ⚠️ **坐标是视口坐标**（`clientX/clientY`）→ 菜单用 `position: fixed` 摆。
   */
  function open(clientX, clientY) {
    if (typeof window !== 'undefined') {
      window.addEventListener('click', close)
      window.addEventListener('keydown', onKeydown)
    }
    menu.value = { open: true, x: clientX, y: clientY }
  }

  return { menu, open, close }
}
