<script setup>
// 默认账号重设对话框：菜单「系统 → 修改用户名/密码」打开。
//
// 调框架 AuthProvider 的 PUT /api/v1/auth/default-account（**只对默认账号生效**）：
//   - 授权走请求体凭据（current_username + current_password），因此 store 里
//     fetchJSON 传 auth:false —— 不带 Bearer、不触发 401 自动续期/清登录态。
//   - new_username / new_password 至少填一项（留空 = 不修改该项），请求体只带
//     真正填了的那一项。
//   - 成功后框架吊销旧 refresh 并换发新双令牌，store 立刻换上新令牌。
//
// 用标准 element-plus（el-dialog / el-form / el-input / el-checkbox）：
// 校验规则交给 el-form 的 rules，焦点管理、ESC 关闭、遮罩点击关闭交给库。
// 不用 append-to-body：内容留在组件树内，测试可直接断言。
import { computed, reactive, ref, watch } from 'vue'
import { useAuthStore } from '../stores/auth.js'

const props = defineProps({ modelValue: { type: Boolean, default: false } })
const emit = defineEmits(['update:modelValue', 'success'])

const auth = useAuthStore()

// 与框架 DefaultAccountReset 的约束保持一致（客户端先拦一道，少打一次请求）
const USERNAME_MIN = 2
const USERNAME_MAX = 64
const PASSWORD_MIN = 6
const PASSWORD_MAX = 128

const form = reactive({
  currentUsername: '',
  currentPassword: '',
  newUsername: '',
  newPassword: '',
  confirmPassword: '',
})
const showPassword = ref(false)
const loading = ref(false)
const error = ref('')
const formRef = ref(null)

const visible = computed({
  get: () => props.modelValue,
  set: (value) => emit('update:modelValue', value),
})

// 校验规则：跨字段的判断（至少填一项、两次密码一致）用自定义 validator。
// 规则挂在 el-form-item 的 prop 上，错误文案由 el-form-item 渲染。
const rules = {
  currentUsername: [{ required: true, message: '请输入当前用户名', trigger: 'blur' }],
  currentPassword: [{ required: true, message: '请输入当前密码', trigger: 'blur' }],
  newUsername: [
    {
      validator: (_rule, value, callback) => {
        const name = String(value ?? '').trim()
        const pass = String(form.newPassword ?? '')
        if (!name && !pass) {
          callback(new Error('新用户名与新密码至少填写一项'))
          return
        }
        if (name && (name.length < USERNAME_MIN || name.length > USERNAME_MAX)) {
          callback(new Error(`新用户名需 ${USERNAME_MIN}–${USERNAME_MAX} 个字符`))
          return
        }
        callback()
      },
      trigger: ['blur', 'change'],
    },
  ],
  newPassword: [
    {
      validator: (_rule, value, callback) => {
        const pass = String(value ?? '')
        if (pass && (pass.length < PASSWORD_MIN || pass.length > PASSWORD_MAX)) {
          callback(new Error(`新密码需 ${PASSWORD_MIN}–${PASSWORD_MAX} 个字符`))
          return
        }
        callback()
      },
      trigger: ['blur', 'change'],
    },
  ],
  confirmPassword: [
    {
      validator: (_rule, value, callback) => {
        const pass = String(form.newPassword ?? '')
        if (pass && String(value ?? '') !== pass) {
          callback(new Error('两次输入的新密码不一致'))
          return
        }
        callback()
      },
      trigger: ['blur', 'change'],
    },
  ],
}

function close() {
  emit('update:modelValue', false)
}

function reset() {
  form.currentUsername = ''
  form.currentPassword = ''
  form.newUsername = ''
  form.newPassword = ''
  form.confirmPassword = ''
  showPassword.value = false
  loading.value = false
  error.value = ''
  // 上一次的校验红字不能带进下一次
  formRef.value?.clearValidate()
}

