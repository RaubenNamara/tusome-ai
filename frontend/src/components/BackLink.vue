<script setup lang="ts">
// The way back from a page opened off the chat (Notes, Create, My files...).
defineProps<{ to?: string; label?: string }>()
</script>

<template>
  <RouterLink :to="to ?? '/'" class="back">
    <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path d="M15 18l-6-6 6-6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>
    {{ label ?? 'Back to chat' }}
  </RouterLink>
</template>
