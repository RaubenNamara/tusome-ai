<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { loadModels, models, pickModel, pickedModel } from '../lib/models'

const open = ref(false)
// The list opens downwards when there is room below the button (the box in the middle of the screen,
// before the first message), otherwise upwards, so no choice is ever cut off at the bottom.
const up = ref(true)
const MENU_HEIGHT = 300 // about three choices with their descriptions
const root = ref<HTMLElement | null>(null)
const current = computed(() => pickedModel())

function toggle() {
  open.value = !open.value
  // Before the first message the box sits in the middle: the list drops down, as in other chat apps.
  if (open.value && root.value) {
    const r = root.value.getBoundingClientRect()
    const below = window.innerHeight - r.bottom
    up.value = below < MENU_HEIGHT && r.top > below
  }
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
    <button type="button" class="mp-button" aria-haspopup="listbox" :aria-expanded="open" title="Choose the AI model" @click="toggle" @keydown.esc="open = false">
      <span class="mp-name"><span v-if="/^Tusome\s/i.test(current?.name ?? '')" class="mp-pre">Tusome </span>{{ (current?.name ?? 'Model').replace(/^Tusome\s+/i, '') }}</span>
      <svg class="mp-chev" :class="{ flip: open }" viewBox="0 0 24 24" width="14" height="14" aria-hidden="true"><path d="M6 15l6-6 6 6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>
    </button>
    <div v-if="open" class="mp-menu" :class="{ down: !up }" role="listbox" aria-label="AI model">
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
        <span class="mp-icon" :data-key="m.key" aria-hidden="true"><svg viewBox="0 0 24 24" width="13" height="13" fill="currentColor"><path d="M12 2l1.8 5.2L19 9l-5.2 1.8L12 16l-1.8-5.2L5 9l5.2-1.8L12 2zm6 11l.9 2.6 2.6.9-2.6.9L18 20l-.9-2.6-2.6-.9 2.6-.9L18 13z" /></svg></span>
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
  display: inline-flex; align-items: center; gap: 5px; height: 32px; padding: 0 10px;
  border: 0; border-radius: 10px; background: transparent; color: var(--ink);
  font: inherit; font-size: 13.5px; font-weight: 600; cursor: pointer; transition: background 0.15s;
}
.mp-button:hover { background: var(--hover); }
.mp-button:focus-visible { outline: none; box-shadow: 0 0 0 2px var(--brand-soft); }
.mp-chev { color: var(--muted); transition: transform 0.2s; transform: rotate(180deg); }
.mp-chev.flip { transform: none; }
.mp-menu {
  position: absolute; bottom: calc(100% + 8px); right: 0; z-index: 30; width: 260px; max-height: 340px; overflow-y: auto; padding: 5px;
  background: var(--menu-bg, var(--panel)); border: 1px solid var(--line); border-radius: 14px; box-shadow: var(--shadow-pop);
  animation: mp-in 0.16s ease both; transform-origin: bottom right;
}
.mp-menu.down { bottom: auto; top: calc(100% + 8px); transform-origin: top right; }
@keyframes mp-in { from { opacity: 0; transform: scale(0.96); } to { opacity: 1; transform: none; } }
.mp-item {
  display: flex; align-items: center; gap: 10px; width: 100%; padding: 8px 10px; border: 0; border-radius: 10px;
  background: none; text-align: left; font: inherit; color: var(--ink); cursor: pointer; transition: background 0.12s;
}
.mp-item:hover { background: var(--hover); }
.mp-item.on { background: var(--hover); }
.mp-item.off .mp-name, .mp-item.off .mp-desc { color: var(--muted); }
.mp-icon { width: 24px; height: 24px; flex: none; border-radius: 50%; display: grid; place-items: center; color: #fff; background: var(--brand); }
.mp-icon[data-key='swift'] { background: #d9a520; }
.mp-icon[data-key='scholar'] { background: #6d8fe0; }
.mp-text { display: flex; flex-direction: column; gap: 1px; flex: 1; min-width: 0; }
.mp-name { font-size: 13.5px; font-weight: 550; display: flex; align-items: center; gap: 6px; }
.mp-tag { font-size: 10px; font-weight: 600; color: var(--muted); border: 1px solid var(--line-strong); border-radius: 999px; padding: 0 6px; }
.mp-desc { font-size: 11.5px; color: var(--muted); line-height: 1.3; }
.mp-warn { font-size: 11px; color: var(--danger); }
.mp-check { color: var(--ink-2); flex: none; }
@media (prefers-reduced-motion: reduce) { .mp-menu { animation: none; } }
</style>
