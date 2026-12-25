<script setup>
// 复制的**右键菜单**（D17）—— 实时终端与回放页共用同一个组件。
//
// **行为口径**（与 v1 `XtermView.vue` 的 `onContextMenu` 一致）：
//   · **有选区**才拦下右键 → 弹这个菜单；点外面 / Esc → 收起；
//   · **没有选区**不拦 → 浏览器原生菜单照常（那是用户要的「粘贴」等）。
//
// ⚠️ **摆位按视口钳制**：菜单用 `position: fixed`（坐标 = `clientX/clientY`）→
//   靠近屏幕右下角时要往里收，否则菜单有一半在屏幕外点不到。
import { nextTick, onMounted, ref, watch } from 'vue'

const props = defineProps({
  /** 菜单左上角的视口横坐标（`clientX`）。 */
  x: { type: Number, required: true },
  /** 菜单左上角的视口纵坐标（`clientY`）。 */
  y: { type: Number, required: true },
  /** 菜单项（`{ kind, label }` 数组）。 */
  items: { type: Array, default: () => [] },
})

const emit = defineEmits(['pick'])

const el = ref(null)
/** 实际摆位（钳制后的结果）。 */
const pos = ref({ left: props.x, top: props.y })

/** 摆位钳制：菜单整体留在视口里。 */
function clamp() {
  const node = el.value
  if (!node) return
  const rect = node.getBoundingClientRect()
  // 量不到尺寸（还没布局 / 无头环境）→ 用兜底值，避免摆到屏幕外。
  const width = rect.width || 160
  const height = rect.height || 100
  const viewWidth = typeof window !== 'undefined' ? window.innerWidth || 0 : 0
  const viewHeight = typeof window !== 'undefined' ? window.innerHeight || 0 : 0
  let left = props.x
  let top = props.y
  if (viewWidth > 0 && left + width > viewWidth) left = Math.max(0, viewWidth - width)
  if (viewHeight > 0 && top + height > viewHeight) top = Math.max(0, viewHeight - height)
  pos.value = { left, top }
}

// 位置变了 → 重新摆（钳制要在**渲染之后**量尺寸）。
watch(
  () => [props.x, props.y],
  () => {
    pos.value = { left: props.x, top: props.y }
    void nextTick(clamp)
  },
)

onMounted(() => {
  void nextTick(clamp)
})
</script>

<template>
  <!--
    ⚠️ `@click.stop`：菜单自身的点击**不要**冒泡到 window → 否则 window 的
      「点外面收起」会立刻把菜单关掉（菜单项的处理就跑不到）。
  -->
  <div
    ref="el"
    class="fixed z-[1100] min-w-36 border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] py-1 shadow-lg"
    data-test="copy-context-menu"
    :style="{ left: `${pos.left}px`, top: `${pos.top}px` }"
    @click.stop
  >
    <button
      v-for="item in items"
      :key="item.kind"
      class="flex w-full items-center gap-6 px-3 py-1 text-left hover:bg-[var(--pymud-window-hover)]"
      :data-test="`copy-context-${item.kind}`"
      @click="emit('pick', item.kind)"
    >
      {{ item.label }}
    </button>
  </div>
</template>
