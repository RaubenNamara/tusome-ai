<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { loadModels, models, pickModel, pickedModel } from '../lib/models'

const open = ref(false)
const root = ref<HTMLElement | null>(null)
const current = computed(() => pickedModel())

function toggle() {
  open.value = !open.value
  if (open.value) loadModels() // fresh "running" states each time the list opens
}

function choose(key: string) {
  pickModel(key)
  open.value = false
}

function away(e: MouseEvent) {
  if (open.value && root.value && !root.value.contains(e.target as Node)) open.value = false
}

onMounted(() => {
  loadModels()
  document.addEventListener('mousedown', away)
})
onBeforeUnmount(() => document.removeEventListener('mousedown', away))
</script>

<template>
  <div v-if="models.list.length > 1" ref="root" class="model-picker">
    <button type="button" class="mp-button" :aria-expanded="open" title="Choose the AI model" @click="toggle" @keydown.esc="open = false">
      <span class="mp-dot" :data-key="current?.key"></span>
      {{ current?.name ?? 'Model' }}
      <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true"><path d="M6 9l6 6 6-6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>
    </button>
    <div v-if="open" class="mp-menu" role="listbox">
      <p class="mp-head">Choose a model</p>
      <button
        v-for="m in models.list"
        :key="m.key"
        type="button"
        role="option"
        class="mp-item"
        :aria-selected="m.key === models.picked"
        :class="{ on: m.key === models.picked, off: m.available === false }"
        @click="choose(m.key)"
      >
        <span class="mp-dot" :data-key="m.key"></span>
        <span class="mp-text">
          <span class="mp-name">{{ m.name }}<span v-if="m.default" class="mp-tag">Default</span></span>
          <span class="mp-desc">{{ m.description }}</span>
          <span v-if="m.available === false" class="mp-warn">Not running right now</span>
        </span>
        <svg v-if="m.key === models.picked" class="mp-check" viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path d="M5 12l4 4 10-10" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>
      </button>
    </div>
  </div>
</template>

<style scoped>
.model-picker { position: relative; }
.mp-button {
  display: inline-flex; align-items: center; gap: 6px; height: 30px; padding: 0 10px;
  border: 1px solid var(--line); border-radius: 999px; background: var(--panel); color: var(--ink-2);
  font: inherit; font-size: 12.5px; font-weight: 600; cursor: pointer;
}
.mp-button:hover { border-color: var(--line-strong); color: var(--ink); }
.mp-button:focus-visible { outline: none; box-shadow: 0 0 0 3px var(--brand-soft); }
.mp-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--brand); flex: none; }
.mp-dot[data-key='swift'] { background: #d97706; }
.mp-dot[data-key='scholar'] { background: #4f46e5; }
.mp-menu {
  position: absolute; bottom: calc(100% + 8px); left: 0; z-index: 30; width: 300px; padding: 6px;
  background: var(--panel); border: 1px solid var(--line); border-radius: var(--r); box-shadow: var(--shadow-pop);
}
.mp-head { margin: 4px 8px 6px; font-size: 11.5px; font-weight: 600; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }
.mp-item {
  display: flex; align-items: flex-start; gap: 10px; width: 100%; padding: 9px 10px; border: 0; border-radius: var(--r-sm);
  background: none; text-align: left; font: inherit; color: var(--ink); cursor: pointer;
}
.mp-item .mp-dot { margin-top: 6px; }
.mp-item:hover { background: var(--brand-softer); }
.mp-item.on { background: var(--brand-soft); }
.mp-item.off .mp-name, .mp-item.off .mp-desc { color: var(--muted); }
.mp-text { display: flex; flex-direction: column; gap: 2px; flex: 1; min-width: 0; }
.mp-name { font-size: 13.5px; font-weight: 600; display: flex; align-items: center; gap: 6px; }
.mp-tag { font-size: 10.5px; font-weight: 600; color: var(--brand); background: var(--brand-softer); border: 1px solid var(--brand-soft); border-radius: 999px; padding: 0 6px; }
.mp-desc { font-size: 12.5px; color: var(--ink-2); line-height: 1.35; }
.mp-warn { font-size: 11.5px; color: var(--danger); }
.mp-check { color: var(--brand); margin-top: 2px; flex: none; }
</style>
