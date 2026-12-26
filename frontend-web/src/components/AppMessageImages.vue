<script setup>
// 右侧面板消息里的图片区：多图时按首张成功加载图片的高宽比决定方向。
//   · 高/宽 >= 2:1 → 横向并排（单行不换行，每张最大宽度均分可用宽度）；
//   · 其余（含单图）→ 纵向堆叠，不加 max-height，只限制宽度不超过面板。
// 首张加载完成前先隐藏，避免先纵向显示再跳成横向。
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { imageMaxWidthCss, resolveImageLayout } from '../utils/appMessage.js'

const props = defineProps({
  images: { type: Array, default: () => [] },
})

// pending = 等待首张成功加载的图片测尺寸；row / column = 已决定
const layout = ref('pending')
const imgEls = new Map()
const handled = new Set()
let failedCount = 0

const rowMaxWidth = computed(() => imageMaxWidthCss(props.images.length))

function setImageEl(index, el) {
  if (el) imgEls.set(index, el)
  else imgEls.delete(index)
}

function decideFromSize(naturalWidth, naturalHeight) {
  if (layout.value !== 'pending') return
  if (!(Number(naturalWidth) > 0) || !(Number(naturalHeight) > 0)) return
  layout.value = resolveImageLayout(props.images.length, naturalWidth, naturalHeight)
}

function onLoad(event, index) {
  if (handled.has(index)) return
  handled.add(index)
  const el = event?.target
  decideFromSize(el?.naturalWidth, el?.naturalHeight)
}

function onError(index) {
  if (handled.has(index)) return
  handled.add(index)
  failedCount += 1
  if (layout.value === 'pending' && failedCount >= props.images.length) {
    layout.value = 'column'
  }
}

// 缓存命中 / 同步完成时 load 事件可能已经错过：挂载后补查 complete。
function settleCompleted() {
  for (const [index, el] of imgEls) {
    if (!el || !el.complete || handled.has(index)) continue
    if (el.naturalWidth > 0 && el.naturalHeight > 0) {
      handled.add(index)
      decideFromSize(el.naturalWidth, el.naturalHeight)
    } else {
      onError(index)
    }
  }
}

function reset() {
  layout.value = 'pending'
  imgEls.clear()
  handled.clear()
  failedCount = 0
}

onMounted(async () => {
  await nextTick()
  settleCompleted()
})

watch(
  () => props.images,
  async () => {
    reset()
    await nextTick()
    settleCompleted()
  },
)
</script>

<template>
  <div v-if="images.length" class="mt-2" data-testid="app-message-images">
    <div
      v-show="layout !== 'pending'"
      :class="layout === 'row'
        ? 'flex flex-nowrap items-start gap-1'
        : 'flex flex-col items-start gap-2'"
      data-testid="app-message-image-group"
    >
      <img
        v-for="(url, index) in images"
        :key="index"
        :ref="el => setImageEl(index, el)"
        :src="url"
        alt=""
        class="block h-auto max-w-full cursor-pointer"
        :class="layout === 'row' ? 'min-w-0' : ''"
        :style="layout === 'row' ? { maxWidth: rowMaxWidth } : undefined"
        data-testid="app-message-image"
        @load="onLoad($event, index)"
        @error="onError(index)"
      />
    </div>
  </div>
</template>
