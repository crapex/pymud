<script setup>
// 登录对话框：菜单「服务 → 登录」打开。
// 手写 overlay（与 MenuBar 的手写下拉同款），不依赖 el-dialog 的 teleport，
// happy-dom 下可直接断言。
// 成功后 access 只进内存、refresh 进 localStorage——见 stores/auth.js。
// 远程地址 host 为空 = 本地后端；登录 POST 打到新地址，但仅登录成功才落盘。
import { ref, watch } from 'vue'
import { ElMessageBox } from 'element-plus'
import { useAuthStore } from '../stores/auth.js'
import { useSessionStore } from '../stores/session.js'
import { useMudSocket } from '../composables/useMudSocket.js'
import {
  readBackend,
  normalizeBackend,
  stageBackend,
  commitBackend,
  revertBackend,
  sameBackend,
} from '../api/backend.js'

const props = defineProps({ modelValue: { type: Boolean, default: false } })
const emit = defineEmits(['update:modelValue', 'success'])

const auth = useAuthStore()
const sessionStore = useSessionStore()
const { connect, disconnect } = useMudSocket()
const saved = readBackend()
const host = ref(saved.host)
const port = ref(saved.port)
const https = ref(saved.https)
const username = ref('')
const password = ref('')
const error = ref('')
const loading = ref(false)

function close() {
  emit('update:modelValue', false)
}

async function submit() {
  error.value = ''
  if (!username.value.trim()) {
    error.value = '请输入用户名和密码'
    return
  }
  const backend = normalizeBackend({ host: host.value, port: port.value, https: https.value })
  const switched = !!(auth.access || auth.refresh) && !sameBackend(backend, readBackend())
  if (switched) {
    try {
      await ElMessageBox.confirm(
        '将切换到新的后端地址：当前连接会断开，订阅会话与缓冲会被清空。',
        '切换后端',
        { confirmButtonText: '切换', cancelButtonText: '取消' }
      )
    } catch {
      return // 取消：什么都不改
    }
  }

  loading.value = true
  stageBackend(backend) // 登录 POST 本身要打到新地址
  try {
    await auth.login(username.value.trim(), password.value)
    commitBackend(backend) // 登录成功才落盘
    if (switched) {
      disconnect()
      sessionStore.resetSessions()
      // 选 (b)：显式重连。auth.access 的 watch 可能先建连，connect() 同 token 会复用，
      // 这里后写覆盖，保证最终只有一条 socket 且不会停在 closed。
      connect()
    }
    password.value = ''
    emit('success', { switched })
    emit('update:modelValue', false)
  } catch (e) {
    revertBackend()
    error.value = (e && e.message) || '登录失败，请重试'
  } finally {
    loading.value = false
  }
}

// 重新打开时清掉残留错误并回填已存地址（值不清，方便连续重试）
watch(
  () => props.modelValue,
  (open) => {
    if (open) {
      error.value = ''
      const stored = readBackend()
      host.value = stored.host
      port.value = stored.port
      https.value = stored.https
    }
  }
)
</script>

<template>
  <div
    v-if="modelValue"
    data-testid="login-overlay"
    class="fixed inset-0 z-50 flex items-center justify-center bg-black/60"
    @click.self="close"
  >
    <form
      data-testid="login-form"
      class="w-96 border border-[#3c3c3c] bg-[#252526] p-4 shadow-lg"
      @submit.prevent="submit"
    >
      <div class="mb-3 text-[13px] text-[#c5c5c5]">登录 pymud</div>

      <div class="mb-3 flex items-center gap-2">
        <label class="shrink-0 text-[12px] text-[#858585]" for="pymud-backend-host">远程地址</label>
        <input
          id="pymud-backend-host"
          v-model="host"
          data-testid="login-backend-host"
          type="text"
          placeholder="留空 = 本地后端"
          class="min-w-0 flex-1 border border-[#3c3c3c] bg-[#1e1e1e] px-2 py-1 text-[13px] text-[#d4d4d4] focus:border-[#007acc] focus:outline-none"
        />
        <label class="sr-only" for="pymud-backend-port">端口</label>
        <input
          id="pymud-backend-port"
          v-model="port"
          data-testid="login-backend-port"
          type="text"
          inputmode="numeric"
          class="w-16 border border-[#3c3c3c] bg-[#1e1e1e] px-2 py-1 text-[13px] text-[#d4d4d4] focus:border-[#007acc] focus:outline-none"
        />
        <input
          id="pymud-backend-https"
          v-model="https"
          data-testid="login-backend-https"
          type="checkbox"
          class="h-4 w-4 accent-[#007acc]"
        />
        <label class="text-[12px] text-[#858585]" for="pymud-backend-https">https</label>
      </div>

      <label class="mb-1 block text-[12px] text-[#858585]" for="pymud-username">用户名</label>
      <input
        id="pymud-username"
        v-model="username"
        data-testid="login-username"
        type="text"
        autocomplete="username"
        class="mb-3 w-full border border-[#3c3c3c] bg-[#1e1e1e] px-2 py-1 text-[13px] text-[#d4d4d4] focus:border-[#007acc] focus:outline-none"
      />

      <label class="mb-1 block text-[12px] text-[#858585]" for="pymud-password">密码</label>
      <input
        id="pymud-password"
        v-model="password"
        data-testid="login-password"
        type="password"
        autocomplete="current-password"
        class="mb-3 w-full border border-[#3c3c3c] bg-[#1e1e1e] px-2 py-1 text-[13px] text-[#d4d4d4] focus:border-[#007acc] focus:outline-none"
      />

      <p v-if="error" data-testid="login-error" class="mb-3 text-[12px] text-[#f14c4c]">
        {{ error }}
      </p>

      <div class="flex justify-end gap-2">
        <button
          type="button"
          data-testid="login-cancel"
          class="border border-[#3c3c3c] px-3 py-1 text-[13px] text-[#d4d4d4] hover:bg-[#37373d]"
          @click="close"
        >
          取消
        </button>
        <button
          type="submit"
          :disabled="loading"
          class="bg-[#0e639c] px-3 py-1 text-[13px] text-white hover:bg-[#1177bb] disabled:opacity-50"
        >
          {{ loading ? '登录中…' : '登录' }}
        </button>
      </div>
    </form>
  </div>
</template>
