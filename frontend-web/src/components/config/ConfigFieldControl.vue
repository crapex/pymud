<script setup>
// 按类型选控件的**通用**输入组件：bool / int / float / enum / 联合类型 / 文本。
//
// 值本身由父组件持有——本组件只负责「显示什么控件」和「把用户输入抛回去」。
//
// ⚠ 文本类控件必须走**本地草稿**：`:model-value` 直接绑服务端值时，
// Vue 每次重渲染都会把 DOM 里的输入内容**回滚**成服务端值（打字打不进去）。
// 所以文本框用 v-model 绑本地草稿、失焦（change）时才提交；开关 / 数字 /
// 下拉是「点一下就定值」的控件，直接提交即可。
import { computed, ref, watch } from 'vue'

const props = defineProps({
  // 字段描述（后端给的 fields / item_fields 之一）
  field: { type: Object, required: true },
  modelValue: { type: [String, Number, Boolean, Array], default: '' },
  size: { type: String, default: '' },
  placeholder: { type: String, default: '' },
  inputId: { type: String, default: '' },
  disabled: { type: Boolean, default: false },
})
const emit = defineEmits(['update:modelValue'])

// 本地草稿：用户正在编辑的内容
const draft = ref(props.modelValue)
watch(() => props.modelValue, (value) => { draft.value = value })

const isSecret = computed(() => !!props.field.secret)
const isUnion = computed(() => props.field.type === 'union')
const options = computed(() => props.field.options || [])

// 开关 / 数字 / 下拉：点一下就定值，直接提交
function commitNow(value) {
  draft.value = value
  emit('update:modelValue', value)
}

// 文本：失焦（或回车）才提交
function commitOnBlur(value) {
  emit('update:modelValue', value)
}
</script>

<template>
  <el-switch
    v-if="field.type === 'bool'"
    :model-value="draft"
    :disabled="disabled"
    @update:model-value="(v) => commitNow(v)"
  />
  <el-input-number
    v-else-if="field.type === 'int' || field.type === 'float'"
    :model-value="draft"
    :size="size || undefined"
    :disabled="disabled"
    controls-position="right"
    @update:model-value="(v) => commitNow(v)"
  />
  <el-select
    v-else-if="field.type === 'enum'"
    :model-value="draft"
    :size="size || undefined"
    :disabled="disabled"
    @update:model-value="(v) => commitNow(v)"
  >
    <el-option v-for="opt in options" :key="String(opt)" :label="String(opt)" :value="opt" />
  </el-select>
  <el-input
    v-else-if="isUnion"
    v-model="draft"
    type="textarea"
    :rows="2"
    :id="inputId || undefined"
    :size="size || undefined"
    :disabled="disabled"
    :placeholder="placeholder || (field.optional ? '留空表示不设置；多行表示多个脚本' : '')"
    @change="(v) => commitOnBlur(v)"
  />
  <el-input
    v-else
    v-model="draft"
    :id="inputId || undefined"
    :size="size || undefined"
    :disabled="disabled"
    :type="isSecret ? 'password' : 'text'"
    :show-password="isSecret"
    :placeholder="placeholder || (isSecret ? '留空则不修改（不回显）' : '')"
    clearable
    @change="(v) => commitOnBlur(v)"
  />
</template>
