<script setup>
defineProps({ tabs: { type: Array, default: () => [] }, activePath: { type: String, default: null } })
defineEmits(['select', 'close'])
</script>

<template>
  <div role="tablist" aria-label="已打开文件" class="flex h-9 shrink-0 overflow-x-auto border-b border-[#3c3c3c] bg-[#252526]">
    <div v-for="tab in tabs" :key="tab.id || tab.path" class="flex shrink-0 items-center border-r border-[#3c3c3c]" :class="tab.path === activePath ? 'bg-[#1e1e1e] border-t border-t-[#007acc]' : ''">
      <button role="tab" :data-path="tab.path" :aria-selected="tab.path === activePath" :title="tab.path" class="h-full px-3 text-sm" @click="$emit('select', tab.path)">
        <span v-if="tab.dirty" aria-label="未保存">● </span>{{ tab.path.split('/').pop() }}
      </button>
      <button :aria-label="`关闭 ${tab.path}`" :disabled="tab.busy" class="mr-2 rounded px-1 hover:bg-[#3c3c3c] disabled:opacity-40" @click.stop="$emit('close', tab.path)">×</button>
    </div>
  </div>
</template>
