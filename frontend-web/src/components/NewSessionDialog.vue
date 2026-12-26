<script setup>
// 「创建新会话…」弹窗：世界菜单第二项打开。
//
// 用标准 element-plus（el-dialog / el-form / el-select / el-input-number）——
// 项目已全量引入 element-plus 且已加载暗色主题变量，新增组件零打包成本；
// 焦点管理、ESC 关闭、滚动锁定、表单校验都交给库，不自己手写 overlay。
//
// 表单字段严格对齐后端 SessionCreateByInputModel：
//   name / host / port / encoding / encoding_error
//   + 地址三项 address_index / local_addr / proxy（后两者用下拉，数据与世界菜单三级同源）
//
// 顶部下拉是「预设服务器」（Settings.preset_servers）：选中即把主机端口编码回填进表单，
// **并统一改写会话名称**（2026-12-12 用户裁定：要么都不改，要么都改 —— 选了预设就以预设名为准）。
import { computed, reactive, ref, watch } from 'vue'
import { createSessionByInput } from '../api/sessions.js'

// Python 常用编码（codecs）：编码下拉的可选项，也允许手填其它编码名。
const commonEncodings = [
  'utf-8', 'utf8', 'gbk', 'gb2312', 'gb18030', 'big5', 'big5hkscs', 'latin-1',
  'shift_jis', 'euc-jp', 'euc-kr', 'koi8-r', 'cp1252', 'ascii',
]

// Python 的编码错误处理方式（codecs 的标准 error handler 集合）：固定下拉，不可自填。
const encodingErrorModes = [
  'strict', 'ignore', 'replace', 'xmlcharrefreplace',
  'backslashreplace', 'namereplace', 'surrogateescape',
]

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  // 本地地址列表（字符串）与代理服务器列表（{name, url}）——与世界菜单三级同源
  ipList: { type: Array, default: () => [] },
  proxyList: { type: Array, default: () => [] },
  // 预设服务器：[{name, host, port, encoding, encoding_errors}]
  presetServers: { type: Array, default: () => [] },
})
const emit = defineEmits(['update:modelValue', 'created'])

const formRef = ref(null)
const submitting = ref(false)
const error = ref('')

const form = reactive({
  preset: '',
  name: '',
  host: '',
  port: 5555,
  encoding: 'utf8',
  encoding_error: 'ignore',
  local_addr: '',
  proxy: '',
})

const rules = {
  name: [{ required: true, message: '请输入会话名称', trigger: 'blur' }],
  host: [{ required: true, message: '请输入服务器地址', trigger: 'blur' }],
  port: [
    { required: true, message: '请输入服务器端口', trigger: 'blur' },
    {
      type: 'number',
      min: 1,
      max: 65535,
      message: '端口需在 1–65535 之间',
      trigger: 'blur',
    },
  ],
}

// 代理下拉的选项：显示名用键（proxies 的键），值是实际代理地址
const proxyOptions = computed(() =>
  props.proxyList.map((p) => ({ label: p.name, value: p.url }))
)

// 所选本地地址在列表中的下标 —— 后端 address_index 用它（-1 = 未指定）
const addressIndex = computed(() => {
  if (!form.local_addr) return -1
  const index = props.ipList.indexOf(form.local_addr)
  return index
})

// 选了预设 → 回填主机端口编码，并**统一改写**会话名称
function onPresetChange(name) {
  const preset = props.presetServers.find((s) => s.name === name)
  if (!preset) return
  form.host = preset.host
  form.port = preset.port
  form.encoding = preset.encoding
  form.encoding_error = preset.encoding_errors
  // 会话名跟着预设走：选了哪个预设，名字就是哪个（用户可在选完后再改）
  form.name = preset.name
}

// 监听预设值而不是挂 @change：v-model 的值变了就回填，
// 不管它是用户在下拉里选的，还是别处程序化改的。
watch(
  () => form.preset,
  (name) => {
    if (name) onPresetChange(name)
  }
)

// 本地地址与代理互斥（后端也拦一道）：选一个就把另一个清掉
watch(
  () => form.local_addr,
  (value) => {
    if (value) form.proxy = ''
  }
)
watch(
  () => form.proxy,
  (value) => {
    if (value) form.local_addr = ''
  }
)

function close() {
  emit('update:modelValue', false)
}

function reset() {
  form.preset = ''
  form.name = ''
  form.host = ''
  form.port = 5555
  form.encoding = 'utf8'
  form.encoding_error = 'ignore'
  form.local_addr = ''
  form.proxy = ''
  error.value = ''
}

// 每次打开都回到干净状态：上一次的残留（半填的表单）不该带进来
watch(
  () => props.modelValue,
  (open) => {
    if (open) reset()
  }
)

async function submit() {
  if (submitting.value) return
  error.value = ''
  // 表单还没挂上（对话框刚开、el-form 尚未渲染）时不提交
  if (!formRef.value) return
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return

  submitting.value = true
  try {
    const created = await createSessionByInput({
      name: form.name.trim(),
      host: form.host.trim(),
      port: Number(form.port),
      encoding: form.encoding.trim() || 'utf8',
      encoding_error: form.encoding_error.trim() || 'ignore',
      address_index: addressIndex.value,
      local_addr: form.local_addr || null,
      proxy: form.proxy || null,
    })
    emit('created', created || { name: form.name.trim() })
    emit('update:modelValue', false)
  } catch (e) {
    error.value = (e && e.message) || '创建会话失败，请重试'
  } finally {
    submitting.value = false
  }
}

