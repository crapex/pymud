<script setup>
// 登录对话框：菜单「系统 → 登录」打开。
//
// 用标准 element-plus（el-dialog / el-form / el-input / el-checkbox）——
// 焦点管理、ESC 关闭、遮罩点击关闭、表单校验都交给库，不自己手写 overlay。
// 不用 append-to-body：内容留在组件树内，测试可直接断言。
//
// 成功后 access 只进内存、refresh 进 localStorage——见 stores/auth.js。
// 远程地址 host 为空 = 本地后端；登录 POST 打到新地址，但仅登录成功才落盘。
import { computed, reactive, ref, watch } from 'vue'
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
const error = ref('')
const loading = ref(false)
const formRef = ref(null)

// el-form 的校验模型：用户名与密码
const form = reactive({ username: '', password: '' })

const rules = {
  username: [{ required: true, message: '请输入用户名', trigger: 'blur' }],
  password: [{ required: true, message: '请输入密码', trigger: 'blur' }],
}

const visible = computed({
  get: () => props.modelValue,
  set: (value) => emit('update:modelValue', value),
})

function close() {
  emit('update:modelValue', false)
}

async function submit() {
  if (loading.value) return
  error.value = ''
  // 表单还没挂上（对话框刚开、el-form 尚未渲染）时不提交
  if (!formRef.value) return
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return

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
    await auth.login(form.username.trim(), form.password)
    commitBackend(backend) // 登录成功才落盘
    if (switched) {
      disconnect()
      sessionStore.resetSessions()
      // 选 (b)：显式重连。auth.access 的 watch 可能先建连，connect() 同 token 会复用，
      // 这里后写覆盖，保证最终只有一条 socket 且不会停在 closed。
      connect()
    }
    form.password = ''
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
  <el-dialog
    v-model="visible"
    title="连接到后端"
    :destroy-on-close="true"
    width="480px"
    data-testid="login-dialog"
  >
    <div class="mb-4 flex items-center gap-2" data-testid="login-brand">
      <img
        src="/pymud-logo.svg"
        alt="PyMUD"
        class="h-9 w-9 shrink-0 select-none"
        draggable="false"
        data-testid="login-logo"
      />
      <span class="text-lg font-semibold text-[var(--pymud-ui-fg)]">PyMUD</span>
    </div>
    <el-form
      ref="formRef"
      :model="form"
      :rules="rules"
      label-width="72px"
      data-testid="login-form"
      @submit.prevent="submit"
    >
      <!-- 远程地址：host / 端口 / https 三控件同一行 -->
      <el-form-item label="远程地址">
        <div class="flex items-center gap-2" data-testid="login-backend-row">
          <el-input
            v-model="host"
            data-testid="login-backend-host"
            placeholder="留空 = 本地后端"
            class="min-w-0 flex-1"
          />
          <el-input
            v-model="port"
            data-testid="login-backend-port"
            inputmode="numeric"
            class="w-20"
          />
          <el-checkbox v-model="https" data-testid="login-backend-https">https</el-checkbox>
        </div>
      </el-form-item>

      <el-form-item label="用户名" prop="username">
        <el-input
          v-model="form.username"
          data-testid="login-username"
          autocomplete="username"
          @keyup.enter="submit"
        />
      </el-form-item>

      <el-form-item label="密码" prop="password">
        <el-input
          v-model="form.password"
          type="password"
          data-testid="login-password"
          autocomplete="current-password"
          @keyup.enter="submit"
        />
      </el-form-item>
    </el-form>

    <p v-if="error" data-testid="login-error" class="mt-2 pymud-ui-text-sm text-[var(--pymud-ui-danger)]">
      {{ error }}
    </p>

    <template #footer>
      <div class="flex justify-end gap-2">
        <button
          type="button"
          data-testid="login-cancel"
          class="border border-[var(--pymud-ui-border)] px-3 py-1 pymud-ui-text text-[var(--pymud-ui-fg)] hover:bg-[var(--pymud-ui-surface-2)]"
          @click="close"
        >
          取消
        </button>
        <button
          type="button"
          data-testid="login-submit"
          :disabled="loading"
          class="bg-[var(--pymud-ui-accent-2)] px-3 py-1 pymud-ui-text text-white hover:bg-[var(--pymud-ui-accent)] disabled:opacity-50"
          @click="submit"
        >
          {{ loading ? '登录中…' : '登录' }}
        </button>
      </div>
    </template>
  </el-dialog>
</template>
