<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import type { SpeechPlayer } from '../lib/speech'

// Shows text as the sentences being spoken, the current one highlighted.
// Clicking a sentence jumps the audio there.
const props = defineProps<{ player: SpeechPlayer }>()
const root = ref<HTMLElement | null>(null)

watch(
  () => props.player.state.current,
  (i) => {
    if (i < 0) return
    nextTick(() => {
      const el = root.value?.querySelector<HTMLElement>(`[data-i="${i}"]`)
      el?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
    })
  },
)
</script>

<template>
  <div ref="root" class="spoken">
    <template v-for="(s, i) in player.state.sentences" :key="i">
      <span
        :data-i="i"
        class="sentence"
        :class="{ now: i === player.state.current, done: i < player.state.current }"
        @click="player.seek(i)"
        >{{ s.text }}</span
      >{{ ' ' }}
    </template>
  </div>
</template>
