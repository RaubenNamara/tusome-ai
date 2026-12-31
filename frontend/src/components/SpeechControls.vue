<script setup lang="ts">
import { computed } from 'vue'
import { VOICES, type SpeechPlayer } from '../lib/speech'

const props = defineProps<{ player: SpeechPlayer; owner: string; text: string; compact?: boolean }>()

const s = props.player.state
const mine = computed(() => s.owner === props.owner)
const active = computed(() => mine.value && s.sentences.length > 0)

function toggle() {
  if (mine.value && s.playing) props.player.pause()
  else props.player.play(props.owner, props.text)
}
</script>

<template>
  <div class="speech-controls" :class="{ compact }">
    <button
      class="sc-play"
      :disabled="mine && s.loading"
      :title="mine && s.playing ? 'Pause' : 'Listen'"
      @click="toggle"
    >
      <span v-if="mine && s.loading">Preparing voice...</span>
      <span v-else-if="mine && s.playing">&#10074;&#10074; Pause</span>
      <span v-else>&#9654; {{ active ? 'Resume' : 'Listen' }}</span>
    </button>
    <template v-if="active">
      <button class="sc-btn" title="Replay this sentence" @click="player.replaySentence()">Replay sentence</button>
      <button class="sc-btn" title="Replay from the start" @click="player.replayAll()">From start</button>
      <button class="sc-btn" title="Stop and show the text" @click="player.stop()">Stop</button>
    </template>
    <template v-if="!compact || active">
      <select :value="s.voice" title="Voice" aria-label="Voice" @change="player.setVoice(($event.target as HTMLSelectElement).value)">
        <option v-for="v in VOICES" :key="v.id" :value="v.id">{{ v.label }}</option>
      </select>
      <select :value="s.rate" title="Speed" aria-label="Reading speed" @change="player.setRate(Number(($event.target as HTMLSelectElement).value))">
        <option :value="0.75">0.75x</option>
        <option :value="1">1x</option>
        <option :value="1.25">1.25x</option>
        <option :value="1.5">1.5x</option>
      </select>
    </template>
    <span v-if="mine && s.error" class="error small">{{ s.error }}</span>
  </div>
</template>
