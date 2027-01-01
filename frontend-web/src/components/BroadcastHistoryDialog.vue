<script setup>
// 广播历史弹窗：从 app.db 分页读取指定面板的历史消息（不受内存 15 分钟 TTL 限制）。
import { ref, watch } from 'vue'
import {
  fetchBroadcastFacets,
  fetchBroadcastHistory,
} from '../api/broadcasts.js'
import { imageList, renderAppMessage } from '../utils/appMessage.js'
import AppMessageImages from './AppMessageImages.vue'
import SessionFilterMenu from './SessionFilterMenu.vue'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  panel: { type: String, default: '' },
})
const emit = defineEmits(['update:modelValue', 'session-picked', 'image-open'])

const items = ref([])
const loading = ref(false)
const hasMore = ref(false)
const nextBeforeId = ref(null)
const error = ref('')
const sessionFilter = ref('')
const facets = ref({ sessions: [], panels: [] })

async function loadFacets(panel) {
  const data = await fetchBroadcastFacets(panel ? { panel } : {})
  facets.value = {
    sessions: Array.isArray(data?.sessions) ? data.sessions : [],
    panels: Array.isArray(data?.panels) ? data.panels : [],
  }
}

function resetAndLoad() {
  nextBeforeId.value = null
  hasMore.value = false
  items.value = []
  return load(true)
}

async function load(reset) {
  if (loading.value) return
  loading.value = true
  error.value = ''
  try {
    const params = { panel: props.panel, limit: 100 }
    if (sessionFilter.value) params.session = sessionFilter.value
    if (!reset && nextBeforeId.value !== null) params.before_id = nextBeforeId.value
    const data = await fetchBroadcastHistory(params)
    if (!data) {
      error.value = '加载广播历史失败'
      return
    }
    const list = Array.isArray(data.items) ? data.items : []
    items.value = reset ? list : [...items.value, ...list]
    hasMore.value = Boolean(data.has_more)
    nextBeforeId.value = data.next_before_id ?? null
  } finally {
    loading.value = false
  }
}

watch(
  () => [props.modelValue, props.panel],
  ([open]) => {
    if (open) {
      sessionFilter.value = ''
      items.value = []
      nextBeforeId.value = null
      hasMore.value = false
      load(true)
      loadFacets(props.panel)
    }
  },
  { immediate: true },
)

function onSessionFilter(value) {
  sessionFilter.value = value || ''
  resetAndLoad()
}

function close() {
  emit('update:modelValue', false)
}

function onMessageClick(event, message) {
  const target = event?.target
  if (!target) return
  const imageGroup = typeof target.closest === 'function'
    ? target.closest('[data-testid="app-message-image-group"]')
    : null
  if (imageGroup) {
    if (target.tagName === 'IMG') {
      const src = target.getAttribute('src') || ''
      if (src) emit('image-open', { src, alt: target.getAttribute('alt') || '' })
    }
    return
  }
  const selection = typeof window !== 'undefined' && typeof window.getSelection === 'function'
    ? window.getSelection()
    : null
  if (selection && String(selection).trim()) return
  const sessionId = typeof message?.session === 'string' ? message.session.trim() : ''
  if (sessionId) emit('session-picked', sessionId)
}
</script>

<template>
  <el-dialog
    :model-value="modelValue"
    :title="panel ? `广播历史 · ${panel}` : '广播历史'"
    width="640px"
    @update:model-value="value => emit('update:modelValue', value)"
  >
    <div class="mb-2 flex items-center gap-2">
      <span class="pymud-ui-text-sm text-[var(--pymud-ui-dim)]">会话</span>
      <SessionFilterMenu
        :model-value="sessionFilter"
        :sessions="facets.sessions"
        test-id="broadcast-history-session-filter"
        title="按会话筛选历史"
        align="left"
        @update:model-value="onSessionFilter"
      />
    </div>
    <div data-testid="broadcast-history-body" class="max-h-[60vh] overflow-y-auto">
      <div
        v-for="message in items"
        :key="message.id"
        class="mb-1 break-words"
        :class="message?.session ? 'cursor-pointer' : ''"
        data-testid="broadcast-history-item"
        @click="onMessageClick($event, message)"
      >
        <div v-html="renderAppMessage(message)" />
        <AppMessageImages :images="imageList(message?.img)" />
      </div>
      <p v-if="!loading && !items.length" class="text-[var(--pymud-ui-dim)]" data-testid="broadcast-history-empty">
        {{ error || '（暂无历史消息）' }}
      </p>
    </div>
    <template #footer>
      <el-button v-if="hasMore" :loading="loading" data-testid="broadcast-history-more" @click="load(false)">
        加载更早
      </el-button>
      <el-button data-testid="broadcast-history-close" @click="close">关闭</el-button>
    </template>
  </el-dialog>
</template>
