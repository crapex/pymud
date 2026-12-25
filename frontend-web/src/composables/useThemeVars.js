// 主题变量：把「终端主题」压成一整套 CSS 变量，供页面根节点一次性挂上。
//
// 变量分三组，职责不同：
//   --pymud-window-*（6）  表面色：终端主题的背景 / 前景 + 由前景派生的交互色
//   --pymud-term-*（16）   终端 16 色板：DOM 侧 ANSI 文本与终端同色
//   --pymud-ui-*（16）     应用 UI 中性色：边框 / 次要文字 / 强调色 / 语义色，
//                         按亮暗档位取两套值（暗色 = 改动前的 VS Code 深色常量）
//
// 为什么合成一个 composable 而不是三个：Home / replay / config 三页各自要用其中
// 几组，拆开就会出现「replay 忘了取 ui 组」的漏挂。合成一处，三页各自整份挂上，
// 漏不掉。
//
// ⚠️ 编辑器页（/editor）**刻意不用**它 —— 那页保持原样（见 docs/design/terminal/terminal-theme.md §14）。
import { computed } from 'vue'
import { useConfigStore } from '../stores/config.js'
import { windowThemeStyle } from '../terminalTheme.js'
import { uiThemeStyle, isDarkTheme } from '../uiTheme.js'

/** 主题 → CSS 变量表（computed，随配置热更新）。 */
export function useThemeVars() {
  const config = useConfigStore()
  return computed(() => {
    const theme = config.terminalTheme
    return {
      ...windowThemeStyle(theme),
      ...uiThemeStyle(isDarkTheme(theme)),
    }
  })
}
