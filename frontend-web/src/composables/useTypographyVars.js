// 主页面 UI 排版变量注入（Home 根节点 + body）。
//
// 为什么还要写 body：Element Plus 的 el-select 下拉等弹层会 teleport 到 body，
// 只挂 Home 根节点上的 CSS 变量覆盖不到这些弹层 → Home 挂载期间把同一组变量
// 与 Element Plus 的字体/字号变量同步到 body，卸载时清理，避免污染编辑器 /
// 配置 / 回放等独立页面。
//
// 口径（2026-12-26）：字号跟随终端字号；字体固定为系统 UI 栈（不跟随终端字体）。
import { computed, onBeforeUnmount, watchEffect } from 'vue'
import { termFontSize } from '../termFont.js'
import { uiTypographyStyle } from '../uiTypography.js'

/** 随变量表同步到 body 的 Element Plus 变量映射（值 = 源 CSS 变量名）。 */
const EL_VAR_MAP = {
  '--el-font-family': '--pymud-ui-font-family',
  '--el-font-size-base': '--pymud-ui-font-size',
  '--el-font-size-medium': '--pymud-ui-font-size',
  '--el-font-size-large': '--pymud-ui-font-size',
  '--el-font-size-extra-large': '--pymud-ui-font-size',
  '--el-font-size-small': '--pymud-ui-font-size-sm',
  '--el-font-size-extra-small': '--pymud-ui-font-size-2xs',
  '--el-component-size-small': '--pymud-ui-control-height',
}

/** body 上需要同步 / 清理的全部变量名。 */
const BODY_VAR_KEYS = [
  '--pymud-ui-font-family',
  '--pymud-ui-font-size',
  '--pymud-ui-font-size-sm',
  '--pymud-ui-font-size-xs',
  '--pymud-ui-font-size-2xs',
  '--pymud-ui-menu-height',
  '--pymud-ui-tab-height',
  '--pymud-ui-status-height',
  '--pymud-ui-control-height',
  ...Object.keys(EL_VAR_MAP),
]

export { EL_VAR_MAP, BODY_VAR_KEYS }

/**
 * 主页面排版变量（computed，仅随终端字号选择更新）。
 *
 * @returns {import('vue').ComputedRef<Record<string, string>>}
 */
export function useTypographyVars() {
  const style = computed(() => uiTypographyStyle(termFontSize.value))

  if (typeof document !== 'undefined') {
    watchEffect(() => {
      const values = style.value
      const body = document.body
      if (!body) return
      // teleport 到 body 的 Element Plus 弹层（会话下拉 / 确认框等）靠这个类
      // 命中全局排版规则；Home 卸载时一并移除。
      body.classList.add('pymud-ui-scope')
      for (const key of Object.keys(values)) {
        body.style.setProperty(key, values[key])
      }
      for (const [elKey, sourceKey] of Object.entries(EL_VAR_MAP)) {
        body.style.setProperty(elKey, values[sourceKey])
      }
    })
  }

  onBeforeUnmount(() => {
    if (typeof document === 'undefined' || !document.body) return
    document.body.classList.remove('pymud-ui-scope')
    for (const key of BODY_VAR_KEYS) {
      document.body.style.removeProperty(key)
    }
  })

  return style
}