const visible = computed({
  get: () => props.modelValue,
  set: (value) => emit('update:modelValue', value),
})
</script>

<template>
  <el-dialog
    v-model="visible"
    title="创建新会话"
    width="560px"
    :close-on-click-modal="false"
    data-testid="new-session-dialog"
  >
    <el-form
      ref="formRef"
      :model="form"
      :rules="rules"
      label-width="90px"
      label-position="right"
      @submit.prevent="submit"
    >
      <!--
        表单对齐规则（2026-12-12 用户裁定）：
        · 标签文字一律右对齐，输入框从「标签宽度」处开始 —— 记这个左边缘为 L；
        · 一行两列时：左列输入框左边缘 = L，右列输入框右边缘 = 表单右边缘（记为 R）。
        落实办法：
        ① 全表单统一 label-width（各行标签宽度一致，输入框起点才不会参差）；
        ② 两列行不用 el-row 的 gutter —— gutter 会给列加左右内边距，
           右列右边缘会比表单窄 gutter/2，右边缘就对不齐 R；
        ③ 输入框一律 w-full 撑满内容区，不设 max-width（限宽会让右边缘缩进）。
      -->
      <el-form-item label="预设服务器">
        <el-select
          v-model="form.preset"
          placeholder="不选则手动填写"
          clearable
          class="w-full"
          data-testid="new-session-preset"
        >
          <el-option
            v-for="preset in presetServers"
            :key="preset.name"
            :label="preset.name"
            :value="preset.name"
          />
        </el-select>
      </el-form-item>

      <el-form-item label="会话名称" prop="name">
        <el-input
          v-model="form.name"
          data-testid="new-session-name"
          placeholder="例：newstart"
        />
      </el-form-item>

      <!--
        服务器 + 端口：同一行。端口列窄一些（跨度 9/24），
        输入框仍撑满本列，右边缘与单列输入框齐平，5 位数字（65535）放得下。
      -->
      <el-row :gutter="0" data-testid="new-session-row-server">
        <el-col :span="15">
          <el-form-item label="服务器" prop="host">
            <el-input
              v-model="form.host"
              data-testid="new-session-host"
              placeholder="域名或 IP"
            />
          </el-form-item>
        </el-col>
        <el-col :span="9">
          <el-form-item label="端口" prop="port">
            <el-input-number
              v-model="form.port"
              :min="1"
              :max="65535"
              controls-position="right"
              class="w-full"
              data-testid="new-session-port"
            />
          </el-form-item>
        </el-col>
      </el-row>

      <!-- 编码（可填入值的下拉）+ 编码错误（固定值下拉）：同一行 -->
      <el-row :gutter="0" data-testid="new-session-row-encoding">
        <el-col :span="12">
          <el-form-item label="编码">
            <el-select
              v-model="form.encoding"
              filterable
              allow-create
              default-first-option
              :reserve-keyword="false"
              placeholder="utf-8"
              class="w-full"
              data-testid="new-session-encoding"
            >
              <el-option
                v-for="enc in commonEncodings"
                :key="enc"
                :label="enc"
                :value="enc"
              />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item label="编码错误">
            <el-select
              v-model="form.encoding_error"
              placeholder="ignore"
              class="w-full"
              data-testid="new-session-encoding-error"
            >
              <el-option
                v-for="err in encodingErrorModes"
                :key="err"
                :label="err"
                :value="err"
              />
            </el-select>
          </el-form-item>
        </el-col>
      </el-row>

      <!-- 本地地址 + 代理：同一行（两者互斥，见下面的 watch） -->
      <el-row :gutter="0" data-testid="new-session-row-network">
        <el-col :span="12">
          <el-form-item label="本地地址">
            <el-select
              v-model="form.local_addr"
              placeholder="自动（不指定）"
              clearable
              class="w-full"
              data-testid="new-session-local-addr"
            >
              <el-option v-for="ip in ipList" :key="ip" :label="ip" :value="ip" />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item label="代理">
            <el-select
              v-model="form.proxy"
              placeholder="不使用代理"
              clearable
              class="w-full"
              data-testid="new-session-proxy"
            >
              <el-option
                v-for="option in proxyOptions"
                :key="option.value"
                :label="option.label"
                :value="option.value"
              />
            </el-select>
          </el-form-item>
        </el-col>
      </el-row>
    </el-form>

    <p v-if="error" class="mt-2 pymud-ui-text-sm text-[var(--pymud-ui-danger)]" data-testid="new-session-error">
      {{ error }}
    </p>

    <template #footer>
      <div class="flex justify-end gap-2">
        <button
          type="button"
          data-testid="new-session-cancel"
          class="border border-[var(--pymud-ui-border)] px-3 py-1 pymud-ui-text text-[var(--pymud-ui-fg)] hover:bg-[var(--pymud-ui-surface-2)]"
          @click="close"
        >
          取消
        </button>
        <button
          type="button"
          data-testid="new-session-submit"
          :disabled="submitting"
          class="bg-[var(--pymud-ui-accent-2)] px-3 py-1 pymud-ui-text text-white hover:bg-[var(--pymud-ui-accent)] disabled:opacity-50"
          @click="submit"
        >
          {{ submitting ? '创建中…' : '创建' }}
        </button>
      </div>
    </template>
  </el-dialog>
</template>
