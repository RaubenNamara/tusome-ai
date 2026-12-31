<script setup lang="ts">
import { ref } from 'vue'
import { api } from '../lib/api'

const props = defineProps<{ messageId: number; rating?: number | null }>()
const emit = defineEmits<{ rated: [rating: number | null] }>()

const current = ref<number | null>(props.rating ?? null)
const open = ref(false)
const comment = ref('')
const better = ref('')
const busy = ref(false)
const msg = ref('')

async function send(rating: number) {
  busy.value = true
  msg.value = ''
  try {
    await api(`/api/messages/${props.messageId}/feedback`, {
      method: 'POST',
      body: JSON.stringify({ rating, comment: comment.value || null, better_answer: better.value || null }),
    })
    current.value = rating
    emit('rated', rating)
    open.value = false
    msg.value = rating > 0 ? 'Thanks, marked as helpful.' : 'Thanks, reviewers will use this to improve the AI.'
  } catch (e) {
    msg.value = e instanceof Error ? e.message : 'Could not send feedback'
  } finally {
    busy.value = false
  }
}

async function clear() {
  try {
    await api(`/api/messages/${props.messageId}/feedback`, { method: 'DELETE' })
  } catch (e) {
    msg.value = e instanceof Error ? e.message : 'Could not take it back'
    return
  }
  current.value = null
  emit('rated', null)
  msg.value = ''
}

function down() {
  if (current.value === -1) return clear()
  open.value = !open.value
}
</script>

<template>
  <div class="feedback">
    <button
      class="fb-btn"
      :class="{ on: current === 1 }"
      :disabled="busy"
      title="Helpful"
      aria-label="Helpful"
      :aria-pressed="current === 1"
      @click="current === 1 ? clear() : send(1)"
    >&#128077;</button>
    <button class="fb-btn" :class="{ on: current === -1 }" :disabled="busy" title="Not helpful" aria-label="Not helpful" :aria-pressed="current === -1" @click="down">&#128078;</button>
    <span v-if="msg" class="muted small" role="status">{{ msg }}</span>
    <form v-if="open" class="fb-form" @submit.prevent="send(-1)">
      <label>What was wrong?<textarea v-model="comment" rows="2" maxlength="2000" placeholder="For example: the fact is wrong, too hard to follow, off topic"></textarea></label>
      <label>Better answer (optional)<textarea v-model="better" rows="3" maxlength="8000" placeholder="Write the answer you expected"></textarea></label>
      <p class="muted small">Sending this shares this question and answer with the school's reviewers so the AI can be improved.</p>
      <div class="row">
        <button class="primary" :disabled="busy">Send feedback</button>
        <button type="button" class="secondary" @click="open = false">Cancel</button>
      </div>
    </form>
  </div>
</template>