async function submit() {
  // 提交中再点一次不重发（按钮已禁用，这里兜住回车提交）
  if (loading.value) return
  error.value = ''
  // 表单还没挂上（对话框刚开、el-form 尚未渲染）时不提交
  if (!formRef.value) return
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return

  const body = {
    current_username: form.currentUsername.trim(),
    current_password: form.currentPassword,
  }
  const nextUser = form.newUsername.trim()
  if (nextUser) body.new_username = nextUser
  if (form.newPassword) body.new_password = form.newPassword

  loading.value = true
  try {
    const data = await auth.resetDefaultAccount(body)
    reset()
    emit('success', data)
    emit('update:modelValue', false)
  } catch (e) {
    // 文案直接用后端信封里的 message（框架已按 Accept-Language 本地化）
    error.value = (e && e.message) || '修改失败，请重试'
  } finally {
    loading.value = false
  }
}

// 每次打开都从空表单开始：凭据不该在上次关闭后还留在内存里。
watch(
  () => props.modelValue,
  (open) => {
    if (open) reset()
  },
  { immediate: true }
)
</script>

<template>
  <el-dialog
    v-model="visible"
    title="修改用户名 / 密码"
    :destroy-on-close="true"
    width="460px"
    data-testid="account-dialog"
  >
    <p class="mb-3 pymud-ui-text-xs leading-5 text-[var(--pymud-ui-dim)]">
      仅对默认账号（系统初始化时自动创建的那个账号）生效。
    </p>

    <el-form
      ref="formRef"
      :model="form"
      :rules="rules"
      label-width="92px"
      data-testid="account-form"
      @submit.prevent="submit"
    >
      <!-- 当前凭据 -->
      <el-form-item label="当前用户名" prop="currentUsername">
        <el-input
          v-model="form.currentUsername"
          data-testid="account-current-username"
          autocomplete="username"
          placeholder="默认账号当前的用户名"
        />
      </el-form-item>

      <el-form-item label="当前密码" prop="currentPassword">
        <el-input
          v-model="form.currentPassword"
          data-testid="account-current-password"
          :type="showPassword ? 'text' : 'password'"
          autocomplete="current-password"
          placeholder="默认账号当前的密码"
        />
      </el-form-item>

      <!-- 新设置 -->
      <el-form-item label="新用户名" prop="newUsername">
        <el-input
          v-model="form.newUsername"
          data-testid="account-new-username"
          autocomplete="off"
          :placeholder="`${USERNAME_MIN}–${USERNAME_MAX} 个字符（留空 = 不修改）`"
        />
      </el-form-item>

      <el-form-item label="新密码" prop="newPassword">
        <el-input
          v-model="form.newPassword"
          data-testid="account-new-password"
          :type="showPassword ? 'text' : 'password'"
          autocomplete="new-password"
          :placeholder="`至少 ${PASSWORD_MIN} 个字符（留空 = 不修改）`"
        />
      </el-form-item>

      <el-form-item label="确认新密码" prop="confirmPassword">
        <el-input
          v-model="form.confirmPassword"
          data-testid="account-confirm-password"
          :type="showPassword ? 'text' : 'password'"
          autocomplete="new-password"
          placeholder="再输入一次新密码"
        />
      </el-form-item>

      <el-form-item label="">
        <el-checkbox v-model="showPassword" data-testid="account-show-password">显示密码</el-checkbox>
      </el-form-item>
    </el-form>

    <p class="mb-3 border-l-2 border-[var(--pymud-ui-accent)] bg-[var(--pymud-window-bg)] px-2 py-1 pymud-ui-text-xs leading-5 text-[var(--pymud-ui-dim)]">
      提交后旧登录状态立即失效，系统会用新凭据自动续期，无需重新登录。
    </p>

    <p v-if="error" data-testid="account-error" class="mb-3 pymud-ui-text-sm text-[var(--pymud-ui-danger)]">
      {{ error }}
    </p>

    <template #footer>
      <div class="flex justify-end gap-2">
        <button
          type="button"
          data-testid="account-cancel"
          class="border border-[var(--pymud-ui-border)] px-3 py-1 pymud-ui-text text-[var(--pymud-ui-fg)] hover:bg-[var(--pymud-ui-surface-2)]"
          @click="close"
        >
          取消
        </button>
        <button
          type="button"
          data-testid="account-submit"
          :disabled="loading"
          class="bg-[var(--pymud-ui-accent-2)] px-3 py-1 pymud-ui-text text-white hover:bg-[var(--pymud-ui-accent)] disabled:opacity-50"
          @click="submit"
        >
          {{ loading ? '提交中…' : '提交修改' }}
        </button>
      </div>
    </template>
  </el-dialog>
</template>
