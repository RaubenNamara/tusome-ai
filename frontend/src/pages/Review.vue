<script setup lang="ts">
import BackLink from '../components/BackLink.vue'
import { onMounted, ref, watch } from 'vue'
import { api, auth, ROLE_LABEL, type Role } from '../lib/api'
import { formatAnswer } from '../lib/format'

interface Item {
  id: number
  rating: number
  comment: string | null
  better_answer: string | null
  status: 'new' | 'approved' | 'rejected'
  created_at: string
  asker_role: Role
  question: string
  context: string | null
  answer: string
}

const state = ref<'new' | 'approved' | 'rejected' | 'all'>('new')
const items = ref<Item[]>([])
const edits = ref<Record<number, string>>({})
const error = ref('')
const loaded = ref(false)
const notice = ref('')

async function load() {
  try {
    items.value = await api<Item[]>(`/api/review/feedback?state=${state.value}`)
    edits.value = Object.fromEntries(items.value.map((i) => [i.id, i.better_answer ?? '']))
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Could not load the answers'
  } finally {
    loaded.value = true
  }
}

async function decide(item: Item, status: Item['status']) {
  error.value = notice.value = ''
  try {
    await api(`/api/review/feedback/${item.id}`, {
      method: 'PATCH',
      body: JSON.stringify({ status, better_answer: edits.value[item.id] ?? null }),
    })
    notice.value = status === 'approved' ? 'Approved. The assistant will learn from it.' : status === 'rejected' ? 'Rejected.' : 'Moved back to new.'
    await load()
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Could not save'
  }
}

async function exportData() {
  const r = await fetch('/api/review/training-export', { headers: { Authorization: `Bearer ${auth.token}` } })
  if (!r.ok) return (error.value = 'Export failed')
  const blob = await r.blob()
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = r.headers.get('Content-Disposition')?.match(/filename="(.+)"/)?.[1] ?? 'training.jsonl'
  a.click()
  URL.revokeObjectURL(a.href)
}

watch(state, load)
onMounted(load)
</script>

<template>
  <div class="page">
    <BackLink />
    <div class="page-head">
      <h1>Answer review</h1>
      <button v-if="auth.user?.can_dashboard" class="secondary" @click="exportData">Download training data</button>
    </div>
    <p class="muted">
      Answers people in your school marked as helpful or not. Approve a good answer, or write the right one and approve that. Approved answers teach the assistant to do better.
    </p>
    <div class="tabs">
      <button v-for="s in ['new', 'approved', 'rejected', 'all'] as const" :key="s" :class="{ on: state === s }" :aria-pressed="state === s" @click="state = s">
        {{ s[0].toUpperCase() + s.slice(1) }}
      </button>
    </div>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="notice" class="ok" role="status">{{ notice }}</p>
    <p v-if="!loaded" class="muted" role="status">Loading…</p>
    <div v-else-if="!items.length && !error" class="card review-none">
      <p><strong>{{ state === 'new' ? 'Nothing is waiting for review' : 'Nothing here yet' }}</strong></p>
      <p class="muted small">When someone presses the thumbs up or thumbs down under an answer, it comes here.</p>
    </div>

    <div v-for="it in items" :key="it.id" class="card review-card">
      <div class="review-head">
        <span class="rating" :class="it.rating > 0 ? 'good' : 'bad'">{{ it.rating > 0 ? 'Helpful' : 'Not helpful' }}</span>
        <span class="muted small">{{ ROLE_LABEL[it.asker_role] }} · {{ new Date(it.created_at).toLocaleString() }} · {{ it.status }}</span>
      </div>
      <p><strong>Question:</strong> {{ it.question }}</p>
      <details v-if="it.context" class="muted small"><summary>Note passage sent with it</summary><pre class="ctx">{{ it.context }}</pre></details>
      <div class="review-answer"><strong>AI answer:</strong><div class="answer" v-html="formatAnswer(it.answer)"></div></div>
      <p v-if="it.comment"><strong>User said:</strong> {{ it.comment }}</p>
      <label>Corrected answer (used instead of the AI answer when approved)
        <textarea v-model="edits[it.id]" rows="4" maxlength="8000"></textarea>
      </label>
      <div class="row">
        <button class="primary" @click="decide(it, 'approved')">Approve</button>
        <button class="secondary" @click="decide(it, 'rejected')">Reject</button>
        <button v-if="it.status !== 'new'" class="link" @click="decide(it, 'new')">Move back to new</button>
      </div>
    </div>
  </div>
</template>
