<script setup>
// 页内原尺寸图片预览弹窗：点击遮罩 / 关闭按钮 / Esc 关闭。
// 图片按自然尺寸展示（max-width/max-height: none），超出视口时在内容区滚动查看。
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue'

const props = defineProps({
  src: { type: String, required: true },
  alt: { type: String, default: '' },
})
const emit = defineEmits(['close'])

const overlayEl = ref(null)
const closeBtn = ref(null)
let previousOverflow = ''
let previousFocus = null

function onKeydown(event) {
  if (event.key !== 'Escape') return
  event.preventDefault()
  event.stopPropagation()
  emit('close')
}

onMounted(async () => {
  if (typeof document !== 'undefined') {
    previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    previousFocus = document.activeElement
  }
  window.addEventListener('keydown', onKeydown)
  await nextTick()
  closeBtn.value?.focus?.()
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown)
  if (typeof document !== 'undefined') {
    document.body.style.overflow = previousOverflow
  }
  if (previousFocus && typeof previousFocus.focus === 'function') {
    previousFocus.focus()
  }
})
</script>

<template>
  <div
    ref="overlayEl"
    class="fixed inset-0 z-[1000] flex items-center justify-center bg-black/70 p-4"
    role="dialog"
    aria-modal="true"
    aria-label="图片预览"
    data-testid="image-preview-overlay"
    @click="emit('close')"
  >
    <div
      class="relative flex max-h-full max-w-full items-center justify-center"
      data-testid="image-preview-frame"
      @click.stop
    >
      <button
        ref="closeBtn"
        type="button"
        class="absolute right-2 top-2 z-10 flex h-8 w-8 items-center justify-center rounded-sm border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] text-[var(--pymud-ui-fg)] shadow-lg hover:bg-[var(--pymud-window-hover)]"
        title="关闭"
        aria-label="关闭图片预览"
        data-testid="image-preview-close"
        @click="emit('close')"
      >✕</button>
      <div
        class="max-h-[calc(100vh-2rem)] max-w-[calc(100vw-2rem)] overflow-auto"
        data-testid="image-preview-scroll"
      >
        <img
          :src="props.src"
          :alt="props.alt"
          class="block max-h-none max-w-none select-none"
          data-testid="image-preview-img"
        />
      </div>
    </div>
  </div>
</template>
