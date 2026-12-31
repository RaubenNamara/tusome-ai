<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import { asking, finish } from '../lib/ask'

// One question at a time, over the page (lib/ask.ts). Esc or a click outside means no.
const box = ref<HTMLElement | null>(null)
const typed = ref('')
let before: HTMLElement | null = null

watch(
  () => asking.q,
  (q) => {
    if (!q) return before?.focus?.()
    before = document.activeElement as HTMLElement | null
    typed.value = q.value ?? ''
    nextTick(() => {
      const first = box.value?.querySelector<HTMLElement>('input') ?? box.value?.querySelector<HTMLElement>('.ask-no')
      first?.focus()
      if (first instanceof HTMLInputElement) first.select()
    })
  },
)

/** Tab stays inside the question. */
function keepIn(e: KeyboardEvent) {
  const all = Array.from(box.value?.querySelectorAll<HTMLElement>('input, button') ?? [])
  const i = all.indexOf(document.activeElement as HTMLElement)
  const next = all[(i + (e.shiftKey ? -1 : 1) + all.length) % all.length]
  next?.focus()
}
</script>

<template>
  <Transition name="ask">
    <div v-if="asking.q" class="ask-back" @mousedown.self="finish(null)" @keydown.esc.stop="finish(null)" @keydown.tab.prevent="keepIn">
      <form ref="box" class="ask-box" role="alertdialog" aria-modal="true" aria-labelledby="ask-title" aria-describedby="ask-text" @submit.prevent="finish(typed)">
        <h2 id="ask-title">{{ asking.q.title }}</h2>
        <p v-if="asking.q.text" id="ask-text" class="muted">{{ asking.q.text }}</p>
        <input
          v-if="asking.q.value !== undefined"
          v-model="typed"
          :type="asking.q.password ? 'password' : 'text'"
          :minlength="asking.q.minlength"
          :autocomplete="asking.q.password ? 'new-password' : 'off'"
          :aria-label="asking.q.title"
          maxlength="200"
          required
        />
        <div class="ask-row">
          <button type="button" class="secondary ask-no" @click="finish(null)">Cancel</button>
          <button class="primary" :class="{ 'ask-danger': asking.q.danger }">{{ asking.q.yes }}</button>
        </div>
      </form>
    </div>
  </Transition>
</template>

<style scoped>
.ask-back {
  position: fixed; inset: 0; z-index: 100; display: grid; place-items: center; padding: 16px;
  background: rgba(15, 26, 61, 0.42);
}
.ask-box {
  width: min(420px, 100%); padding: 22px; border-radius: 24px; background: #fbfcff; color: var(--ink);
  border: 1px solid var(--line); box-shadow: var(--clay-shadow, 0 20px 50px rgba(15, 26, 61, 0.3));
}
html.dark .ask-box { background: #1a2540; }
.ask-box h2 { margin: 0; font-size: 17px; line-height: 1.35; overflow-wrap: anywhere; }
.ask-box p { margin: 8px 0 0; font-size: 14px; line-height: 1.5; }
.ask-box input { width: 100%; margin-top: 14px; }
.ask-row { display: flex; justify-content: flex-end; flex-wrap: wrap; gap: 8px; margin-top: 18px; }
.ask-danger, .ask-danger:hover { background: #c0262d !important; color: #fff !important; }
.ask-enter-active, .ask-leave-active { transition: opacity 0.15s; }
.ask-enter-from, .ask-leave-to { opacity: 0; }
@media (prefers-reduced-motion: reduce) { .ask-enter-active, .ask-leave-active { transition: none; } }
</style>
