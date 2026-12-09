<script setup>
import { ref, onMounted, onBeforeUnmount, watch, nextTick } from 'vue'
import { createEditor } from './editorFactory.js'
import { editorTheme, languageFor } from './editorTheme.js'

const props = defineProps({
  path: { type: String, required: true }, content: { type: String, default: '' },
  fontSize: { type: Number, default: 14 }, active: { type: Boolean, default: true },
  factory: { type: Function, default: createEditor },
})
const emit = defineEmits(['change', 'cursor', 'save', 'reload'])
const parent = ref(null)
let view
onMounted(() => {
  view = props.factory({
    parent: parent.value, doc: props.content, language: languageFor(props.path).extension,
    theme: editorTheme, fontSize: props.fontSize,
    onChange: value => emit('change', value), onCursor: value => emit('cursor', value),
    onSave: () => emit('save'),
    onReload: () => emit('reload'),
  })
})
watch(() => [props.path, props.fontSize], () => view?.configure?.(languageFor(props.path).extension, props.fontSize))
watch(() => props.active, async active => { if (active) { await nextTick(); view?.focus?.() } })
onBeforeUnmount(() => view?.destroy())
defineExpose({ command: action => view?.command?.(action) })
</script>

<template>
  <div ref="parent" class="h-full min-h-0 overflow-hidden" aria-label="代码编辑区" />
</template>
