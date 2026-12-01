<script setup>
// 整体布局：顶栏 32px / 工具栏 auto（概览表要撑开）/ 主体 1fr / 状态栏 24px；右列随侧栏宽度自适应。
// 左侧再分 主窗口(1fr) + 命令行。
// （状态窗口搬进了分栏内部 —— 每个分栏底部各带一个，跟着该栏当前标签。）
</script>

<template>
  <div class="grid h-screen w-screen grid-rows-[32px_auto_1fr_24px] overflow-hidden bg-[#1e1e1e] text-[13px] text-[#d4d4d4]">
    <slot name="menu" />
    <slot name="toolbar" />
    <div class="grid min-h-0 grid-cols-[1fr_auto]">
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
