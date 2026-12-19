<script setup>
// 分页条：首页 / 上一页 / 跳页 / 下一页 / 末页 + 每页条数。
import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { tableLabels } from './labels.js'

const props = defineProps({
  page: { type: Number, default: 1 },
  pageSize: { type: Number, default: 100 },
  total: { type: Number, default: 0 },
  pageSizes: { type: Array, default: () => [100, 200, 500, 1000] },
  locale: { type: String, default: 'zh' },
})
const emit = defineEmits(['update:page', 'update:page-size'])

const labels = computed(() => tableLabels(props.locale))
const pageCount = computed(() => Math.max(1, Math.ceil(props.total / Math.max(1, props.pageSize))))
const jump = ref('')

function go(target) {
  const page = Math.min(Math.max(1, target), pageCount.value)
  if (page !== props.page) emit('update:page', page)
}

function submitJump() {
  const page = Number(jump.value)
  if (!Number.isInteger(page) || page < 1 || page > pageCount.value) {
    ElMessage.warning(labels.value.invalidPage)
    return
  }
  jump.value = ''
  go(page)
}

function changeSize(event) {
  emit('update:page-size', Number(event.target.value))
}
</script>

<template>
  <div class="flex flex-wrap items-center gap-2 border-t border-[var(--pymud-ui-border)] bg-[var(--pymud-ui-surface)] px-3 py-1 text-xs text-[var(--pymud-ui-dim-2)]">
    <button class="rounded border border-[var(--pymud-ui-border)] px-2 py-0.5 hover:bg-[var(--pymud-ui-surface-2)] disabled:opacity-40" :disabled="page <= 1" @click="go(1)">{{ labels.pageFirst }}</button>
    <button class="rounded border border-[var(--pymud-ui-border)] px-2 py-0.5 hover:bg-[var(--pymud-ui-surface-2)] disabled:opacity-40" :disabled="page <= 1" @click="go(page - 1)">{{ labels.pagePrev }}</button>
    <span class="text-[var(--pymud-ui-fg)]">{{ labels.pageSummary(page, pageCount) }}</span>
    <span class="text-[var(--pymud-ui-dim-2)]">{{ labels.totalRows(total) }}</span>
    <input
      v-model="jump"
      data-jump-input
      class="w-16 rounded border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-1 py-0.5 text-[var(--pymud-ui-fg)] outline-none focus:border-[var(--pymud-ui-accent)]"
      :placeholder="labels.jumpPlaceholder"
      @keyup.enter="submitJump"
    />
    <button data-jump-button class="rounded border border-[var(--pymud-ui-border)] px-2 py-0.5 hover:bg-[var(--pymud-ui-surface-2)]" @click="submitJump">{{ labels.jump }}</button>
    <span class="flex-1"></span>
    <label class="flex items-center gap-1">
      <span>{{ labels.pageSize }}</span>
      <select data-page-size class="rounded border border-[var(--pymud-ui-border)] bg-[var(--pymud-window-bg)] px-1 py-0.5 text-[var(--pymud-ui-fg)] outline-none" :value="pageSize" @change="changeSize">
        <option v-for="size in pageSizes" :key="size" :value="size">{{ size }}</option>
      </select>
    </label>
    <button class="rounded border border-[var(--pymud-ui-border)] px-2 py-0.5 hover:bg-[var(--pymud-ui-surface-2)] disabled:opacity-40" :disabled="page >= pageCount" @click="go(page + 1)">{{ labels.pageNext }}</button>
    <button class="rounded border border-[var(--pymud-ui-border)] px-2 py-0.5 hover:bg-[var(--pymud-ui-surface-2)] disabled:opacity-40" :disabled="page >= pageCount" @click="go(pageCount)">{{ labels.pageLast }}</button>
  </div>
</template>
