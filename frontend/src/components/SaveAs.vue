<script setup lang="ts">
import { ref } from 'vue'
import { exportAnswer } from '../lib/files'

// "Save as Word / PDF" under an AI answer.
const props = defineProps<{ messageId: number }>()
const busy = ref<string | null>(null)
const error = ref('')

async function save(fmt: 'docx' | 'pdf') {
  busy.value = fmt
  error.value = ''
  try {
    await exportAnswer(props.messageId, fmt)
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Could not save'
  } finally {
    busy.value = null
  }
}
</script>

<template>
  <span class="save-as">
    <span class="muted small">Save as</span>
    <button class="sc-btn" :disabled="!!busy" @click="save('docx')">{{ busy === 'docx' ? 'Saving...' : 'Word' }}</button>
    <button class="sc-btn" :disabled="!!busy" @click="save('pdf')">{{ busy === 'pdf' ? 'Saving...' : 'PDF' }}</button>
    <span v-if="error" class="error small">{{ error }}</span>
  </span>
</template>
