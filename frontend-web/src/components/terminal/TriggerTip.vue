<script setup>
// 触发器提示框 —— **实时终端与回放页共用同一份**（D31，2026-12-24）。
//
// **为什么要抽成组件**：两个页面各写一份模板 → 格式迟早会漂。
// 回放页之前就是**另一套**（tailwind 拼的纯文本行，与终端的 `.trigger-tip*`
// 完全不是一回事：没有 id 行、没有「组 / 模式 / 通配」的分栏、没有等宽字体）。
// 共用一份组件 → **格式与内容结构上**一致（不是「抄一份模板」）。
//
// **摆位**：贴在标记的**左边**（v1 的摆位：不遮住标记本身）；靠边时向内收。
//
// 样式走全局的 `.trigger-tip*`（`src/style.css`）—— 与 v1 的提示框同一份外观。

import { nextTick, onMounted, ref, watch } from 'vue'

const props = defineProps({
  /** 触发器明细行（`buildTooltipRows` 的产物）。 */
  rows: { type: Array, default: () => [] },
  /** 标记在宿主里的 x（CSS px）。 */
  anchorX: { type: Number, default: 0 },
  /** 标记在宿主里的 y（CSS px）。 */
  anchorY: { type: Number, default: 0 },
  /** 宿主元素（摆位要靠它算边界）。 */
  host: { type: Object, default: null },
})

const emit = defineEmits(['mouseenter', 'mouseleave'])

const el = ref(null)
const left = ref(0)
const top = ref(0)

/** 摆在标记的左边；靠边时向内收。 */
function place() {
  const node = el.value
  const host = props.host
  if (!node || !host) return
  const rect = node.getBoundingClientRect()
  // 量不到尺寸（还没布局 / 无头环境）→ 用兜底值，避免除以零 / 摆到屏幕外。
  const width = rect.width || 300
  const height = rect.height || 160
  const hostRect = host.getBoundingClientRect?.()
  const hostWidth = hostRect?.width || host.clientWidth || 0
  const hostHeight = hostRect?.height || host.clientHeight || 0
  let x = props.anchorX - 8 - width
  let y = props.anchorY
  if (hostWidth > 0) x = Math.max(0, Math.min(x, hostWidth - width))
  if (hostHeight > 0) y = Math.max(0, Math.min(y, hostHeight - height))
  left.value = x
  top.value = y
}

onMounted(() => {
  nextTick(place)
})

watch(
  () => [props.rows, props.anchorX, props.anchorY],
  () => {
    nextTick(place)
  },
  { deep: true },
)
</script>

<template>
  <div
    ref="el"
    class="trigger-tip"
    data-test="trigger-tip"
    :style="{ left: `${left}px`, top: `${top}px` }"
    @mouseenter="emit('mouseenter')"
    @mouseleave="emit('mouseleave')"
  >
    <div class="trigger-tip-title">触发 {{ rows.length }} 个</div>
    <div v-for="row in rows" :key="row.id" class="trigger-tip-trigger">
      <!--
        「组」并到 id 那一行（D30）—— 每条触发器少一行 → 盒子更矮、宽高比更合理。
      -->
      <div class="trigger-tip-id">
        <span class="trigger-tip-name">
          {{ ['①','②','③','④','⑤','⑥','⑦','⑧','⑨','⑩'][row.index] || `${row.index + 1}.` }}
          {{ row.id }}
        </span>
        <span class="trigger-tip-group">组：{{ row.group || '（无）' }}</span>
      </div>
      <div class="trigger-tip-field">
        <span>模式</span><span class="trigger-tip-mono">{{ row.patterns }}</span>
      </div>
      <div class="trigger-tip-field">
        <span>通配</span>
        <span class="trigger-tip-mono">{{ row.wildcards.map((value) => `⟨${value}⟩`).join(' ') }}</span>
      </div>
    </div>
  </div>
</template>
