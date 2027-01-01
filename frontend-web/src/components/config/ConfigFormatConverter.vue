<script setup>
// 配置文件格式转换入口：仅提供 YAML（pymud.yaml）与 JSON（pymud.cfg）两个目标。
//
// 组件只负责选择目标格式并向上抛 convert 事件；确认框、请求与提示由配置页处理。
import { computed, ref, watch } from 'vue'
import { defaultTargetFormat, formatTargets, isCurrentTarget } from './configFormat.js'

const props = defineProps({
  meta: { type: Object, default: () => ({}) },
})
const emit = defineEmits(['convert'])

const targets = computed(() => formatTargets(props.meta))
const target = ref(defaultTargetFormat(props.meta))
const alreadyTarget = computed(() => isCurrentTarget(props.meta, target.value))

// 当前格式 / 文件变化后，默认重新选到「另一种格式」
watch(
  () => [props.meta?.write_format, props.meta?.write_path],
  () => {
    target.value = defaultTargetFormat(props.meta)
  },
)

function submit() {
  if (alreadyTarget.value) return
  emit('convert', target.value)
}
</script>

<template>
  <div class="config-format-converter" data-testid="config-format-converter">
    <span class="config-format-converter__label">格式转换</span>
    <el-select
      v-model="target"
      size="small"
      class="config-format-converter__select"
      data-testid="config-format-target"
    >
      <el-option
        v-for="item in targets"
        :key="item.format"
        :label="`${item.label}（${item.filename}）`"
        :value="item.format"
      />
    </el-select>
    <el-button
      size="small"
      :disabled="alreadyTarget"
      data-testid="config-format-convert"
      @click="submit"
    >
      转换
    </el-button>
    <span v-if="alreadyTarget" class="config-format-converter__hint">当前已是该格式</span>
  </div>
</template>

<style scoped>
.config-format-converter {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: var(--pymud-ui-dim);
}
.config-format-converter__select {
  width: 176px;
}
.config-format-converter__hint {
  color: var(--pymud-ui-dim-2);
}
</style>
