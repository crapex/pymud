<script setup>
// 单色选择：色块触发（显示当前色）+ hex 输入框；点击色块弹出取色器，选色后自动关闭。
import { computed, ref, watch } from 'vue'

const props = defineProps({
  modelValue: { type: String, default: '' },
  disabled: { type: Boolean, default: false },
  testId: { type: String, default: '' },
})
const emit = defineEmits(['update:modelValue'])

const open = ref(false)
const draft = ref(props.modelValue || '')
watch(() => props.modelValue, (v) => { draft.value = v || '' })

const hex = computed(() => {
  const v = typeof draft.value === 'string' ? draft.value.trim() : ''
  return /^#[0-9a-fA-F]{6}$/.test(v) ? v : '#000000'
})

function commit(value) {
  const v = typeof value === 'string' ? value : ''
  draft.value = v
  emit('update:modelValue', v)
}

function onPick(value) {
  commit(value || '#000000')
  open.value = false
}

function toggle() {
  if (props.disabled) return
  open.value = !open.value
}
</script>

<template>
  <div class="cfg-color" :data-testid="testId || undefined">
    <el-popover :visible="open" placement="bottom-start" :width="280" trigger="click" :disabled="disabled" @update:visible="(v) => (open = v)">
      <template #reference>
        <button
          type="button"
          class="cfg-color__swatch"
          :style="{ background: hex }"
          :disabled="disabled"
          :title="draft || '选择颜色'"
          @click="toggle"
        ></button>
      </template>
      <el-color-picker
        :model-value="hex"
        :show-alpha="false"
        :disabled="disabled"
        @update:model-value="onPick"
      />
    </el-popover>
    <el-input
      :model-value="draft"
      size="small"
      :disabled="disabled"
      class="cfg-color__hex"
      placeholder="#rrggbb"
      @change="(v) => commit(v)"
    />
  </div>
</template>

<style scoped>
.cfg-color { display: inline-flex; align-items: center; gap: 8px; min-width: 0; }
.cfg-color__swatch {
  width: 28px;
  height: 28px;
  flex: 0 0 28px;
  border-radius: 4px;
  border: 1px solid var(--pymud-ui-border);
  cursor: pointer;
  padding: 0;
}
.cfg-color__swatch:disabled { cursor: not-allowed; opacity: 0.6; }
.cfg-color__hex { width: 120px; flex: 0 0 120px; }
</style>
