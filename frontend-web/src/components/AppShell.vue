<script setup>
// 整体布局：顶栏 32px / 工具栏 auto（概览表要撑开）/ 主体 1fr / 状态栏 24px；右列随侧栏宽度自适应。
// 左侧再分 主窗口(1fr) + 命令行。
// （状态窗口搬进了分栏内部 —— 每个分栏底部各带一个，跟着该栏当前标签。）
</script>

<template>
  <div
    class="pymud-app-shell grid h-screen w-screen overflow-hidden bg-[var(--pymud-window-bg)] pymud-ui-text text-[var(--pymud-ui-fg)]"
  >
    <!--
      背景 / 前景走主题变量（--pymud-window-bg / --pymud-window-fg）：
      变量由 Home.vue 用 useThemeVars() 挂在本根节点上，主窗体整体跟随终端主题。
      其余颜色（边框、弱化灰、强调色）保持写死值 —— 本期只投影背景与前景。
    -->
    <slot name="menu" />
    <slot name="toolbar" />
    <div class="grid min-h-0 min-w-0 grid-cols-[1fr_auto]">
      <div class="grid min-h-0 min-w-0 grid-rows-[1fr_auto]">
        <div class="min-h-0 min-w-0">
          <slot name="workspace" />
        </div>
        <slot name="command" />
      </div>
      <div class="min-h-0 overflow-hidden">
        <slot name="sidebar" />
      </div>
    </div>
    <slot name="status" />
  </div>
</template>

<style scoped>
.pymud-app-shell {
  /* 显式把根列钉在容器宽度上：缺省隐式 auto 列会被工具栏里的固定像素宽
     （如概览表）撑住 → 浏览器窗口缩窄时主行仍保留旧宽度、右侧栏被挤出屏幕。 */
  grid-template-columns: minmax(0, 1fr);
  grid-template-rows:
    var(--pymud-ui-menu-height, 32px)
    auto
    minmax(0, 1fr)
    var(--pymud-ui-status-height, 24px);
}
</style>
