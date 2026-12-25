<script setup>
// 16 色终端调色板（terminal.theme_custom.colors）：左列普通色、右列亮色，一一对应。
// 每格：色块（点击弹出取色器）+ hex 输入框；选色后自动关闭。
import { computed } from 'vue'
import ConfigColorPicker from './ConfigColorPicker.vue'

const props = defineProps({
  node: { type: Object, required: true },
})
const emit = defineEmits(['save'])

const entries = computed(() => props.node.children || [])
const byName = computed(() => {
  const m = new Map()
  for (const e of entries.value) m.set(e.name, e)
  return m
})

const PAIRS = [
  ['black', 'brightBlack', '黑色 / Bright Black'],
  ['red', 'brightRed', '红色 / Bright Red'],
  ['green', 'brightGreen', '绿色 / Bright Green'],
  ['yellow', 'brightYellow', '黄色 / Bright Yellow'],
  ['blue', 'brightBlue', '蓝色 / Bright Blue'],
  ['magenta', 'brightMagenta', '品红 / Bright Magenta'],
  ['cyan', 'brightCyan', '青色 / Bright Cyan'],
  ['white', 'brightWhite', '白色 / Bright White'],
]

const rows = computed(() => PAIRS.map(([normal, bright, label]) => ({
  label,
  normal: byName.value.get(normal) || { name: normal, path: `${props.node.path}.${normal}`, value: '' },
  bright: byName.value.get(bright) || { name: bright, path: `${props.node.path}.${bright}`, value: '' },
})))

function onSave(path, value) {
  emit('save', path, value)
}
</script>

<template>
  <div class="config-color-map" :data-path="node.path">
    <div class="config-color-map__head">
      <span class="config-color-map__head-label">颜色</span>
      <span class="config-color-map__head-col">普通色</span>
      <span class="config-color-map__head-col">亮色</span>
    </div>
    <div v-for="row in rows" :key="row.label" class="config-color-map__row">
      <span class="config-color-map__name" :title="row.label">{{ row.label }}</span>
      <div class="config-color-map__cell">
        <ConfigColorPicker
          :model-value="row.normal.value ?? ''"
          :test-id="`color-map-${row.normal.name}`"
          @update:model-value="(v) => onSave(row.normal.path, v)"
        />
      </div>
      <div class="config-color-map__cell">
        <ConfigColorPicker
          :model-value="row.bright.value ?? ''"
          :test-id="`color-map-${row.bright.name}`"
          @update:model-value="(v) => onSave(row.bright.path, v)"
        />
      </div>
    </div>
  </div>
</template>

<style scoped>
.config-color-map {
  max-width: 760px;
}
.config-color-map__head,
.config-color-map__row {
  display: grid;
  grid-template-columns: minmax(140px, 180px) minmax(0, 1fr) minmax(0, 1fr);
  gap: 12px;
  align-items: center;
}
.config-color-map__head {
  font-size: 12px;
  color: var(--pymud-ui-dim-2);
  margin-bottom: 8px;
  padding-bottom: 6px;
  border-bottom: 1px solid var(--pymud-ui-border);
}
.config-color-map__head-label { padding-left: 2px; }
.config-color-map__row {
  padding: 6px 0;
  border-bottom: 1px dashed var(--pymud-ui-border);
}
.config-color-map__row:last-child { border-bottom: 0; }
.config-color-map__name {
  font-size: 12px;
  color: var(--pymud-ui-fg);
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.config-color-map__cell { min-width: 0; }
</style>
