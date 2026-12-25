<script setup>
// 触摸选区的**叠加层**：拖拽把手 + 放大镜（M5 S5.2-d）。
//
// 画在终端画布**之上**的一层：
//   · **拖拽把手** —— 选区两端的两个把手，拖动可调整选区端点
//     （Android / iOS 终端的惯例）；
//   · **放大镜** —— 拖动时在指针附近显示**放大的内容**（手指会挡住被拖的
//     那一格 → 没有放大镜就拖不准）。
//
// ⚠️ **只管画，不碰引擎** —— 把手拖到哪由父组件决定（它才知道引擎的格坐标）。
//
// ⚠️ **坐标一律用宿主坐标**（CSS 像素）：叠加层是画布上的绝对定位元素。
//
// ⚠️ 本组件是**纯 JS**（与仓库其它 .vue 一致 —— 仓库里没有 `lang="ts"` 的组件）。
import { computed, ref, watch } from 'vue'
import { handleAnchors, magnifierLayout } from '../../terminal/view/selectionOverlay.ts'

const props = defineProps({
  /** 当前选区（`null` = 没有 → 不画把手）。 */
  selection: { type: Object, default: null },
  /** 网格几何（宿主坐标）。 */
  geometry: { type: Object, required: true },
  /** 指针位置（宿主坐标）；`null` = 不画放大镜。 */
  pointer: { type: Object, default: null },
  /** 放大镜的源画布（主终端画布）。 */
  sourceCanvas: { type: Object, default: null },
  /** 设备像素比。 */
  dpr: { type: Number, default: 1 },
  /** 放大镜的宽 / 高（CSS 像素）。 */
  magnifierWidth: { type: Number, default: 132 },
  magnifierHeight: { type: Number, default: 88 },
  /** 放大倍数。 */
  zoom: { type: Number, default: 2 },
})

const emit = defineEmits(['handle-drag'])

/** 放大镜的画布。 */
const magnifierEl = ref(null)

/** 把手的锚点（宿主坐标）。 */
const anchors = computed(() => {
  if (!props.selection) return null
  return handleAnchors(props.selection, props.geometry)
})

/** 放大镜的布局。 */
const magnifier = computed(() => {
  const pointer = props.pointer
  if (!pointer) return null
  const canvas = props.sourceCanvas
  const width = canvas?.clientWidth ?? props.geometry.cols * props.geometry.cellWidth
  const height = canvas?.clientHeight ?? props.geometry.rows * props.geometry.cellHeight
  return magnifierLayout({
    pointerX: pointer.x,
    pointerY: pointer.y,
    // ⚠️ 指针是**宿主坐标**，取景是**画布坐标** → 要告诉布局函数画布的
    //   横 / 纵向偏移（画布在宿主里按 padding + 余量定位）。
    canvasTop: props.geometry.originY ?? 0,
    canvasLeft: props.geometry.originX ?? 0,
    canvasWidth: width,
    canvasHeight: height,
    width: props.magnifierWidth,
    height: props.magnifierHeight,
    zoom: props.zoom,
    // 镜子放在指针**上方一行** → 不挡住手指正在碰的那一格
    gap: props.geometry.cellHeight,
  })
})

/**
 * 画放大镜：把主画布的取景区域**放大**画进镜子。
 *
 * ⚠️ 主画布的**内部分辨率 = CSS 尺寸 × dpr** → 取景的源坐标要乘 dpr。
 */
function drawMagnifier() {
  const canvas = magnifierEl.value
  const source = props.sourceCanvas
  const layout = magnifier.value
  if (!canvas || !source || !layout) return
  const dpr = props.dpr > 0 ? props.dpr : 1
  canvas.width = Math.round(layout.width * dpr)
  canvas.height = Math.round(layout.height * dpr)
  canvas.style.width = `${layout.width}px`
  canvas.style.height = `${layout.height}px`
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  // 文字放大用**最近邻**（不插值）→ 字形边缘清晰，不会糊成一团。
  ctx.imageSmoothingEnabled = false
  ctx.clearRect(0, 0, layout.width, layout.height)
  ctx.drawImage(
    source,
    layout.source.x * dpr,
    layout.source.y * dpr,
    layout.source.width * dpr,
    layout.source.height * dpr,
    0,
    0,
    layout.width,
    layout.height,
  )
}

watch(
  () => [props.pointer, props.selection, magnifier.value],
  () => {
    drawMagnifier()
  },
  { flush: 'post' },
)

/** 把手按下 → 交给父组件（它才知道格坐标）。 */
function onHandleDown(which, event) {
  event.preventDefault()
  event.stopPropagation()
  emit('handle-drag', { which, clientX: event.clientX, clientY: event.clientY })
}
</script>

<template>
  <!--
    把手：只在**触摸**产生的选区上显示（桌面端用鼠标拖选，不需要把手；
    而且把手会挡住鼠标事件 → 影响拖选）。
  -->
  <template v-if="anchors">
    <div
      class="pointer-events-auto absolute z-20 h-6 w-1.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-[var(--pymud-ui-accent,#4f9cf9)] shadow"
      :style="{ left: `${anchors.start.x}px`, top: `${anchors.start.y}px` }"
      data-test="selection-handle-start"
      @pointerdown="onHandleDown('start', $event)"
    ></div>
    <div
      class="pointer-events-auto absolute z-20 h-6 w-1.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-[var(--pymud-ui-accent,#4f9cf9)] shadow"
      :style="{ left: `${anchors.end.x}px`, top: `${anchors.end.y}px` }"
      data-test="selection-handle-end"
      @pointerdown="onHandleDown('end', $event)"
    ></div>
  </template>

  <!-- 放大镜：拖动时贴在指针上方 -->
  <canvas
    v-if="magnifier"
    ref="magnifierEl"
    class="pointer-events-none absolute z-30 border border-[var(--pymud-ui-border,#666)] bg-black"
    :style="{ left: `${magnifier.x}px`, top: `${magnifier.y}px` }"
    data-test="selection-magnifier"
  ></canvas>
</template>
