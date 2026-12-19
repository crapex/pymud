// 全局亮暗档位：把终端主题的亮暗同步到 <html> 的 class 上。
//
// 为什么必须动 <html>：Element Plus 的暗色变量定义在 `html.dark` 上，而它的
// 下拉 / 弹层被 teleport 到 `body` —— **局部作用域的变量覆盖不到弹层**。
// 所以「EP 组件跟随主题」没有局部方案：要么改 <html> 的类（全局生效），要么不改。
// 半改的结果是「框浅弹深」，比不改更难看。
//
// 副作用面：<html> 的类会同时影响主窗体、replay 页、config 页里的全部 EP 组件
// （登录框、会话下拉、各类对话框）—— 用户明确要的行为：「el 组件一起跟随」。
//
// ⚠️ 编辑器页（/editor）例外：那一页刻意保持原样（写死的 VS Code 深色），
// 它的 ElMessage 提示也不该在深色界面里弹一个白底 —— 所以路由在 /editor 时
// 强制保持 dark，不看终端主题。该页其余部分不含任何 EP 组件（见 components/editor/），
// 配色写死在自身根节点上，不受这里影响。
//
// 放在 App.vue（而不是各页面）里做，是为了保证**全局唯一写入点** ——
// 多页各写各的会在路由切换时出现「谁最后写谁说了算」的竞态。
import { computed, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useConfigStore } from '../stores/config.js'
import { themeSignature } from '../terminalTheme.js'
import { isDarkTheme } from '../uiTheme.js'

/** 保持原样的页面：编辑器页。 */
const FROZEN_ROUTES = ['/editor']

/** 同步 <html> 的 dark 类；返回当前档位（true = 暗色）。 */
export function useThemeMode() {
  const config = useConfigStore()
  const route = useRoute()
  const isDark = computed(() => isDarkTheme(config.terminalTheme))
  const frozen = computed(() => FROZEN_ROUTES.includes(route?.path ?? ''))

  // watch 的是**内容签名**而不是主题对象：getter 每次求值都返回新对象，
  // 直接 watch 对象会每次配置重载都触发一次（无谓的 class 反复切换）。
  // 拼成一个字符串：签名 + 路由，任意一项变化才触发。
  watch(
    () => `${themeSignature(config.terminalTheme)}|${route?.path ?? ''}`,
    () => {
      document.documentElement.classList.toggle('dark', frozen.value || isDark.value)
    },
    { immediate: true },
  )

  return { isDark, frozen }
}
